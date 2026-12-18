"""清單項目的資料規則與「批次貼上」解析（純函式，不依賴 Qt；JS 版 docs/nvitems.js 行為必須完全一致）。

項目放在筆記本內容的 data["entries"] 裡，用 kind == "item" 跟網址區分：
    {"id", "kind": "item", "text", "done", "added", "url": ""}              （v0.3.6 起）
    + 選填 "group"（分組名稱，空 = 未分組）、"rating"（評分數字，例如 8.9）   （v0.5.0 起；沒有就不寫這個欄位）
    + 選填 "pitch"（最高音，例如 "A4"、"#A4"）                                （v0.6.0 起）
舊版程式讀到多出來的欄位只會忽略；雲端合併把整筆當內容比較（cloudmerge.py），不用另外處理。

批次貼上的格式（把手機筆記整篇貼進來就能解析）：
  ***影集***  /  === 重刷電影 ===  /  # 未看電影   → 分組標題（之後的項目都歸在這一組）
  ===========  /  ---------                       → 分隔線，略過
  洛基 (Loki) ✓                                    → 行尾打勾 = 已完成
  沙丘1          ✓ 8.3                              → 打勾後面的數字（0～10）= 評分，不留在片名裡
  - 牛奶  /  1. 牛奶  /  [x] 牛奶  /  ☐ 牛奶         → 項目符號、編號、核取方塊都會自動去掉
歌曲模式（批次貼上時勾選，給歌單用）：歌名後面的音名（A4、#A4、C5）→ 最高音 pitch；✓ 不算已完成（只是去掉）。
  再貼一次含音名的表：歌名一樣的項目會自動補上最高音（不覆蓋已有的），不會重複新增。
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
             added: float | None = None, pitch: str | None = None) -> dict:
    it = {"id": uuid.uuid4().hex[:10], "kind": ITEM_KIND, "text": text.strip()[:MAX_TEXT], "done": bool(done),
          "added": time.time() if added is None else added, "url": ""}
    group = (group or "").strip()[:MAX_GROUP]
    if group:
        it["group"] = group
    if rating is not None:
        it["rating"] = rating
    if pitch:
        it["pitch"] = pitch
    return it


def ordered(items: list[dict]) -> list[dict]:
    """沒完成的在上面（先加的在前），完成的沉到下面。"""
    return sorted(items, key=lambda e: (bool(e.get("done")), e.get("added") or 0, e.get("id", "")))


def counts(items: list[dict]) -> tuple[int, int]:
    """(已完成, 全部)"""
    return sum(1 for e in items if e.get("done")), len(items)


def group_of(e: dict) -> str:
    return (e.get("group") or "").strip()


SORT_MODES = ("added", "len", "pitch", "name")        # 加入順序 / 字數 / 最高音 / 名稱


def sorted_items(items: list[dict], mode: str = "added") -> list[dict]:
    """沒完成的在上面、完成的沉底；同一類裡依 mode 排：added 加入順序、len 字數少的在前、pitch 最高音低的在前（沒有的最後）、name 名稱。"""
    def key(e: dict):
        text = e.get("text", "")
        if mode == "len":
            k = (len(text), text.lower())
        elif mode == "pitch":
            v = pitch_value(e.get("pitch"))
            k = (v is None, v or 0, len(text), text.lower())
        elif mode == "name":
            k = (text.lower(),)
        else:
            k = ()
        return (bool(e.get("done")), k, e.get("added") or 0, e.get("id", ""))
    return sorted(items, key=key)


def grouped(items: list[dict], mode: str = "added") -> list[tuple[str, list[dict]]]:
    """依分組切開：[(分組名, 排好序的項目)]。未分組（""）排最前面，其餘依「最早加入」的順序；組內用 sorted_items(mode)。"""
    first: dict[str, float] = {}
    for e in items:
        g = group_of(e)
        a = e.get("added") or 0
        first[g] = a if g not in first else min(first[g], a)
    names = sorted(first, key=lambda g: (g != "", first[g], g))
    return [(g, sorted_items([e for e in items if group_of(e) == g], mode)) for g in names]


# ───────── 最高音 ─────────
_RE_PITCH = re.compile(r"(#?)([A-G])(#?)(-?[0-8])")
_RE_PITCH_TAIL = re.compile(r"\s+(#?[A-G]#?-?[0-8])$")
_PITCH_BASE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def parse_pitch(s: str | None) -> str | None:
    """整理使用者輸入的音名：A4、a4、#A4、A#4 → "A4" / "#A4"（升記號一律放前面，跟你手打的習慣一樣）。
    空字串 → None（清掉）；格式不對 raise ValueError。"""
    s = (s or "").strip().upper().replace("♯", "#")
    if not s:
        return None
    m = _RE_PITCH.fullmatch(s)
    if not m:
        raise ValueError("最高音請輸入像 A4、#A4、C5 這樣的音名")
    return ("#" if (m.group(1) or m.group(3)) else "") + m.group(2) + m.group(4)


def pitch_value(p: str | None) -> int | None:
    """音名 → 可比大小的半音數（C0 = 0，A4 = 57）；沒有 / 看不懂 = None。"""
    try:
        c = parse_pitch(p)
    except ValueError:
        return None
    if not c:
        return None
    sharp = c.startswith("#")
    c = c.lstrip("#")
    return 12 * int(c[1:]) + _PITCH_BASE[c[0]] + (1 if sharp else 0)


def pitch_level(p: str | None, top: str | None) -> str:
    """跟「我的最高音」比：ok 唱得到、edge 高 1～2 個半音（勉強）、high 更高、"" = 沒資料可比。"""
    v, t = pitch_value(p), pitch_value(top)
    if v is None or t is None:
        return ""
    return "ok" if v <= t else "edge" if v - t <= 2 else "high"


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


def _parse_item(line: str, songs: bool = False) -> tuple[str, bool, float | None, str | None]:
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
    rating = pitch = None
    if songs:
        m = _RE_PITCH_TAIL.search(s)
        if m and s[:m.start()].strip():
            pitch = parse_pitch(m.group(1))
            s = s[:m.start()]
    m = _RE_TAIL.search(s)
    if m:
        done = True
        if m.group(2):
            rating = round(float(m.group(2)), 1)
        s = s[:m.start()]
    if songs:
        done = False                         # 歌曲模式：✓ 的意思已經不確定，一律當成「還沒錄」
    return re.sub(r"\s{2,}", " ", s).strip()[:MAX_TEXT], done, rating, pitch


def parse_import(text: str, songs: bool = False) -> list[dict]:
    """把貼上的文字拆成 [{"text", "group", "done", "rating"}]（rating 沒有就是 None）。
    songs=True（歌曲模式）時每筆多一個 "pitch"（最高音，沒有就是 None），且 done 一律 False。"""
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
        name, done, rating, pitch = _parse_item(line, songs)
        if name:
            row = {"text": name, "group": group, "done": done, "rating": rating}
            if songs:
                row["pitch"] = pitch
            out.append(row)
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
                              added=now + len(items) * ADDED_STEP, pitch=p.get("pitch")))
    return items, dup


def fill_pitch(parsed: list[dict], existing: list[dict], new_items: list[dict]) -> int:
    """歌曲模式：依歌名把貼上的最高音補到「還沒有最高音」的項目（已存在的 + 這次新增的；不覆蓋已有的）。回傳補了幾個。"""
    idx: dict[str, dict] = {}
    for e in [*existing, *new_items]:
        idx.setdefault(dedupe_key(e.get("text", "")), e)
    n = 0
    for p in parsed:
        e = idx.get(dedupe_key(p["text"])) if p.get("pitch") else None
        if e is not None and not e.get("pitch"):
            e["pitch"] = p["pitch"]
            n += 1
    return n
