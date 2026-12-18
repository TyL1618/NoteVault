"""清單項目的資料規則與「批次貼上」解析（純函式，不依賴 Qt；JS 版 docs/nvitems.js 行為必須完全一致）。

項目放在筆記本內容的 data["entries"] 裡，用 kind == "item" 跟網址區分：
    {"id", "kind": "item", "text", "done", "added", "url": ""}              （v0.3.6 起）
    + 選填 "group"（分組名稱，空 = 未分組）、"rating"（評分數字，例如 8.9）   （v0.5.0 起；沒有就不寫這個欄位）
舊版程式讀到多出來的欄位只會忽略；雲端合併把整筆當內容比較（cloudmerge.py），不用另外處理。

批次貼上的格式（把手機筆記整篇貼進來就能解析）：
  ***影集***  /  === 重刷電影 ===  /  # 未看電影   → 分組標題（之後的項目都歸在這一組）
  ===========  /  ---------                       → 分隔線，略過
  洛基 (Loki) ✓                                    → 行尾打勾 = 已完成
  沙丘1          ✓ 8.3                              → 打勾後面的數字（0～10）= 評分，不留在片名裡
  - 牛奶  /  1. 牛奶  /  [x] 牛奶  /  ☐ 牛奶         → 項目符號、編號、核取方塊都會自動去掉
共用測資：tests/fixtures/checklist_import_cases.json（桌面版 pytest 與 PWA node 測試都讀它）。
"""
from __future__ import annotations

import re
import time
import uuid

ITEM_KIND = "item"
MAX_TEXT = 500
MAX_GROUP = 40
ADDED_STEP = 0.001          # 批次加入時每一筆的 added 錯開 1 毫秒，排序才會照貼上的順序（不然同一瞬間建立、順序會亂）

_DECOR = "*＊=＝~～—–_＿-"
_RE_SEPARATOR = re.compile(rf"[{_DECOR}]{{3,}}")
_RE_HEADER = re.compile(rf"[{_DECOR}]{{3,}}\s*(.+?)\s*[{_DECOR}]{{3,}}")
_RE_MD_HEADER = re.compile(r"#{1,6}\s+(.+)")
_RE_BULLET = re.compile(r"[-•·●○■*＊]\s*")
_RE_CHECKED = re.compile(r"(?:\[[xX✓✔]\]|[☑✔✅✓√])\s*")
_RE_UNCHECKED = re.compile(r"(?:\[\s?\]|[☐□])\s*")
_RE_NUMBER = re.compile(r"[0-9]{1,3}[.、)）](?![0-9])\s*")
_RE_TAIL = re.compile(r"([✓✔✅☑√])\s*(10(?:\.0+)?|[0-9](?:\.[0-9]+)?)?$")


# ───────── 單筆項目 ─────────
def is_item(e: dict) -> bool:
    return e.get("kind") == ITEM_KIND


def new_item(text: str, group: str = "", rating: float | None = None, done: bool = False,
             added: float | None = None) -> dict:
    it = {"id": uuid.uuid4().hex[:10], "kind": ITEM_KIND, "text": text.strip()[:MAX_TEXT], "done": bool(done),
          "added": time.time() if added is None else added, "url": ""}
    group = (group or "").strip()[:MAX_GROUP]
    if group:
        it["group"] = group
    if rating is not None:
        it["rating"] = rating
    return it


def ordered(items: list[dict]) -> list[dict]:
    """沒完成的在上面（先加的在前），完成的沉到下面。"""
    return sorted(items, key=lambda e: (bool(e.get("done")), e.get("added") or 0, e.get("id", "")))


def counts(items: list[dict]) -> tuple[int, int]:
    """(已完成, 全部)"""
    return sum(1 for e in items if e.get("done")), len(items)


def group_of(e: dict) -> str:
    return (e.get("group") or "").strip()


def grouped(items: list[dict]) -> list[tuple[str, list[dict]]]:
    """依分組切開：[(分組名, 排好序的項目)]。未分組（""）排最前面，其餘依「最早加入」的順序；組內用 ordered()。"""
    first: dict[str, float] = {}
    for e in items:
        g = group_of(e)
        a = e.get("added") or 0
        first[g] = a if g not in first else min(first[g], a)
    names = sorted(first, key=lambda g: (g != "", first[g], g))
    return [(g, ordered([e for e in items if group_of(e) == g])) for g in names]


def rating_text(r) -> str:
    """評分顯示字（8.9 → "8.9"、9 → "9.0"）；沒有 / 不是數字回傳 ""。"""
    if isinstance(r, bool) or not isinstance(r, (int, float)):
        return ""
    return f"{r:.1f}"


def parse_rating(s: str) -> float | None:
    """使用者輸入的評分：空字串 = 清掉（None）；要是 0～10 的數字，否則 raise ValueError。"""
    s = s.strip()
    if not s:
        return None
    v = float(s)
    if not 0 <= v <= 10:
        raise ValueError("評分要在 0 到 10 之間")
    return round(v, 1)


# ───────── 批次貼上 ─────────
def _header(line: str) -> str | None:
    """None = 不是標題；"" = 分隔線；其他 = 分組名稱。"""
    if _RE_SEPARATOR.fullmatch(line):
        return ""
    m = _RE_HEADER.fullmatch(line) or _RE_MD_HEADER.fullmatch(line)
    return m.group(1).strip()[:MAX_GROUP] if m else None


def _parse_item(line: str) -> tuple[str, bool, float | None]:
    done = False
    s = line
    m = _RE_BULLET.match(s)
    if m:
        s = s[m.end():]
    m = _RE_NUMBER.match(s)
    if m:
        s = s[m.end():]
    m = _RE_CHECKED.match(s)
    if m:
        done, s = True, s[m.end():]
    else:
        m = _RE_UNCHECKED.match(s)
        if m:
            s = s[m.end():]
    rating = None
    m = _RE_TAIL.search(s)
    if m:
        done = True
        if m.group(2):
            rating = round(float(m.group(2)), 1)
        s = s[:m.start()]
    return re.sub(r"\s{2,}", " ", s).strip()[:MAX_TEXT], done, rating


def parse_import(text: str) -> list[dict]:
    """把貼上的文字拆成 [{"text", "group", "done", "rating"}]（rating 沒有就是 None）。"""
    group, out = "", []
    for raw in (text or "").splitlines():
        line = raw.replace("\ufeff", "").replace("\u3000", " ").replace("\t", " ").strip()
        if not line:
            continue
        h = _header(line)
        if h is not None:
            if h:
                group = h
            continue
        name, done, rating = _parse_item(line)
        if name:
            out.append({"text": name, "group": group, "done": done, "rating": rating})
    return out


def dedupe_key(text: str) -> str:
    """判斷「同一個項目」用：不分大小寫與空白，去掉含英文的括號（「怪醫豪斯 (house)」）和「 - 英文名」尾巴。"""
    t = text.lower()
    t = re.sub(r"[(（][^)）]*[a-z][^)）]*[)）]", "", t)
    t = re.split(r"\s[-–—]\s", t)[0]
    k = re.sub(r"\s+", "", t)
    return k or re.sub(r"\s+", "", text.lower())


def build_import(parsed: list[dict], existing: list[dict], now: float | None = None) -> tuple[list[dict], int]:
    """(要新增的項目, 略過的重複數)。已存在（含這次貼上裡重複）的項目略過；added 依貼上順序遞增。"""
    now = time.time() if now is None else now
    have = {dedupe_key(e.get("text", "")) for e in existing}
    items, dup = [], 0
    for p in parsed:
        k = dedupe_key(p["text"])
        if k in have:
            dup += 1
            continue
        have.add(k)
        items.append(new_item(p["text"], p.get("group", ""), p.get("rating"), p.get("done", False),
                              added=now + len(items) * ADDED_STEP))
    return items, dup
