"""加密儲存層：建立、解鎖、改密碼、救援碼、毀損復原、清空。"""
import json

import pytest

from notevault.vault import (BadRecoveryKey, Vault, VaultError, VaultLocked, WrongPassword, generate_recovery_key,
                   normalize_recovery_key)


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path)
    v.create("correct horse")
    v.lock()
    return v


def test_first_run_state(tmp_path):
    v = Vault(tmp_path)
    assert not v.is_setup and not v.unlocked and v.notebooks() == []


def test_password_too_short(tmp_path):
    with pytest.raises(VaultError):
        Vault(tmp_path).create("123")


def test_unlock_and_wrong_password(vault):
    with pytest.raises(WrongPassword):
        vault.unlock("nope nope")
    assert not vault.unlocked
    vault.unlock("correct horse")
    assert vault.unlocked
    assert vault.verify_password("correct horse") and not vault.verify_password("x" * 8)


def test_content_roundtrip_and_is_encrypted(vault, tmp_path):
    vault.unlock("correct horse")
    nb = vault.add_notebook("旅遊")
    data = vault.empty_content()
    data["entries"].append({"id": "a1", "url": "https://secret-site.example", "memo": "超機密備註",
                            "user": "bob", "pw": "hunter2-密碼"})
    data["notes"] = "筆記內容 ABC"
    vault.save_notebook(nb["id"], data)
    raw = (tmp_path / f"nb_{nb['id']}.dat").read_bytes()
    for needle in (b"secret-site", "超機密備註".encode(), b"hunter2", "筆記內容".encode()):
        assert needle not in raw, "密文裡不該出現明文"
    assert needle not in (tmp_path / "vault.json").read_bytes()
    # 名稱是明文（左側清單不用密碼就能看）
    assert "旅遊" in (tmp_path / "vault.json").read_text(encoding="utf-8")

    reopened = Vault(tmp_path)          # 重新開程式
    reopened.unlock("correct horse")
    assert reopened.load_notebook(nb["id"]) == {**vault.empty_content(), **data}


def test_locked_cannot_read_or_write(vault):
    nb = vault.add_notebook("x")
    with pytest.raises(VaultLocked):
        vault.load_notebook(nb["id"])
    with pytest.raises(VaultLocked):
        vault.save_notebook(nb["id"], vault.empty_content())


def test_empty_notebook_needs_no_file(vault, tmp_path):
    nb = vault.add_notebook("空的")
    assert not vault.has_content(nb["id"])
    vault.unlock("correct horse")
    assert vault.load_notebook(nb["id"])["entries"] == []


def test_change_password(vault):
    vault.unlock("correct horse")
    nb = vault.add_notebook("a")
    vault.save_notebook(nb["id"], {**vault.empty_content(), "notes": "hi"})
    vault.lock()
    with pytest.raises(WrongPassword):
        vault.change_password("wrong one", "brand new pw")
    vault.change_password("correct horse", "brand new pw")
    vault.lock()
    with pytest.raises(WrongPassword):
        vault.unlock("correct horse")
    vault.unlock("brand new pw")
    assert vault.load_notebook(nb["id"])["notes"] == "hi"


def test_recovery_flow(tmp_path):
    v = Vault(tmp_path)
    rec = v.create("old password")
    nb = v.add_notebook("a")
    v.save_notebook(nb["id"], {**v.empty_content(), "notes": "別弄丟"})
    v.lock()

    v2 = Vault(tmp_path)
    with pytest.raises(BadRecoveryKey):
        v2.reset_password_with_recovery("AAAA-BBBB-CCCC", "whatever pw")
    # 大小寫、橫線、空白都不影響
    sloppy = rec.lower().replace("-", " ")
    v2.reset_password_with_recovery(sloppy, "new password")
    v2.lock()
    with pytest.raises(WrongPassword):
        v2.unlock("old password")
    v2.unlock("new password")
    assert v2.load_notebook(nb["id"])["notes"] == "別弄丟"


def test_regenerate_recovery_invalidates_old(vault):
    old = vault.new_recovery_key("correct horse")
    new = vault.new_recovery_key("correct horse")
    assert old != new
    with pytest.raises(BadRecoveryKey):
        vault.reset_password_with_recovery(old, "another pw")
    vault.reset_password_with_recovery(new, "another pw")


def test_recovery_key_format():
    k = generate_recovery_key()
    groups = k.split("-")
    assert len(groups) == 8 and all(len(g) == 4 for g in groups)
    assert normalize_recovery_key(k.lower()) == k.replace("-", "")


def test_rename_reorder_delete(vault, tmp_path):
    a, b, c = (vault.add_notebook(n) for n in "ABC")
    vault.rename_notebook(b["id"], "  Bee  ")
    vault.rename_notebook(a["id"], "   ")            # 空名稱忽略
    vault.reorder_notebooks([c["id"], a["id"], b["id"]])
    assert [n["name"] for n in vault.notebooks()] == ["C", "A", "Bee"]
    vault.unlock("correct horse")
    vault.save_notebook(b["id"], {**vault.empty_content(), "notes": "x"})
    assert (tmp_path / f"nb_{b['id']}.dat").exists()
    vault.delete_notebook(b["id"])
    assert not list(tmp_path.glob(f"nb_{b['id']}.dat*"))
    assert [n["name"] for n in Vault(tmp_path).notebooks()] == ["C", "A"]


def test_corrupt_content_falls_back_to_backup(vault, tmp_path):
    vault.unlock("correct horse")
    nb = vault.add_notebook("a")
    vault.save_notebook(nb["id"], {**vault.empty_content(), "notes": "第一版"})
    vault.save_notebook(nb["id"], {**vault.empty_content(), "notes": "第二版"})   # 第一版變成 .bak
    p = tmp_path / f"nb_{nb['id']}.dat"
    p.write_bytes(b"garbage" * 10)
    assert vault.load_notebook(nb["id"])["notes"] == "第一版"
    p.with_name(p.name + ".bak").write_bytes(b"also garbage")
    with pytest.raises(VaultError):
        vault.load_notebook(nb["id"])


def test_notebook_file_cannot_be_swapped(vault, tmp_path):
    """把 A 的密文複製成 B 的檔案要解不開（AAD 綁定筆記本 id）。"""
    vault.unlock("correct horse")
    a, b = vault.add_notebook("A"), vault.add_notebook("B")
    vault.save_notebook(a["id"], {**vault.empty_content(), "notes": "A 的祕密"})
    (tmp_path / f"nb_{b['id']}.dat").write_bytes((tmp_path / f"nb_{a['id']}.dat").read_bytes())
    with pytest.raises(VaultError):
        vault.load_notebook(b["id"])


def test_corrupt_index_recovers_from_bak(vault, tmp_path):
    vault.add_notebook("留下來")
    vault.add_notebook("再一本")              # 第二次寫入時，第一次的內容變成 vault.json.bak
    (tmp_path / "vault.json").write_text("{壞掉", encoding="utf-8")
    assert Vault(tmp_path).is_setup


def test_wipe_everything(vault, tmp_path):
    vault.unlock("correct horse")
    nb = vault.add_notebook("a")
    vault.save_notebook(nb["id"], vault.empty_content())
    vault.wipe_everything()
    assert not vault.is_setup and not vault.unlocked
    assert not list(tmp_path.glob("nb_*")) and not (tmp_path / "vault.json").exists()
    vault.create("fresh start")                # 可以重新開始
    assert vault.notebooks() == []


def test_vault_json_has_no_secrets(vault, tmp_path):
    idx = json.loads((tmp_path / "vault.json").read_text(encoding="utf-8"))
    assert "correct horse" not in json.dumps(idx)
    assert idx["pw_kdf"]["name"] == "scrypt"


def test_notebook_colors_spread_and_persist(vault, tmp_path):
    from notevault.vault import NOTEBOOK_COLORS, notebook_color
    nbs = [vault.add_notebook(f"n{i}") for i in range(len(NOTEBOOK_COLORS) + 2)]
    first_round = [n["color"] for n in nbs[:len(NOTEBOOK_COLORS)]]
    assert sorted(first_round) == sorted(NOTEBOOK_COLORS)           # 前 8 本顏色都不重複
    assert "#ff2d78" not in NOTEBOOK_COLORS                         # 不用「開啟中」的粉紅
    assert Vault(tmp_path).notebooks()[0]["color"] == nbs[0]["color"]   # 重開後不變
    vault.set_notebook_color(nbs[0]["id"], "#ABCDEF")
    assert vault.notebooks()[0]["color"] == "#abcdef"
    for bad in ("red", "#12345", "#gggggg", "ff0000"):
        with pytest.raises(VaultError):
            vault.set_notebook_color(nbs[0]["id"], bad)
    # 舊資料（沒有 color 欄位）：依 id 算出固定顏色，不會每次不一樣
    legacy = {"id": "0123456789ab", "name": "舊的"}
    assert notebook_color(legacy) == notebook_color(legacy) in NOTEBOOK_COLORS


# ───────── v0.4.1：隱藏筆記本 + 行程表系統筆記本 ─────────
def test_hide_notebooks_multi_and_unhide(vault, tmp_path):
    a, b, c = (vault.add_notebook(n) for n in "ABC")
    vault.set_notebooks_hidden([a["id"], c["id"]], True)
    assert [n["name"] for n in vault.notebooks()] == ["B"]                      # 預設連名稱都不回傳
    assert [n["name"] for n in vault.notebooks(include_hidden=True)] == ["A", "B", "C"]
    assert [n["name"] for n in Vault(tmp_path).notebooks()] == ["B"]            # 重開仍然隱藏（旗標有存檔）
    vault.set_notebooks_hidden([a["id"]], False)
    assert [n["name"] for n in vault.notebooks()] == ["A", "B"]
    assert "hidden" not in vault.notebooks(include_hidden=True)[0]


def test_hide_bumps_nu_so_it_syncs_like_rename(vault):
    a = vault.add_notebook("A")
    before = vault.notebooks()[0]["nu"]
    vault.set_notebooks_hidden([a["id"]], True)
    assert vault.notebooks(include_hidden=True)[0]["nu"] > before
    nu = vault.notebooks(include_hidden=True)[0]["nu"]
    vault.set_notebooks_hidden([a["id"]], True)                                 # 沒變就不動
    assert vault.notebooks(include_hidden=True)[0]["nu"] == nu


def test_show_hidden_is_memory_only_and_lock_resets_it(vault, tmp_path):
    a = vault.add_notebook("A")
    vault.set_notebooks_hidden([a["id"]], True)
    vault.show_hidden = True
    assert [n["name"] for n in vault.notebooks()] == ["A"]
    assert not Vault(tmp_path).show_hidden                                      # 不寫進檔案
    vault.unlock("correct horse")
    vault.lock()
    assert vault.show_hidden is False and vault.notebooks() == []


def test_reorder_keeps_hidden_notebooks_in_place(vault):
    a, b, c, d = (vault.add_notebook(n) for n in "ABCD")
    vault.set_notebooks_hidden([b["id"]], True)
    vault.reorder_notebooks([d["id"], c["id"], a["id"]])                        # 清單上看到的只有 A C D
    assert [n["name"] for n in vault.notebooks(include_hidden=True)] == ["D", "B", "C", "A"]
    vault.set_notebooks_hidden([b["id"]], False)
    assert [n["name"] for n in vault.notebooks()] == ["D", "B", "C", "A"]


def test_schedule_notebook_is_system_hidden_from_list_and_created_lazily(vault, tmp_path):
    from notevault.vault import SCHEDULE_ID
    vault.add_notebook("A")
    assert vault.schedule_notebook() is None and not (tmp_path / "vault.json").read_text("utf-8").count(SCHEDULE_ID)
    nb = vault.schedule_notebook(create=True)
    assert nb["id"] == SCHEDULE_ID and vault.schedule_notebook(create=True)["id"] == SCHEDULE_ID
    assert [n["name"] for n in vault.notebooks()] == ["A"]                      # 不出現在筆記本清單
    assert [n["id"] for n in vault.notebooks(include_hidden=True)].count(SCHEDULE_ID) == 0
    vault.set_notebooks_hidden([SCHEDULE_ID], True)                             # 不能被「隱藏」亂動
    assert "hidden" not in vault.schedule_notebook()
    vault.unlock("correct horse")
    d = vault.load_notebook(SCHEDULE_ID)
    d["entries"].append({"id": "e1", "kind": "event", "text": "x", "date": "2026-12-10", "url": ""})
    vault.save_notebook(SCHEDULE_ID, d)
    assert vault.load_notebook(SCHEDULE_ID)["entries"][0]["id"] == "e1"
    assert SCHEDULE_ID in vault.sync_blob_ids()                                 # 會跟著雲端同步
