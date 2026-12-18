"""清單項目的資料規則與批次貼上解析（純函式）。與 PWA 共用 tests/fixtures/checklist_import_cases.json。"""
import json
from pathlib import Path

import pytest

from notevault import itemtools as T

CASES = json.loads((Path(__file__).parent / "fixtures" / "checklist_import_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES["parse"], ids=[c["name"] for c in CASES["parse"]])
def test_parse_import(case):
    assert T.parse_import(case["input"]) == case["expect"]


@pytest.mark.parametrize("text,key", CASES["keys"])
def test_dedupe_key(text, key):
    assert T.dedupe_key(text) == key


@pytest.mark.parametrize("case", CASES["dedupe"], ids=[c["name"] for c in CASES["dedupe"]])
def test_build_import_dedupe_and_order(case):
    existing = [T.new_item(t) for t in case["existing"]]
    items, dup = T.build_import(T.parse_import(case["input"]), existing, now=1000.0)
    assert [i["text"] for i in items] == case["expect_added"] and dup == case["expect_dup"]
    assert [i["added"] for i in items] == sorted(i["added"] for i in items) and len({i["id"] for i in items}) == len(items)
    assert T.ordered(items) == items                                   # 照貼上順序排（added 有錯開）


def test_new_item_optional_fields_only_when_set():
    plain = T.new_item("牛奶")
    assert "group" not in plain and "rating" not in plain and plain["url"] == ""
    rich = T.new_item("沙丘", group=" 電影 ", rating=8.3, done=True)
    assert rich["group"] == "電影" and rich["rating"] == 8.3 and rich["done"] is True


def test_grouped_order_ungrouped_first_then_first_added():
    mk = lambda i, g, a, d=False: {"id": i, "kind": "item", "text": i, "group": g, "added": a, "done": d}
    items = [mk("b1", "B", 5), mk("a1", "A", 3, True), mk("a2", "A", 9), mk("n1", "", 20), mk("b0", "B", 1)]
    out = T.grouped(items)
    assert [g for g, _ in out] == ["", "B", "A"]                       # 未分組最前；B 最早加入（1）排在 A（3）前
    assert [e["id"] for e in dict(out)["A"]] == ["a2", "a1"]           # 組內完成的沉底


def test_rating_helpers():
    assert T.rating_text(8.3) == "8.3" and T.rating_text(9) == "9.0" and T.rating_text(None) == "" and T.rating_text("x") == ""
    assert T.parse_rating(" 8.35 ") == 8.3 or T.parse_rating(" 8.35 ") == 8.4
    assert T.parse_rating("") is None
    for bad in ("11", "-1", "abc"):
        with pytest.raises(ValueError):
            T.parse_rating(bad)


# ───────── v0.6.0：歌曲模式 / 最高音 / 排序（與 PWA 共用測資）─────────
@pytest.mark.parametrize("case", CASES["songs_parse"], ids=[c["name"] for c in CASES["songs_parse"]])
def test_parse_import_songs_mode(case):
    assert T.parse_import(case["input"], songs=True) == case["expect"]


def test_songs_mode_is_opt_in():
    assert T.parse_import("天后 F4\n", songs=False) == [{"text": "天后 F4", "group": "", "done": False, "rating": None}]


@pytest.mark.parametrize("text,value", CASES["pitch_values"])
def test_pitch_value(text, value):
    assert T.pitch_value(text) == value


@pytest.mark.parametrize("raw,canon", CASES["pitch_parse"])
def test_parse_pitch(raw, canon):
    assert T.parse_pitch(raw) == canon


@pytest.mark.parametrize("bad", CASES["pitch_bad"])
def test_parse_pitch_rejects(bad):
    with pytest.raises(ValueError):
        T.parse_pitch(bad)


@pytest.mark.parametrize("p,top,level", CASES["pitch_level"])
def test_pitch_level(p, top, level):
    assert T.pitch_level(p, top) == level


@pytest.mark.parametrize("case", CASES["songs_dedupe"], ids=[c["name"] for c in CASES["songs_dedupe"]])
def test_songs_import_merges_pitch_into_existing(case):
    existing = [T.new_item(e["text"], pitch=e.get("pitch")) for e in case["existing"]]
    parsed = T.parse_import(case["input"], songs=True)
    items, dup = T.build_import(parsed, existing, now=1.0)
    filled = T.fill_pitch(parsed, existing, items)
    assert [{"text": i["text"], "pitch": i.get("pitch")} for i in items] == [{"text": a["text"], "pitch": a["pitch"]} for a in case["expect_added"]]
    assert [{"text": i["text"], "pitch": i.get("pitch")} for i in existing] == [{"text": a["text"], "pitch": a["pitch"]} for a in case["expect_existing"]]
    assert dup == case["expect_dup"] and filled == case["expect_filled"]


@pytest.mark.parametrize("case", CASES["sort"], ids=[c["title"] for c in CASES["sort"]])
def test_sorted_items_modes(case):
    items = [dict(i, kind="item") for i in case["items"]]
    for mode in T.SORT_MODES:
        assert [e["id"] for e in T.sorted_items(items, mode)] == case[mode], mode
    assert [e["id"] for e in dict(T.grouped(items, "len"))[""]] == case["len"]
