"""產生 Python ↔ JavaScript 合併行為一致性的測試資料 tests/fixtures/merge_cases.json。

固定亂數種子，內容含手寫情境與隨機模擬（兩台裝置各自隨機增刪改再合併）。
expect 由 cloudmerge.py 算出；JS 版（docs/nvmerge.js）的測試要得出一模一樣的結果。
格式一變動才需要重跑並提交。
"""
import copy
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from notevault import cloudmerge as cm  # noqa: E402

NOW = 1_800_000_000_000
T0 = NOW - 10_000_000


def entry(i, memo="m", **kw):
    e = {"id": f"e{i}", "url": f"site{i}.com", "memo": memo, "user": "", "pw": "", "added": T0 + i}
    e.update(kw)
    return e


def edit_random(rng, data, t):
    """模擬使用者在 t 時刻做一次隨機修改，並蓋章。回傳新資料。"""
    prev = copy.deepcopy(data)
    cur = copy.deepcopy(data)
    r = rng.random()
    live = cur["entries"]
    if r < 0.3 or not live:
        n = rng.randrange(1000)
        live.append(entry(n, memo=f"new{n}", added=t))
        live[-1]["id"] = f"n{n}-{t % 997}"
    elif r < 0.6:
        rng.choice(live)["memo"] = f"edit{rng.randrange(100)}"
    elif r < 0.8:
        live.remove(rng.choice(live))
    elif r < 0.95:
        cur["notes"] = f"note{rng.randrange(100)}"
    else:
        cur["sort"] = "desc" if cur.get("sort") != "desc" else "asc"
    return cm.stamp_notebook(prev, cur, t)


def base_notebook():
    data = {"version": 1, "entries": [entry(i) for i in range(1, 5)], "notes": "hello", "sort": "asc"}
    return cm.stamp_notebook(None, data, T0)


def main():
    rng = random.Random(1618)
    cases = []

    def add(t):
        cases.append((t[0], copy.deepcopy(t[1]), copy.deepcopy(t[2])))

    # ── 筆記本：手寫情境 ──
    base = base_notebook()

    def sync_to(dev):  # 兩台「剛同步完」都從 base 出發
        return copy.deepcopy(dev)

    a, b = sync_to(base), sync_to(base)
    a["entries"][0]["memo"] = "A改"
    cm.stamp_notebook(base, a, T0 + 1000)
    add(("A 改、B 沒動 → 採用 A", a, b))

    a, b = sync_to(base), sync_to(base)
    a["entries"][0]["memo"] = "A改"; cm.stamp_notebook(base, a, T0 + 1000)
    b["entries"][0]["memo"] = "B改"; cm.stamp_notebook(base, b, T0 + 2000)
    add(("同一筆兩邊都改 → 留較新並產生衝突備份", a, b))

    a, b = sync_to(base), sync_to(base)
    a["entries"][1]["memo"] = "A改2"; cm.stamp_notebook(base, a, T0 + 1000)
    b["entries"][2]["memo"] = "B改3"; cm.stamp_notebook(base, b, T0 + 1100)
    add(("不同筆各改各的 → 都保留", a, b))

    a, b = sync_to(base), sync_to(base)
    a["entries"] = [e for e in a["entries"] if e["id"] != "e1"]; cm.stamp_notebook(base, a, T0 + 1000)
    add(("A 刪、B 沒動 → 刪除生效", a, b))

    a, b = sync_to(base), sync_to(base)
    a["entries"] = [e for e in a["entries"] if e["id"] != "e1"]; cm.stamp_notebook(base, a, T0 + 1000)
    b["entries"][0]["memo"] = "B在A刪之後才改"; cm.stamp_notebook(base, b, T0 + 500)
    add(("A 刪、B 改了同一筆（B 的修改時間較早但是對舊版）→ 刪除生效", a, b))

    a, b = sync_to(base), sync_to(base)
    a["entries"] = [e for e in a["entries"] if e["id"] != "e1"]; cm.stamp_notebook(base, a, T0 + 1000)
    mid = copy.deepcopy(base); mid["entries"][0]["memo"] = "先改"; cm.stamp_notebook(base, mid, T0 + 100)
    b = mid; b["entries"][0]["memo"] = "再改"; cm.stamp_notebook(mid, b, T0 + 2000)
    add(("A 刪了舊版、B 之後改過 → 保留 B 的修改（編輯勝過刪除）", a, b))

    a, b = sync_to(base), sync_to(base)
    a["notes"] = "A的筆記"; cm.stamp_notebook(base, a, T0 + 1000)
    add(("筆記只有 A 改", a, b))
    b["notes"] = "B的筆記"; cm.stamp_notebook(base, b, T0 + 2000)
    add(("筆記兩邊都改 → 留較新並附上另一份", a, b))

    a, b = sync_to(base), sync_to(base)
    a["sort"] = "desc"; cm.stamp_notebook(base, a, T0 + 1000)
    add(("排序方向只有 A 改", a, b))

    a = sync_to(base)
    b = cm.stamp_notebook(None, {"version": 1, "entries": [], "notes": "", "sort": "asc"}, T0 + 5)
    add(("空的 B（全新裝置）不會洗掉 A", a, b))

    legacy = {"version": 1, "entries": [entry(1), entry(2)], "notes": "old", "sort": "asc"}   # 沒有時間戳的舊資料
    a, b = copy.deepcopy(legacy), copy.deepcopy(legacy)
    add(("舊資料（無時間戳）兩邊相同", a, b))
    b = cm.stamp_notebook(legacy, copy.deepcopy(legacy), T0 + 10)
    b["entries"][0]["memo"] = "新"; cm.stamp_notebook(legacy, b, T0 + 10)
    add(("舊資料 vs 蓋過章的修改", copy.deepcopy(legacy), b))

    # 清單項目（kind == "item"）：兩邊同時改 → 留較新的，不產生衝突副本（網址才會）
    item = {"id": "i1", "kind": "item", "text": "牛奶", "done": False, "added": T0 + 50, "url": ""}
    ibase = copy.deepcopy(base)
    ibase["entries"].append(item)
    cm.stamp_notebook(base, ibase, T0 + 60)
    a, b = sync_to(ibase), sync_to(ibase)
    next(e for e in a["entries"] if e["id"] == "i1")["done"] = True; cm.stamp_notebook(ibase, a, T0 + 1000)
    next(e for e in b["entries"] if e["id"] == "i1")["text"] = "牛奶 2 瓶"; cm.stamp_notebook(ibase, b, T0 + 2000)
    add(("清單項目兩邊都改 → 留較新的、不產生衝突副本", a, b))

    a, b = sync_to(ibase), sync_to(ibase)
    next(e for e in a["entries"] if e["id"] == "i1")["done"] = True; cm.stamp_notebook(ibase, a, T0 + 1000)
    b["entries"] = [e for e in b["entries"] if e["id"] != "i1"]; cm.stamp_notebook(ibase, b, T0 + 2000)
    add(("清單項目 A 勾選、B 刪除（B 看的是舊版）→ 勾選勝過刪除", a, b))

    # 行程（kind == "event"）：同清單項目，兩邊同時改 → 留較新的、不產生衝突副本
    event = {"id": "v1", "kind": "event", "text": "開會", "date": "2026-12-10", "start": "09:00", "end": "", "note": "",
             "done": False, "added": T0 + 70, "url": ""}
    vbase = copy.deepcopy(base)
    vbase["entries"].append(event)
    cm.stamp_notebook(base, vbase, T0 + 80)
    a, b = sync_to(vbase), sync_to(vbase)
    next(e for e in a["entries"] if e["id"] == "v1")["done"] = True; cm.stamp_notebook(vbase, a, T0 + 1000)
    next(e for e in b["entries"] if e["id"] == "v1")["start"] = "14:00"; cm.stamp_notebook(vbase, b, T0 + 2000)
    add(("行程兩邊都改 → 留較新的、不產生衝突副本", a, b))

    a, b = sync_to(vbase), sync_to(vbase)
    next(e for e in a["entries"] if e["id"] == "v1")["date"] = "2026-12-11"; cm.stamp_notebook(vbase, a, T0 + 1000)
    b["entries"] = [e for e in b["entries"] if e["id"] != "v1"]; cm.stamp_notebook(vbase, b, T0 + 2000)
    add(("行程 A 改日期、B 刪除（B 看的是舊版）→ 改日期勝過刪除", a, b))

    # ── 筆記本：隨機模擬 ──
    for k in range(150):
        a, b = copy.deepcopy(base), copy.deepcopy(base)
        t = T0 + 1000
        for _ in range(rng.randrange(1, 6)):
            t += rng.randrange(1, 500)
            if rng.random() < 0.5:
                a = edit_random(rng, a, t)
            else:
                b = edit_random(rng, b, t)
        add((f"fuzz-{k}", a, b))

    out = []
    for name, x, y in cases:
        x, y = copy.deepcopy(x), copy.deepcopy(y)
        out.append({"kind": "notebook", "name": name, "a": x, "b": y, "now": NOW, "expect": cm.merge_notebook(x, y, NOW)})

    # ── 蓋章（stamp）──
    prev = base_notebook()
    cur = copy.deepcopy(prev)
    cur["entries"][0]["memo"] = "改"
    cur["entries"].pop(1)
    cur["entries"].append(entry(9, added=T0 + 9))
    cur["notes"] = "新筆記"
    cur["sort"] = "desc"
    out.append({"kind": "stamp", "name": "改/刪/增/筆記/排序", "prev": prev, "cur": copy.deepcopy(cur), "now": T0 + 777,
                "expect": cm.stamp_notebook(prev, cur, T0 + 777)})
    cur2 = copy.deepcopy(prev)
    cur2["entries"][0]["meta"] = {"title": "只有預覽快取變了"}
    out.append({"kind": "stamp", "name": "只有 meta 變不算修改", "prev": prev, "cur": copy.deepcopy(cur2), "now": T0 + 888,
                "expect": cm.stamp_notebook(prev, cur2, T0 + 888)})
    out.append({"kind": "stamp", "name": "全新內容", "prev": None,
                "cur": {"version": 1, "entries": [entry(1)], "notes": "x", "sort": "asc"}, "now": T0 + 5,
                "expect": cm.stamp_notebook(None, {"version": 1, "entries": [entry(1)], "notes": "x", "sort": "asc"}, T0 + 5)})

    # ── 索引 ──
    def idx(**kw):
        d = {"version": 1, "vault_id": "V1", "created": 1.7e9, "settings": {"grace_minutes": 0},
             "pw_kdf": {"name": "scrypt", "n": 32768, "r": 8, "p": 1, "salt": "AAAA"}, "pw_wrap": {"nonce": "n0", "ct": "c0"},
             "rec_kdf": {"name": "scrypt", "n": 32768, "r": 8, "p": 1, "salt": "BBBB"}, "rec_wrap": {"nonce": "n1", "ct": "c1"},
             "pw_u": 0, "rec_u": 0, "order_u": 0, "deleted_nbs": {},
             "notebooks": [{"id": "a1", "name": "甲", "color": "#00e5ff", "created": 1.7e9, "updated": 1.7e9, "nu": 0},
                           {"id": "b2", "name": "乙", "color": "#b57bff", "created": 1.7e9 + 1, "updated": 1.7e9 + 1, "nu": 0}]}
        d.update(kw)
        return d

    base_i = idx()
    icases = []
    x, y = copy.deepcopy(base_i), copy.deepcopy(base_i)
    x["notebooks"][0]["name"] = "甲改"; x["notebooks"][0]["nu"] = 100
    y["notebooks"][0]["name"] = "甲改B"; y["notebooks"][0]["nu"] = 200
    icases.append(("名稱兩邊改 → 較新", x, y))
    x, y = copy.deepcopy(base_i), copy.deepcopy(base_i)
    x["notebooks"].append({"id": "c3", "name": "丙", "color": "#00ff99", "created": 1.7e9 + 5, "updated": 1.7e9 + 5, "nu": 50})
    y["notebooks"].append({"id": "d4", "name": "丁", "color": "#ffbb00", "created": 1.7e9 + 6, "updated": 1.7e9 + 6, "nu": 60})
    icases.append(("兩邊各新增一本 → 都保留", x, y))
    x, y = copy.deepcopy(base_i), copy.deepcopy(base_i)
    x["notebooks"] = [n for n in x["notebooks"] if n["id"] != "a1"]; x["deleted_nbs"] = {"a1": 300}
    icases.append(("A 刪筆記本 → 刪除生效", x, y))
    x, y = copy.deepcopy(base_i), copy.deepcopy(base_i)
    x["pw_wrap"] = {"nonce": "nX", "ct": "cX"}; x["pw_kdf"]["salt"] = "XXXX"; x["pw_u"] = 400
    y["rec_wrap"] = {"nonce": "nY", "ct": "cY"}; y["rec_kdf"]["salt"] = "YYYY"; y["rec_u"] = 500
    icases.append(("A 換密碼、B 換救援碼 → 兩個都保留", x, y))
    x, y = copy.deepcopy(base_i), copy.deepcopy(base_i)
    x["notebooks"].reverse(); x["order_u"] = 600
    icases.append(("A 調整順序", x, y))
    x, y = copy.deepcopy(base_i), copy.deepcopy(base_i)
    x["settings"] = {"grace_minutes": 5}
    icases.append(("設定不同步（保留 a 的）", x, y))
    x = copy.deepcopy(base_i)
    y = {k: v for k, v in base_i.items() if k != "vault_id"}
    icases.append(("舊密碼庫沒有 vault_id", x, y))
    for name, x, y in icases:
        out.append({"kind": "index", "name": name, "a": x, "b": y, "expect": cm.merge_index(x, y)})
    out.append({"kind": "index-mismatch", "name": "不同密碼庫不可合併", "a": idx(vault_id="V1"), "b": idx(vault_id="V2")})

    path = ROOT / "tests" / "fixtures" / "merge_cases.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(out)} cases -> {path} ({path.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()

