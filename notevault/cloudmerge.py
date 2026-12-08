"""雲端同步用的「無狀態合併」（純函式，不依賴 Qt / 網路 / 加密；JS 版 docs/nvmerge.js 行為必須完全一致）。

為什麼不用 WorkPulse 那種三方合併：筆記本在雲端是密文，伺服器合併不了；客戶端也不想為每本筆記本再存一份
「上次同步的明文快照」。所以改成每筆資料自帶時間戳，兩份資料 a、b 直接合併，且 merge(a, b) == merge(b, a)
（可交換、可重複套用），不管同步順序如何最後都會收斂成同一份。

筆記本內容（解密後的 JSON）新增欄位（舊資料沒有這些欄位也能讀，視為 0）：
  entries[i].u / .p     這筆最後修改時間（毫秒）/ 修改前的版本時間（= 我是「看過 p 這個版本之後」才改的）
  tomb[]                刪除墓碑 [{id, u, p}]；p = 被刪掉的那個版本的 u
  notes_u / notes_p     筆記文字的同上兩個時間
  sort_u                排序方向的修改時間
索引（vault.json）新增欄位：
  vault_id              密碼庫識別碼（防止兩個不同的密碼庫互相覆蓋）
  pw_u / rec_u          主密碼包裝 / 救援碼包裝的修改時間
  notebooks[i].nu       名稱 / 顏色的修改時間；deleted_nbs {id: 刪除時間}；order_u 排序修改時間

衝突原則：絕不默默丟資料。兩台「各自在看過同一版之後」都改了同一筆 → 留較新的，另一份存成「【衝突備份】」副本。
"""
from __future__ import annotations

import copy
import json

DAY_MS = 86_400_000
TOMB_KEEP_MS = 180 * DAY_MS
IGNORED_KEYS = ("u", "p", "meta")          # 比較「內容有沒有變」時忽略（meta 是網站預覽快取，兩台各抓一次不算衝突）
NOTES_MARK = "\n\n──── 衝突備份（另一台的筆記版本）────\n"
CONFLICT_TAG = "【衝突備份】"
ITEM_KIND = "item"                          # entries 裡 kind == "item" 的是「清單」項目（{id, kind, text, done, added}），其餘是網址
EVENT_KIND = "event"                        # kind == "event" 的是「行程」（{id, kind, text, date, start, end, note, done, added}），見 schedule.py
NO_CONFLICT_COPY_KINDS = (ITEM_KIND, EVENT_KIND)   # 這兩種兩邊同時改時留較新的，不產生「【衝突備份】」副本（那是給網址的）


class VaultMismatch(Exception):
    """兩邊是不同的密碼庫（vault_id 不同）— 不可合併，要讓使用者選擇。"""


def stable(x) -> str:
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _content(e: dict) -> str:
    return stable({k: v for k, v in e.items() if k not in IGNORED_KEYS})


def _u(x: dict | None, key: str = "u") -> int:
    return int((x or {}).get(key) or 0)


def _newer(a: dict, b: dict, key: str = "u") -> tuple[dict, dict]:
    """回傳 (較新, 較舊)；時間相同時用內容排序，確保 merge(a,b) == merge(b,a)。"""
    ua, ub = _u(a, key), _u(b, key)
    if ua != ub:
        return (a, b) if ua > ub else (b, a)
    return (a, b) if stable(a) >= stable(b) else (b, a)


# ───────────────────────── 蓋時間戳（本機修改時）─────────────────────────
def stamp_notebook(prev: dict | None, cur: dict, now: int) -> dict:
    """把「這次存檔相對於上次存檔」的修改蓋上時間戳（就地修改 cur 並回傳）。
    prev = 上次存的內容（None = 全新）。只用在使用者自己的修改；合併結果不要再蓋章。"""
    prev = prev or {}
    pe = {e["id"]: e for e in prev.get("entries", []) if "id" in e}
    tombs = {t["id"]: dict(t) for t in prev.get("tomb", []) if "id" in t}
    cur_ids = set()
    for e in cur.get("entries", []):
        cur_ids.add(e["id"])
        old = pe.get(e["id"])
        if old is None:
            if not _u(e):                      # 合併 / 匯入來的資料自帶時間，不覆蓋
                e["u"], e["p"] = now, 0
            tombs.pop(e["id"], None)
        elif _content(e) == _content(old):     # 沒改：沿用舊時間
            e["u"], e["p"] = _u(old), _u(old, "p")
        else:                                  # 改過：記下「我是從哪個版本改的」
            e["p"] = _u(old)
            e["u"] = max(now, _u(old) + 1)
    for eid, old in pe.items():
        if eid not in cur_ids:                 # 被刪掉 → 墓碑
            tombs[eid] = {"id": eid, "u": max(now, _u(old) + 1), "p": _u(old)}
    cur["tomb"] = sorted(tombs.values(), key=lambda t: t["id"])

    notes = cur.get("notes", "")
    if notes != prev.get("notes", ""):
        cur["notes_p"] = _u(prev, "notes_u")
        cur["notes_u"] = max(now, _u(prev, "notes_u") + 1)
    else:
        cur["notes_u"], cur["notes_p"] = _u(prev, "notes_u"), _u(prev, "notes_p")
    sort = cur.get("sort", "asc")
    cur["sort_u"] = now if (sort != prev.get("sort", "asc") and prev) else _u(prev, "sort_u")
    return cur


# ───────────────────────── 合併：筆記本內容 ─────────────────────────
def merge_notebook(a: dict, b: dict, now: int) -> dict:
    out = {"version": max(int(a.get("version") or 1), int(b.get("version") or 1))}
    la = {e["id"]: e for e in a.get("entries", []) if "id" in e}
    lb = {e["id"]: e for e in b.get("entries", []) if "id" in e}
    ta = {t["id"]: t for t in a.get("tomb", []) if "id" in t}
    tb = {t["id"]: t for t in b.get("tomb", []) if "id" in t}
    entries, tombs = [], []
    all_ids = set(la) | set(lb) | set(ta) | set(tb)
    for eid in sorted(all_ids):
        lives = [x for x in (la.get(eid), lb.get(eid)) if x is not None]
        dead = [x for x in (ta.get(eid), tb.get(eid)) if x is not None]
        tomb = max(dead, key=lambda t: (_u(t), stable(t))) if dead else None
        if lives:
            newer, older = (_newer(lives[0], lives[1]) if len(lives) == 2 else (lives[0], None))
            if tomb is not None and _u(newer) <= _u(tomb, "p"):
                tombs.append(copy.deepcopy(tomb))              # 刪的就是這個版本（或更舊）→ 維持刪除
                continue
            entries.append(copy.deepcopy(newer))
            dup_id = f"{older['id']}~c{_u(older)}" if older is not None else None
            if (older is not None and _content(older) != _content(newer) and _u(newer, "p") < _u(older)
                    and older.get("kind") not in NO_CONFLICT_COPY_KINDS   # 清單項目 / 行程（勾選 / 改字 / 改時間）兩邊同時改：以較新的為準，不生衝突副本
                    and dup_id not in all_ids):                # 備份已存在（或被使用者刪掉了）就不要再生一份
                dup = copy.deepcopy(older)                     # 兩邊各改了一次 → 留一份衝突備份
                dup["id"] = dup_id
                dup["memo"] = CONFLICT_TAG + (older.get("memo") or "")
                dup["p"] = 0
                entries.append(dup)
        elif tomb is not None:
            tombs.append(copy.deepcopy(tomb))
    out["entries"] = sorted(entries, key=lambda e: (e.get("added") or 0, e["id"]))
    out["tomb"] = [t for t in sorted(tombs, key=lambda t: t["id"]) if _u(t) >= now - TOMB_KEEP_MS]

    # 筆記
    na, nb = (a.get("notes") or ""), (b.get("notes") or "")
    if na == nb:
        out["notes"] = na
        out["notes_u"] = max(_u(a, "notes_u"), _u(b, "notes_u"))
        out["notes_p"] = _u(_newer(a, b, "notes_u")[0], "notes_p")
    else:
        newer, older = _newer(a, b, "notes_u") if _u(a, "notes_u") != _u(b, "notes_u") else (
            (a, b) if na >= nb else (b, a))
        out["notes_u"] = _u(newer, "notes_u")
        if ((older.get("notes") or "") and _u(newer, "notes_p") < _u(older, "notes_u")
                and (older.get("notes") or "") not in (newer.get("notes") or "")):   # 已經附在裡面就不要再附一次
            out["notes"] = (newer.get("notes") or "") + NOTES_MARK + older["notes"]
            out["notes_p"] = max(_u(newer, "notes_p"), _u(older, "notes_u"))
        else:
            out["notes"] = newer.get("notes") or ""
            out["notes_p"] = _u(newer, "notes_p")

    # 排序方向
    sa, sb = a.get("sort", "asc"), b.get("sort", "asc")
    if sa == sb:
        out["sort"], out["sort_u"] = sa, max(_u(a, "sort_u"), _u(b, "sort_u"))
    else:
        if _u(a, "sort_u") != _u(b, "sort_u"):
            w = a if _u(a, "sort_u") > _u(b, "sort_u") else b
        else:
            w = a if sa >= sb else b
        out["sort"], out["sort_u"] = w.get("sort", "asc"), _u(w, "sort_u")
    return out


# ───────────────────────── 合併：索引（vault.json）─────────────────────────
LOCAL_ONLY_KEYS = ("settings",)            # 各裝置自己的設定，不同步、不合併（保留 a = 本機的）


def merge_index(a: dict, b: dict) -> dict:
    ida, idb = a.get("vault_id"), b.get("vault_id")
    if ida and idb and ida != idb:
        raise VaultMismatch("兩邊是不同的密碼庫")
    out = {k: copy.deepcopy(v) for k, v in {**b, **a}.items() if k not in ("notebooks", "deleted_nbs")}
    out["vault_id"] = ida or idb
    if not out["vault_id"]:
        out.pop("vault_id")
    out["version"] = max(int(a.get("version") or 1), int(b.get("version") or 1))
    if a.get("created") is not None or b.get("created") is not None:
        out["created"] = min(x for x in (a.get("created"), b.get("created")) if x is not None)
    # 密碼 / 救援碼包裝：各自取較新的一組（kdf 與 wrap 一起走）
    for name, group in (("pw_u", ("pw_kdf", "pw_wrap")), ("rec_u", ("rec_kdf", "rec_wrap"))):
        ga = {k: a[k] for k in group if k in a}
        gb = {k: b[k] for k in group if k in b}
        ua, ub = _u(a, name), _u(b, name)
        if ua != ub:
            w, uw = (ga, ua) if ua > ub else (gb, ub)
        else:
            w, uw = (ga, ua) if stable(ga) >= stable(gb) else (gb, ub)
        for k in group:
            if k in w:
                out[k] = copy.deepcopy(w[k])
        out[name] = uw
    # 筆記本
    dead = dict(a.get("deleted_nbs") or {})
    for k, v in (b.get("deleted_nbs") or {}).items():
        dead[k] = max(int(v), int(dead.get(k, 0)))
    out["deleted_nbs"] = dict(sorted(dead.items()))
    na = {n["id"]: n for n in a.get("notebooks", [])}
    nb = {n["id"]: n for n in b.get("notebooks", [])}
    merged = {}
    for nid in set(na) | set(nb):
        if nid in dead:
            continue
        x, y = na.get(nid), nb.get(nid)
        if x is None or y is None:
            merged[nid] = copy.deepcopy(x or y)
            continue
        w = copy.deepcopy(_newer(x, y, "nu")[0])
        w["created"] = min(x.get("created") or 0, y.get("created") or 0) or w.get("created")
        w["updated"] = max(x.get("updated") or 0, y.get("updated") or 0)
        merged[nid] = w
    oa, ob = _u(a, "order_u"), _u(b, "order_u")
    if oa != ob:
        first = a if oa > ob else b
    else:
        first = a if [n["id"] for n in a.get("notebooks", [])] >= [n["id"] for n in b.get("notebooks", [])] else b
    seq = [n["id"] for n in first.get("notebooks", []) if n["id"] in merged]
    rest = sorted((i for i in merged if i not in seq), key=lambda i: (merged[i].get("created") or 0, i))
    out["notebooks"] = [merged[i] for i in seq + rest]
    out["order_u"] = max(oa, ob)
    return out
