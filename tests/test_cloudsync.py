"""桌面版雲端同步：用本機假的 Supabase（真的走 HTTP / urllib）測登入、版本號比對、合併、離線、不同密碼庫；
另外用 Node 跑 PWA 的同步程式，驗證 Python ↔ JavaScript 兩邊能互相同步（同一份雲端資料）。"""
import json
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from notevault import cloudsync
from notevault import vault as vault_mod
from notevault.vault import Vault

PW = "test-password-123"
ROOT = Path(__file__).resolve().parent.parent


# ───────────────────────── 假的 Supabase（Auth + PostgREST 子集）─────────────────────────
class FakeSupabase:
    def __init__(self):
        self.rows: dict[tuple[str, str], dict] = {}
        self.tokens: dict[str, str] = {}
        self.refresh: dict[str, str] = {}
        self.users = {"me@example.com": ("pass-1", "uid-me"), "other@example.com": ("pass-2", "uid-other")}
        self.down = False
        self.expire_access = False
        self.signup_open = True                  # False = 專案關閉公開註冊
        self.confirm_email = False               # True = 註冊後要先點信箱連結才能登入
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body=None):
                raw = b"" if body is None else json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n).decode("utf-8")) if n else None

            def _uid(self):
                tok = (self.headers.get("Authorization") or "").replace("Bearer ", "")
                return outer.tokens.get(tok)

            def _handle(self, method):
                if outer.down:
                    self.connection.close()
                    return
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
                if u.path == "/auth/v1/signup":
                    b = self._body()
                    if not outer.signup_open:
                        return self._send(422, {"code": 422, "error_code": "signup_disabled", "msg": "Signups not allowed for this instance"})
                    if len(b["password"]) < 6:
                        return self._send(422, {"code": 422, "error_code": "weak_password", "msg": "Password should be at least 6 characters."})
                    if b["email"] in outer.users:
                        if outer.confirm_email:          # 真的 Supabase：要驗證信箱時重複註冊不報錯，回沒有 identities 的假使用者
                            return self._send(200, {"id": "fake", "email": b["email"], "identities": []})
                        return self._send(422, {"code": 422, "error_code": "user_already_exists", "msg": "User already registered"})
                    uid = f"uid-{len(outer.users)}"
                    outer.users[b["email"]] = (b["password"], uid)
                    if outer.confirm_email:
                        return self._send(200, {"id": uid, "email": b["email"], "identities": [{"id": uid}]})
                    access, refresh = f"acc-{len(outer.tokens)}", f"ref-{len(outer.refresh)}"
                    outer.tokens[access] = uid
                    outer.refresh[refresh] = uid
                    return self._send(200, {"access_token": access, "refresh_token": refresh, "expires_in": 3600,
                                            "user": {"id": uid, "email": b["email"]}})
                if u.path == "/auth/v1/token":
                    b = self._body()
                    if q["grant_type"] == "password":
                        rec = outer.users.get(b["email"])
                        if not rec or rec[0] != b["password"]:
                            return self._send(400, {"error_description": "Invalid login credentials"})
                        uid = rec[1]
                        email = b["email"]
                    else:
                        uid = outer.refresh.get(b["refresh_token"])
                        if not uid:
                            return self._send(400, {"error_description": "Invalid Refresh Token"})
                        email = next(e for e, r in outer.users.items() if r[1] == uid)
                    access, refresh = f"acc-{len(outer.tokens)}", f"ref-{len(outer.refresh)}"
                    outer.tokens[access] = uid
                    outer.refresh[refresh] = uid
                    return self._send(200, {"access_token": access, "refresh_token": refresh, "expires_in": 0 if outer.expire_access else 3600,
                                            "user": {"id": uid, "email": email}})
                if u.path != "/rest/v1/notevault":
                    return self._send(404, {"message": "not found"})
                uid = self._uid()
                if not uid:
                    return self._send(401, {"message": "JWT expired"})

                def flt(rows):                           # RLS：只看得到自己的列；再套 eq 條件
                    out = [r for r in rows if r["uid"] == uid]
                    for col in ("uid", "key", "rev"):
                        if col in q and q[col].startswith("eq."):
                            val = q[col][3:]
                            out = [r for r in out if str(r[col]) == val]
                    return out

                if method == "GET":
                    return self._send(200, [json.loads(json.dumps(r)) for r in flt(outer.rows.values())])
                b = self._body()
                if method == "POST":
                    if b["uid"] != uid:
                        return self._send(403, {"message": "RLS violation"})
                    if (b["uid"], b["key"]) in outer.rows:
                        return self._send(409, {"code": "23505", "message": "duplicate key"})
                    outer.rows[(b["uid"], b["key"])] = dict(b)
                    return self._send(201, [b])
                if method == "PATCH":
                    hit = flt(outer.rows.values())
                    for r in hit:
                        r.update(b)
                    return self._send(200, [dict(r) for r in hit])
                if method == "DELETE":
                    for r in flt(outer.rows.values()):
                        del outer.rows[(r["uid"], r["key"])]
                    return self._send(204)

            def do_GET(self): self._handle("GET")
            def do_POST(self): self._handle("POST")
            def do_PATCH(self): self._handle("PATCH")
            def do_DELETE(self): self._handle("DELETE")

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def cloud():
    c = FakeSupabase()
    yield c
    c.close()


def make_device(tmp_path, cloud, name, signed_in=True):
    d = tmp_path / name
    v = Vault(d / "data")
    client = cloudsync.SupabaseClient(d / "cloud.json", cloud.url, "test-key")
    if signed_in:
        client.sign_in("me@example.com", "pass-1")
    return v, client, cloudsync.Syncer(v, client, d / "sync.json")


def entry(i, memo):
    return {"id": f"e{i}", "url": f"s{i}.com", "memo": memo, "user": "", "pw": "", "added": 1700000000 + i}


def memos(v, nb):
    return {e["id"]: e["memo"] for e in v.load_notebook(nb)["entries"]}


def first_device(tmp_path, cloud):
    v, client, sy = make_device(tmp_path, cloud, "a")
    v.create(PW)
    nb = v.add_notebook("筆記本")["id"]
    data = v.load_notebook(nb)
    data["entries"] += [entry(1, "A1"), entry(2, "B1"), entry(3, "C1")]
    data["notes"] = "共同筆記"
    v.save_notebook(nb, data)
    assert sy.sync()[0] == "saved"
    return v, client, sy, nb


def second_device(tmp_path, cloud, name="b"):
    v, client, sy = make_device(tmp_path, cloud, name)
    assert sy.sync()[0] == "saved"
    v.unlock(PW)
    return v, client, sy


def edit(v, nb, fn):
    d = v.load_notebook(nb)
    fn(d)
    v.save_notebook(nb, d)


# ───────────────────────── 測試 ─────────────────────────
def test_sign_in_wrong_password_and_token_refresh(tmp_path, cloud):
    client = cloudsync.SupabaseClient(tmp_path / "cloud.json", cloud.url, "k")
    with pytest.raises(cloudsync.AuthError):
        client.sign_in("me@example.com", "wrong")
    client.sign_in("me@example.com", "pass-1")
    saved = json.loads((tmp_path / "cloud.json").read_text(encoding="utf-8"))
    assert saved["email"] == "me@example.com" and "pass-1" not in json.dumps(saved)          # 只存 refresh token，不存密碼
    cloud.expire_access = True                                   # 之後每次都要換 token
    again = cloudsync.SupabaseClient(tmp_path / "cloud.json", cloud.url, "k")
    assert again.signed_in and again.list() == []                # 重開程式後靠 refresh token 繼續用


def test_upload_is_ciphertext_and_new_device_downloads(tmp_path, cloud):
    va, _, _, nb = first_device(tmp_path, cloud)
    assert sorted(k for _, k in cloud.rows) == sorted(["vault", f"nb:{nb}"])
    import base64
    nb_blob = base64.b64decode(cloud.rows[("uid-me", f"nb:{nb}")]["payload"])      # 密文是隨機位元組：只比對夠長的字串，避免偶然撞到
    index_json = cloud.rows[("uid-me", "vault")]["payload"]
    for needle in ("s1.com", "共同筆記", PW):
        assert needle.encode("utf-8") not in nb_blob and needle not in index_json
    vb, _, _ = second_device(tmp_path, cloud)
    assert memos(vb, nb) == {"e1": "A1", "e2": "B1", "e3": "C1"}
    assert vb.load_notebook(nb)["notes"] == "共同筆記"
    assert vb.sync_index()["vault_id"] == va.sync_index()["vault_id"]


def test_concurrent_edits_merge_and_converge(tmp_path, cloud):
    va, _, sa, nb = first_device(tmp_path, cloud)
    vb, _, sb = second_device(tmp_path, cloud)
    edit(va, nb, lambda d: d["entries"][0].update(memo="A改"))
    edit(vb, nb, lambda d: (d["entries"][1].update(memo="B改"), d["entries"].append(entry(4, "B新增"))))
    sa.sync(); sb.sync(); sa.sync()
    want = {"e1": "A改", "e2": "B改", "e3": "C1", "e4": "B新增"}
    assert memos(va, nb) == memos(vb, nb) == want


def test_same_entry_conflict_keeps_both(tmp_path, cloud):
    va, _, sa, nb = first_device(tmp_path, cloud)
    vb, _, sb = second_device(tmp_path, cloud)
    edit(va, nb, lambda d: d["entries"][0].update(memo="甲的版本"))
    import time
    time.sleep(0.01)
    edit(vb, nb, lambda d: d["entries"][0].update(memo="乙的版本"))
    for _ in range(2):
        sa.sync(); sb.sync()
    ma, mb = memos(va, nb), memos(vb, nb)
    assert ma == mb and len(ma) == 4
    assert "乙的版本" in ma.values() and any("甲的版本" in m for m in ma.values())


def test_delete_propagates_and_notebook_delete_clears_cloud_row(tmp_path, cloud):
    va, _, sa, nb = first_device(tmp_path, cloud)
    vb, _, sb = second_device(tmp_path, cloud)
    edit(va, nb, lambda d: d.update(entries=[e for e in d["entries"] if e["id"] != "e2"]))
    sa.sync(); sb.sync()
    assert memos(vb, nb) == {"e1": "A1", "e3": "C1"}
    vb.delete_notebook(nb)
    sb.sync(); sa.sync()
    assert ("uid-me", f"nb:{nb}") not in cloud.rows
    assert va.notebooks() == [] and not va.has_content(nb)


def test_offline_keeps_changes_then_recovers(tmp_path, cloud):
    va, _, sa, nb = first_device(tmp_path, cloud)
    cloud.down = True
    edit(va, nb, lambda d: d["entries"].append(entry(9, "離線新增")))
    assert sa.sync()[0] == "offline"
    cloud.down = False
    assert sa.sync()[0] == "saved"
    vb, _, _ = second_device(tmp_path, cloud)
    assert memos(vb, nb)["e9"] == "離線新增"


def test_both_changed_but_locked_waits_for_unlock(tmp_path, cloud):
    va, _, sa, nb = first_device(tmp_path, cloud)
    vb, _, sb = second_device(tmp_path, cloud)
    edit(va, nb, lambda d: d["entries"][0].update(memo="A改"))
    edit(vb, nb, lambda d: d["entries"][1].update(memo="B改"))
    vb.lock()
    sa.sync()
    assert sb.sync()[0] == "needunlock"
    vb.unlock(PW)
    assert sb.sync()[0] == "saved"
    assert memos(vb, nb) == {"e1": "A改", "e2": "B改", "e3": "C1"}


def test_different_vault_stops_and_changes_nothing(tmp_path, cloud):
    first_device(tmp_path, cloud)
    before = json.dumps(sorted(cloud.rows.items()))
    v, client, sy = make_device(tmp_path, cloud, "other")
    v.create("another-password")
    nb2 = v.add_notebook("另一個庫")["id"]
    assert sy.sync()[0] == "mismatch"
    assert json.dumps(sorted(cloud.rows.items())) == before
    assert [n["id"] for n in v.notebooks()] == [nb2]
    sy.use_cloud()
    assert sy.sync()[0] == "saved" and nb2 not in [n["id"] for n in v.notebooks()]


def test_hidden_flag_and_schedule_notebook_sync_to_other_device(tmp_path, cloud):
    va, _, sa, nb = first_device(tmp_path, cloud)
    vb, _, sb = second_device(tmp_path, cloud)
    va.set_notebooks_hidden([nb], True)
    sched = va.schedule_notebook(create=True)
    d = va.load_notebook(sched["id"])
    d["entries"].append({"id": "ev1", "kind": "event", "text": "獨立行程", "date": "2026-12-10", "start": "", "end": "",
                         "note": "", "done": False, "added": 1, "url": ""})
    va.save_notebook(sched["id"], d)
    assert sa.sync()[0] == "saved" and sb.sync()[0] == "saved"
    assert vb.notebooks() == [] and [n["id"] for n in vb.notebooks(include_hidden=True)] == [nb]        # 隱藏旗標過去了
    assert [e["id"] for e in vb.load_notebook(sched["id"])["entries"]] == ["ev1"]                       # 獨立行程也過去了
    assert "獨立行程".encode("utf-8") not in vb.read_blob(sched["id"])                                    # 雲端 / 檔案上是密文
    vb.set_notebooks_hidden([nb], False)
    assert sb.sync()[0] == "saved" and sa.sync()[0] == "saved"
    assert [n["id"] for n in va.notebooks()] == [nb]                                                     # 取消隱藏也會同步回來


def test_other_user_cannot_see_rows(tmp_path, cloud):
    first_device(tmp_path, cloud)
    c2 = cloudsync.SupabaseClient(tmp_path / "c2.json", cloud.url, "k")
    c2.sign_in("other@example.com", "pass-2")
    assert c2.list() == []


def test_vault_methods_are_thread_safe_wrappers(tmp_path):
    v = Vault(tmp_path / "x")
    v.create(PW)
    nb = v.add_notebook("t")["id"]
    errs = []

    def worker(k):
        try:
            for i in range(20):
                d = v.load_notebook(nb)
                d["entries"].append({"id": f"t{k}-{i}", "url": "x.com", "memo": "", "user": "", "pw": "", "added": i})
                v.save_notebook(nb, d)
        except Exception as e:                        # noqa: BLE001
            errs.append(e)

    ts = [threading.Thread(target=worker, args=(k,)) for k in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs


# ───────────────────────── Python ↔ JavaScript 互通 ─────────────────────────
NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="需要 Node.js")
def test_python_and_pwa_sync_with_each_other(tmp_path, cloud):
    """JS（PWA）建立密碼庫並上傳 → Python 新裝置下載、解鎖、改一筆並上傳 → JS 再同步，看得到 Python 的修改。"""
    class DictTransport:                               # 讓 Python Syncer 直接讀寫 JS 匯出的雲端資料
        def __init__(self, rows):
            self.rows = rows

        def list(self):
            return [{"key": k, "rev": r["rev"]} for k, r in self.rows.items()]

        def get(self, k):
            return dict(self.rows[k]) if k in self.rows else None

        def insert(self, k, p):
            if k in self.rows:
                return {"ok": False}
            self.rows[k] = {"rev": 1, "payload": p}
            return {"ok": True, "rev": 1}

        def update(self, k, p, rev):
            if k not in self.rows or self.rows[k]["rev"] != rev:
                return {"ok": False}
            self.rows[k] = {"rev": rev + 1, "payload": p}
            return {"ok": True, "rev": rev + 1}

        def remove(self, k):
            self.rows.pop(k, None)

    script = ROOT / "tests" / "js" / "interop_helper.js"
    cloud_json = tmp_path / "cloud.json"

    def run_js(step):
        r = subprocess.run([NODE, str(script), step, str(cloud_json)], capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert r.returncode == 0, r.stderr + r.stdout
        return json.loads(r.stdout.strip().splitlines()[-1])

    info = run_js("create")                             # JS 建立並上傳
    rows = json.loads(cloud_json.read_text(encoding="utf-8"))
    nb = info["nbId"]
    v = Vault(tmp_path / "pydev")
    sy = cloudsync.Syncer(v, DictTransport(rows), tmp_path / "pysync.json")
    assert sy.sync()[0] == "saved"
    v.unlock(info["password"])
    data = v.load_notebook(nb)
    assert [e["memo"] for e in data["entries"]] == ["來自 JS"]
    assert data["notes"] == "JS 的筆記"
    data["entries"].append(entry(7, "來自 Python"))
    data["entries"][0]["memo"] = "JS 那筆被 Python 改了"
    v.save_notebook(nb, data)
    assert sy.sync()[0] == "saved"
    cloud_json.write_text(json.dumps(rows), encoding="utf-8")
    result = run_js("verify")                           # JS 再同步，看得到 Python 的修改
    assert sorted(result["memos"]) == ["JS 那筆被 Python 改了", "來自 Python"]


def test_sign_up_new_account_is_signed_in_and_isolated(tmp_path, cloud):
    c = cloudsync.SupabaseClient(tmp_path / "cloud.json", cloud.url, "k")
    c.sign_up("company@example.com", "company-pw")
    assert c.signed_in and c.email == "company@example.com" and c.uid == "uid-2"
    saved = json.loads((tmp_path / "cloud.json").read_text(encoding="utf-8"))
    assert "company-pw" not in json.dumps(saved)                 # 不存密碼
    assert c.list() == []                                        # 新帳號雲端是空的，看不到 me@ 的資料
    c.sign_out()
    c.sign_in("company@example.com", "company-pw")               # 之後可以正常登入


def test_sign_up_errors(tmp_path, cloud):
    c = cloudsync.SupabaseClient(tmp_path / "cloud.json", cloud.url, "k")
    with pytest.raises(cloudsync.AuthError, match="已經註冊"):
        c.sign_up("me@example.com", "whatever1")
    with pytest.raises(cloudsync.AuthError, match="太弱"):
        c.sign_up("new@example.com", "123")
    assert not c.signed_in
    cloud.signup_open = False
    with pytest.raises(cloudsync.SignupClosed):
        c.sign_up("new@example.com", "long-enough")
    assert not c.signed_in


def test_sign_up_with_email_confirmation(tmp_path, cloud):
    cloud.confirm_email = True
    c = cloudsync.SupabaseClient(tmp_path / "cloud.json", cloud.url, "k")
    with pytest.raises(cloudsync.ConfirmNeeded):
        c.sign_up("new@example.com", "long-enough")
    assert not c.signed_in and c.email == "new@example.com"      # 還沒登入，但記住信箱方便回來登入
    with pytest.raises(cloudsync.AuthError, match="已經註冊"):     # 重複註冊不能被當成成功
        c.sign_up("me@example.com", "whatever1")
