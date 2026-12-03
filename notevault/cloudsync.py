"""桌面版的雲端同步用戶端（不依賴 Qt、不依賴第三方套件：只用 urllib 直接呼叫 Supabase 的 REST / Auth）。

和 PWA（docs/nvsync.js）是同一套協定、同一個演算法：
  雲端表 notevault(uid, key, payload, rev, updated)，一個檔案一列：
    key 'vault'   → 索引 JSON（不含這台的 settings）
    key 'nb:<id>' → 筆記本密文 base64（和 nb_<id>.dat 位元相同）
  寫入用版本號比對（PATCH ... WHERE rev = 我讀到的）；兩邊都改過就用 cloudmerge 合併（需要已解鎖）；
  兩邊是不同的密碼庫（vault_id 不同）就停下來，絕不覆蓋。雲端只有密文。
"""
from __future__ import annotations

import base64
import hashlib
import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from notevault import cloudmerge
from notevault.vault import Vault, VaultError

# 與 WealthMatrix / VaultMe / WorkPulse 同一個 Supabase 專案（公開金鑰；資料靠資料表的 RLS 保護，見 tools/notevault_cloud.sql）
SUPABASE_URL = "https://glbvqhfjqjsnboqkvgjg.supabase.co"
SUPABASE_KEY = "sb_publishable_mulz7CNmTKYZERhXTIggLQ_yTU4yQQ8"
TABLE = "notevault"
TIMEOUT = 20


class CloudError(Exception):
    pass


class OfflineError(CloudError):
    pass


class AuthError(CloudError):
    pass


class MissingTable(CloudError):
    pass


class ConfirmNeeded(CloudError):
    """註冊成功，但專案要求先點信箱裡的驗證連結才能登入（還沒有登入）。"""


class SignupClosed(CloudError):
    """這個 Supabase 專案關閉了公開註冊。"""


def _sha(text: str) -> str:
    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


# ───────────────────────── Supabase REST / Auth ─────────────────────────
class SupabaseClient:
    """登入狀態存在 cfg_path（只存 email 與 refresh token，不存密碼）。"""

    def __init__(self, cfg_path: Path, url: str = SUPABASE_URL, key: str = SUPABASE_KEY):
        self.cfg_path, self.url, self.key = Path(cfg_path), url.rstrip("/"), key
        self._mu = threading.RLock()
        self.cfg = {"email": "", "refresh_token": ""}
        self.access_token = ""
        self.uid = ""
        self.expires = 0.0
        try:
            self.cfg.update(json.loads(self.cfg_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    @property
    def email(self) -> str:
        return self.cfg.get("email", "")

    @property
    def signed_in(self) -> bool:
        return bool(self.cfg.get("refresh_token"))

    def _save_cfg(self) -> None:
        self.cfg_path.parent.mkdir(parents=True, exist_ok=True)
        self.cfg_path.write_text(json.dumps(self.cfg, ensure_ascii=False), encoding="utf-8")

    def _http(self, method: str, path: str, body=None, headers: dict | None = None, auth: bool = True):
        h = {"apikey": self.key, "Content-Type": "application/json"}
        if auth:
            h["Authorization"] = "Bearer " + self._token()
        h.update(headers or {})
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, (json.loads(raw) if raw.strip() else None)
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                err = json.loads(raw)
            except ValueError:
                err = {"message": raw}
            return e.code, err
        except (urllib.error.URLError, socket.timeout, ConnectionError, OSError) as e:
            raise OfflineError(str(e)) from None

    def _auth_call(self, grant: str, body: dict) -> None:
        status, data = self._http("POST", f"/auth/v1/token?grant_type={grant}", body, auth=False)
        if status != 200:
            msg = (data or {}).get("error_description") or (data or {}).get("msg") or (data or {}).get("message") or str(status)
            raise AuthError(msg)
        self._apply_session(data)

    def _apply_session(self, data: dict) -> None:
        self.access_token = data["access_token"]
        self.uid = data["user"]["id"]
        self.expires = time.time() + int(data.get("expires_in", 3600)) - 60
        self.cfg["refresh_token"] = data.get("refresh_token", "")
        self.cfg["email"] = data["user"].get("email") or self.cfg.get("email", "")
        self._save_cfg()

    def sign_in(self, email: str, password: str) -> None:
        with self._mu:
            self._auth_call("password", {"email": email, "password": password})

    def sign_up(self, email: str, password: str) -> None:
        """註冊新帳號。專案沒要求信箱驗證 → 直接登入；要求驗證 → 拋 ConfirmNeeded（要去信箱點連結）；
        專案關閉公開註冊 → 拋 SignupClosed。密碼一樣不會存到本機。"""
        with self._mu:
            status, data = self._http("POST", "/auth/v1/signup", {"email": email, "password": password}, auth=False)
            data = data if isinstance(data, dict) else {}
            if status != 200:
                code = str(data.get("error_code") or data.get("code") or "")
                msg = data.get("msg") or data.get("error_description") or data.get("message") or str(status)
                if code == "signup_disabled" or "signups not allowed" in msg.lower():
                    raise SignupClosed(msg)
                if code in ("user_already_exists", "email_exists") or "already registered" in msg.lower():
                    raise AuthError("這個電子郵件已經註冊過了，請直接登入")
                if code == "weak_password" or "password should be" in msg.lower():
                    raise AuthError("密碼太弱：至少 6 個字元（建議 12 字以上、混合大小寫與數字）")
                raise AuthError(msg)
            if data.get("access_token"):
                self._apply_session(data)
                return
            if data.get("identities") == []:         # 要求信箱驗證時，重複註冊不會報錯，而是回一個沒有 identities 的假使用者
                raise AuthError("這個電子郵件已經註冊過了，請直接登入")
            self.cfg["email"] = email
            self._save_cfg()
            raise ConfirmNeeded(email)

    def sign_out(self) -> None:
        with self._mu:
            self.cfg["refresh_token"] = ""
            self.access_token = ""
            self.uid = ""
            self._save_cfg()

    def _token(self) -> str:
        with self._mu:
            if self.access_token and time.time() < self.expires:
                return self.access_token
            if not self.cfg.get("refresh_token"):
                raise AuthError("尚未登入")
            self._auth_call("refresh_token", {"refresh_token": self.cfg["refresh_token"]})
            return self.access_token

    # ── transport 介面（和 JS 版 supabaseTransport 一致）──
    def _rest(self, method, query: str, body=None, prefer: str | None = None):
        headers = {"Prefer": prefer} if prefer else {}
        status, data = self._http(method, f"/rest/v1/{TABLE}{query}", body, headers)
        if status in (404,) or (isinstance(data, dict) and data.get("code") in ("PGRST205", "42P01")):
            raise MissingTable("找不到 notevault 資料表，請先到 Supabase 執行 tools/notevault_cloud.sql")
        return status, data

    def _uid(self) -> str:
        self._token()
        return self.uid

    def list(self) -> list[dict]:
        st, data = self._rest("GET", f"?select=key,rev&uid=eq.{urllib.parse.quote(self._uid())}")
        if st != 200:
            raise CloudError(f"讀取失敗（{st}）：{(data or {}).get('message')}")
        return data

    def get(self, key: str) -> dict | None:
        st, data = self._rest("GET", f"?select=rev,payload&uid=eq.{urllib.parse.quote(self._uid())}&key=eq.{urllib.parse.quote(key)}&limit=1")
        if st != 200:
            raise CloudError(f"讀取失敗（{st}）：{(data or {}).get('message')}")
        return data[0] if data else None

    def insert(self, key: str, payload: str) -> dict:
        st, data = self._rest("POST", "", {"uid": self._uid(), "key": key, "payload": payload, "rev": 1, "updated": _iso()},
                              prefer="return=representation")
        if st in (200, 201):
            return {"ok": True, "rev": 1}
        if st == 409 or (isinstance(data, dict) and data.get("code") == "23505"):
            return {"ok": False}
        raise CloudError(f"上傳失敗（{st}）：{(data or {}).get('message')}")

    def update(self, key: str, payload: str, expect_rev: int) -> dict:
        st, data = self._rest("PATCH", f"?uid=eq.{urllib.parse.quote(self._uid())}&key=eq.{urllib.parse.quote(key)}&rev=eq.{expect_rev}",
                              {"payload": payload, "rev": expect_rev + 1, "updated": _iso()}, prefer="return=representation")
        if st not in (200, 204):
            raise CloudError(f"上傳失敗（{st}）：{(data or {}).get('message')}")
        return {"ok": True, "rev": expect_rev + 1} if data else {"ok": False}

    def remove(self, key: str) -> None:
        st, data = self._rest("DELETE", f"?uid=eq.{urllib.parse.quote(self._uid())}&key=eq.{urllib.parse.quote(key)}")
        if st not in (200, 204):
            raise CloudError(f"刪除失敗（{st}）：{(data or {}).get('message')}")


def _iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + f".{int(time.time() * 1000) % 1000:03d}Z"


# ───────────────────────── 同步引擎（對應 docs/nvsync.js）─────────────────────────
class Syncer:
    """transport 需有 list/get/insert/update/remove（SupabaseClient 或測試用假的）。meta 存在 meta_path。"""

    def __init__(self, vault: Vault, transport, meta_path: Path):
        self.vault, self.t, self.meta_path = vault, transport, Path(meta_path)
        self._run_mu = threading.Lock()
        self.status, self.text = "off", ""
        self.changed = set()                    # 這次同步中被雲端改到的筆記本 id（"vault" = 索引）；UI 用來重新整理
        try:
            self.meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.meta = {}
        self.meta.setdefault("synced", {})

    def _persist(self) -> None:
        self.meta_path.parent.mkdir(parents=True, exist_ok=True)
        self.meta_path.write_text(json.dumps(self.meta), encoding="utf-8")

    def _set(self, key: str, rev: int, h: str) -> None:
        self.meta["synced"][key] = {"rev": rev, "h": h}
        self._persist()

    def reset(self) -> None:
        self.meta = {"synced": {}}
        self._persist()

    # ── 索引 ──
    def _sync_vault(self, revs: dict) -> str:
        v = self.vault
        s = self.meta["synced"].get("vault")
        local = json.dumps(v.sync_index()) if v.is_setup else None
        dirty = bool(local) and (not s or _sha(local) != s["h"])
        rr = revs.get("vault")
        remote_changed = rr is not None and (not s or rr > s["rev"])
        if not dirty and not remote_changed:
            return "ok"
        for _ in range(5):
            row = self.t.get("vault")
            s2 = self.meta["synced"].get("vault")
            if row is None:
                if not local:
                    return "ok"
                payload = json.dumps(v.sync_index())
                r = self.t.insert("vault", payload)
                if not r["ok"]:
                    continue
                self._set("vault", r["rev"], _sha(payload))
                return "ok"
            remote = json.loads(row["payload"])
            if not s2 or row["rev"] > s2["rev"]:
                if not v.is_setup:                                  # 新裝置：直接採用雲端的密碼庫
                    v.adopt_index(remote)
                    self._set("vault", row["rev"], _sha(json.dumps(v.sync_index())))
                    self.changed.add("vault")
                    return "ok"
                try:
                    merged = cloudmerge.merge_index(v.sync_index(), remote)
                except cloudmerge.VaultMismatch:
                    return "mismatch"
                v.apply_index(merged)
                self.changed.add("vault")
                now = json.dumps(v.sync_index())
                if cloudmerge.stable(v.sync_index()) == cloudmerge.stable(remote):
                    self._set("vault", row["rev"], _sha(now))
                    return "ok"
                r = self.t.update("vault", now, row["rev"])
                if not r["ok"]:
                    continue
                self._set("vault", r["rev"], _sha(now))
                return "ok"
            now = json.dumps(v.sync_index())
            if _sha(now) == s2["h"]:
                return "ok"
            r = self.t.update("vault", now, row["rev"])
            if not r["ok"]:
                continue
            self._set("vault", r["rev"], _sha(now))
            return "ok"
        raise CloudError("同步競爭太多次，請稍後再試")

    # ── 筆記本 ──
    def _sync_notebook(self, nb_id: str, revs: dict) -> str:
        v, key = self.vault, "nb:" + nb_id
        s = self.meta["synced"].get(key)

        def local_payload():
            b = v.read_blob(nb_id)
            return None if b is None else base64.b64encode(b).decode("ascii")

        lp = local_payload()
        dirty = lp is not None and (not s or _sha(lp) != s["h"])
        rr = revs.get(key)
        if not dirty and not (rr is not None and (not s or rr > s["rev"])):
            return "ok"
        for _ in range(5):
            row = self.t.get(key)
            s2 = self.meta["synced"].get(key)
            lp = local_payload()
            dirty = lp is not None and (not s2 or _sha(lp) != s2["h"])
            if row is None:
                if lp is None:
                    return "ok"
                r = self.t.insert(key, lp)
                if not r["ok"]:
                    continue
                self._set(key, r["rev"], _sha(lp))
                return "ok"
            if not s2 or row["rev"] > s2["rev"]:
                remote_blob = base64.b64decode(row["payload"])
                if lp is None or not dirty:                          # 本機沒改過：直接採用雲端
                    v.write_blob(nb_id, remote_blob)
                    self._set(key, row["rev"], _sha(row["payload"]))
                    self.changed.add(nb_id)
                    return "ok"
                if not v.unlocked:                                   # 兩邊都改過：要金鑰才能合併
                    return "needunlock"
                same = v.merge_remote_blob(nb_id, remote_blob)
                self.changed.add(nb_id)
                now = local_payload()
                if same:
                    self._set(key, row["rev"], _sha(now))
                    return "ok"
                r = self.t.update(key, now, row["rev"])
                if not r["ok"]:
                    continue
                self._set(key, r["rev"], _sha(now))
                return "ok"
            if not dirty:
                return "ok"
            r = self.t.update(key, lp, row["rev"])
            if not r["ok"]:
                continue
            self._set(key, r["rev"], _sha(lp))
            return "ok"
        raise CloudError("同步競爭太多次，請稍後再試")

    def _cycle(self) -> str:
        v = self.vault
        revs = {r["key"]: r["rev"] for r in self.t.list()}
        if self._sync_vault(revs) == "mismatch":
            return "mismatch"
        if not v.is_setup:
            return "ok"
        dead = v.sync_index().get("deleted_nbs", {})
        for key in list(revs):
            if key.startswith("nb:") and key[3:] in dead:           # 已刪除的筆記本：把雲端那一列也清掉
                self.t.remove(key)
                self.meta["synced"].pop(key, None)
        ids = set(v.sync_blob_ids()) | {k[3:] for k in revs if k.startswith("nb:") and k[3:] not in dead}
        known = {n["id"] for n in v.sync_index().get("notebooks", [])}
        need = False
        for nb_id in sorted(ids & known):
            if self._sync_notebook(nb_id, revs) == "needunlock":
                need = True
        return "needunlock" if need else "ok"

    def sync(self) -> tuple[str, str]:
        """執行一次完整同步。回傳 (狀態, 說明)：saved / needunlock / mismatch / offline / error。同時只會跑一個。"""
        if not self._run_mu.acquire(blocking=False):
            return self.status, self.text
        try:
            self.changed = set()
            try:
                r = self._cycle()
                self.status, self.text = {"ok": ("saved", "已同步"), "needunlock": ("needunlock", "有筆記本兩邊都改過，解鎖後會自動合併"),
                                          "mismatch": ("mismatch", "雲端是另一個密碼庫，沒有動任何資料")}[r]
            except OfflineError:
                self.status, self.text = "offline", "離線，恢復連線後會自動同步"
            except MissingTable as e:
                self.status, self.text = "error", str(e)
            except AuthError as e:
                self.status, self.text = "error", f"登入失效，請重新登入（{e}）"
            except (CloudError, VaultError, ValueError, KeyError) as e:
                self.status, self.text = "error", f"同步失敗：{e}"
            return self.status, self.text
        finally:
            self._run_mu.release()

    def use_cloud(self) -> None:
        """衝突處理：改用雲端（清空本機後下載）。"""
        self.vault.wipe_everything()
        self.reset()

    def overwrite_cloud(self) -> None:
        """衝突處理：用本機覆蓋雲端（先清空雲端所有列；呼叫端必須已讓使用者明確確認）。"""
        for r in self.t.list():
            self.t.remove(r["key"])
        self.reset()
