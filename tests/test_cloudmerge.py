"""cloudmerge：合併的語意、可交換、可重複套用，以及和 JS 版共用的測試資料沒有被改動。"""
import copy
import json
from pathlib import Path

import pytest

from notevault import cloudmerge as cm

CASES = json.loads((Path(__file__).parent / "fixtures" / "merge_cases.json").read_text(encoding="utf-8"))
NOW = 1_800_000_000_000
T0 = NOW - 10_000_000


def nb(entries=None, notes="", **kw):
    d = {"version": 1, "entries": entries or [], "notes": notes, "sort": "asc"}
    d.update(kw)
    return d


def e(i, memo="m", **kw):
    d = {"id": f"e{i}", "url": f"s{i}.com", "memo": memo, "user": "", "pw": "", "added": T0 + i}
    d.update(kw)
    return d


def memos(data):
    return {x["id"]: x["memo"] for x in data["entries"]}


def synced_pair():
    base = cm.stamp_notebook(None, nb([e(1), e(2), e(3)], "hello"), T0)
    return base, copy.deepcopy(base), copy.deepcopy(base)


def edit(prev, cur, t):
    return cm.stamp_notebook(prev, cur, t)


# ───────── 語意 ─────────
def test_one_side_edit_wins_without_conflict():
    base, a, b = synced_pair()
    a["entries"][0]["memo"] = "A"
    edit(base, a, T0 + 10)
    m = cm.merge_notebook(a, b, NOW)
    assert memos(m) == {"e1": "A", "e2": "m", "e3": "m"}


def test_concurrent_edit_keeps_both_never_loses_text():
    base, a, b = synced_pair()
    a["entries"][0]["memo"] = "A"; edit(base, a, T0 + 10)
    b["entries"][0]["memo"] = "B"; edit(base, b, T0 + 20)
    m = cm.merge_notebook(a, b, NOW)
    got = memos(m)
    assert got["e1"] == "B"                                  # 較新的留下
    assert got[f"e1~c{a['entries'][0]['u']}"] == cm.CONFLICT_TAG + "A"   # 另一份變成備份
    assert len(m["entries"]) == 4


def test_sequential_edit_is_not_a_conflict():
    base, a, b = synced_pair()
    a["entries"][0]["memo"] = "A"; edit(base, a, T0 + 10)
    b = copy.deepcopy(a)                                     # B 先拉到 A 的版本
    b["entries"][0]["memo"] = "B"; edit(a, b, T0 + 20)
    m = cm.merge_notebook(a, b, NOW)
    assert memos(m) == {"e1": "B", "e2": "m", "e3": "m"}


def test_delete_beats_untouched_but_edit_beats_delete():
    base, a, b = synced_pair()
    a["entries"] = [x for x in a["entries"] if x["id"] != "e1"]; edit(base, a, T0 + 10)
    assert "e1" not in memos(cm.merge_notebook(a, b, NOW))   # B 沒動 → 刪除生效
    b["entries"][0]["memo"] = "B救回"; edit(base, b, T0 + 5)      # B 在看過舊版後改了（時間比刪除早）
    assert memos(cm.merge_notebook(a, b, NOW))["e1"] == "B救回"


def test_empty_new_device_never_wipes_data():
    base, a, _ = synced_pair()
    empty = cm.stamp_notebook(None, nb(), T0 + 99)
    assert len(cm.merge_notebook(a, empty, NOW)["entries"]) == 3


def test_notes_conflict_appends_other_version():
    base, a, b = synced_pair()
    a["notes"] = "A的"; edit(base, a, T0 + 10)
    b["notes"] = "B的"; edit(base, b, T0 + 20)
    m = cm.merge_notebook(a, b, NOW)
    assert m["notes"] == "B的" + cm.NOTES_MARK + "A的"
    again = cm.merge_notebook(m, a, NOW)                     # 再跟舊的 A 合併不會重複附加
    assert again["notes"] == m["notes"]


def test_meta_only_change_is_not_an_edit():
    base = cm.stamp_notebook(None, nb([e(1)]), T0)
    cur = copy.deepcopy(base)
    cur["entries"][0]["meta"] = {"title": "x"}
    cm.stamp_notebook(base, cur, T0 + 5)
    assert cur["entries"][0]["u"] == base["entries"][0]["u"]


def test_old_tombstones_are_purged():
    t = {"id": "gone", "u": NOW - cm.TOMB_KEEP_MS - 1, "p": 1}
    m = cm.merge_notebook(nb(tomb=[t]), nb(), NOW)
    assert m["tomb"] == []


def test_index_vault_mismatch():
    with pytest.raises(cm.VaultMismatch):
        cm.merge_index({"vault_id": "A", "notebooks": []}, {"vault_id": "B", "notebooks": []})


def test_index_deleted_notebook_does_not_come_back():
    a = {"vault_id": "V", "notebooks": [], "deleted_nbs": {"x": 5}}
    b = {"vault_id": "V", "notebooks": [{"id": "x", "name": "n", "created": 1, "nu": 1}]}
    assert cm.merge_index(a, b)["notebooks"] == []
    assert cm.merge_index(b, a)["notebooks"] == []


# ───────── 和 JS 共用的測試資料 ─────────
def _strip(idx):
    return {k: v for k, v in idx.items() if k != "settings"}


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c['kind']}:{c['name']}")
def test_fixture_expectations_and_properties(case):
    k = case["kind"]
    if k == "notebook":
        got = cm.merge_notebook(case["a"], case["b"], case["now"])
        assert got == case["expect"]
        assert cm.merge_notebook(case["b"], case["a"], case["now"]) == got            # 可交換
        assert cm.merge_notebook(got, case["a"], case["now"]) == got                  # 重複套用不變
        assert cm.merge_notebook(got, case["b"], case["now"]) == got
    elif k == "stamp":
        cur = copy.deepcopy(case["cur"])
        assert cm.stamp_notebook(case["prev"], cur, case["now"]) == case["expect"]
    elif k == "index":
        got = cm.merge_index(case["a"], case["b"])
        assert got == case["expect"]
        assert _strip(cm.merge_index(case["b"], case["a"])) == _strip(got)
    elif k == "index-mismatch":
        with pytest.raises(cm.VaultMismatch):
            cm.merge_index(case["a"], case["b"])
