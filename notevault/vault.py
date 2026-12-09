"""加密儲存層（不依賴 Qt，可單獨測試）。

設計（詳見 DEVDOC.md）：
- 隨機產生一把 256-bit 資料金鑰 DEK，所有筆記本內容都用 AES-256-GCM + DEK 加密。
- DEK 不直接存：用「主密碼」經 scrypt 導出的金鑰包起來（pw_wrap），
  同時用「救援碼」經 scrypt 導出的金鑰再包一份（rec_wrap）。兩把鑰匙都能開同一個 DEK。
- 忘記主密碼 -> 用救援碼解出 DEK，再用新密碼重新包起來；資料本身不用重新加密。
- 筆記本清單（id / 名稱 / 時間）放 vault.json 明文（左側列表不用密碼就能看到、能改名）；
  網址、備註、帳號、密碼、筆記全在 nb_<id>.dat 密文裡。
- 寫檔一律「寫暫存檔 -> 舊檔留 .bak -> os.replace」，當機不會把資料弄壞。
"""
from __future__ import annotations

import base64
import copy
import functools
import hashlib
import json
import os
import re
import secrets
import shutil
import threading
import time
import uuid
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from notevault import cloudmerge

INDEX_NAME = "vault.json"
FORMAT_VERSION = 1
BLOB_MAGIC = b"NV1"
KDF_N = 2 ** 15          # scrypt 記憶體約 32 MiB、單次約 0.1~0.3 秒
KDF_R = 8
KDF_P = 1
KDF_MAXMEM = 128 * 1024 * 1024
MIN_PASSWORD_LEN = 6
# stay_unlocked：輸入一次主密碼後，直到關閉程式或手動鎖定前都不再詢問（預設開，v0.3.0）。
# grace_minutes：stay_unlocked 關閉時才有用——解鎖後幾分鐘內免再輸入；0 = 每次雙擊都要輸入。
DEFAULT_SETTINGS = {"grace_minutes": 0, "stay_unlocked": True}


# 筆記本顏色標記色盤（名稱, 色碼）。刻意避開 #ff2d78 粉紅：那是「開啟中」框的顏色，不要混淆。
NOTEBOOK_PALETTE = [("青", "#00e5ff"), ("紫", "#b57bff"), ("綠", "#00ff99"), ("琥珀", "#ffbb00"),
                    ("藍", "#4d9fff"), ("橘", "#ff8a3d"), ("萊姆", "#c6ff3d"), ("紫紅", "#e879f9")]
NOTEBOOK_COLORS = [c for _, c in NOTEBOOK_PALETTE]
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# 行程表專用的「系統筆記本」：id 固定（兩台裝置各自建立也會合成同一本），不出現在筆記本清單，
# 讓行程可以獨立存在、不必選筆記本。內容跟一般筆記本一樣加密、同步（雲端不用特別處理）。
SCHEDULE_ID = "_schedule"
SCHEDULE_NAME = "行程表"


def notebook_color(nb: dict) -> str:
    """筆記本的顏色；舊版資料（沒有 color 欄位）依 id 算出固定顏色，不需要搬移資料。"""
    c = nb.get("color")
    if isinstance(c, str) and _COLOR_RE.match(c):
        return c.lower()
    try:
        return NOTEBOOK_COLORS[int(nb["id"], 16) % len(NOTEBOOK_COLORS)]
    except (KeyError, ValueError):
        return NOTEBOOK_COLORS[0]


class VaultError(Exception):
    pass


class WrongPassword(VaultError):
    pass


class BadRecoveryKey(VaultError):
    pass


class VaultLocked(VaultError):
    pass


def _now_ms() -> int:
    return int(time.time() * 1000)


def _b64e(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _b64d(s: str) -> bytes:
    return base64.b64decode(s.encode("ascii"))


def _derive(secret: bytes, salt: bytes, n: int = KDF_N, r: int = KDF_R, p: int = KDF_P) -> bytes:
    return hashlib.scrypt(secret, salt=salt, n=n, r=r, p=p, maxmem=KDF_MAXMEM, dklen=32)


def _wrap(key: bytes, dek: bytes, aad: bytes) -> dict:
    nonce = secrets.token_bytes(12)
    return {"nonce": _b64e(nonce), "ct": _b64e(AESGCM(key).encrypt(nonce, dek, aad))}


def _unwrap(key: bytes, blob: dict, aad: bytes) -> bytes:
    return AESGCM(key).decrypt(_b64d(blob["nonce"]), _b64d(blob["ct"]), aad)


# ───────────────────────── 救援碼 ─────────────────────────
def generate_recovery_key() -> str:
    """20 位元組（160 bit）隨機 -> base32 32 字元 -> 每 4 字一組：ABCD-EFGH-...（共 8 組）。"""
    raw = base64.b32encode(secrets.token_bytes(20)).decode("ascii")
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


def normalize_recovery_key(text: str) -> str:
    return "".join(ch for ch in text.upper() if ch.isalnum())


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if path.exists():
        try:
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        except OSError:
            pass
    os.replace(tmp, path)


class Vault:
    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._dek: bytes | None = None
        self._index: dict | None = None
        self._last: dict[str, dict] = {}      # 每本筆記本「最後存的/讀的明文」，存檔時拿來比對出哪些筆網址被改過（蓋時間戳用）
        self._mu = threading.RLock()          # 雲端同步在背景執行緒跑，會和介面同時動到索引 / 檔案 → 所有公開方法都用這把鎖
        self.on_change = None                 # 資料有寫入時呼叫（介面用它來排程雲端同步；可能在任何執行緒被呼叫）
        self.show_hidden = False              # 「暫時顯示隱藏的筆記本」：只存在記憶體，鎖定 / 關閉程式就恢復隱藏
        self._load_index()

    # ───────── 索引（vault.json）─────────
    @property
    def index_path(self) -> Path:
        return self.dir / INDEX_NAME

    def _load_index(self) -> None:
        self._index = None
        for p in (self.index_path, self.index_path.with_name(INDEX_NAME + ".bak")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and "pw_wrap" in data and "notebooks" in data:
                self._index = data
                self._ensure_sync_fields()
                return

    def _ensure_sync_fields(self) -> None:
        """舊版 vault.json 沒有雲端同步用的欄位：記憶體裡補預設值（下次存檔才會寫進檔案，不影響舊資料）。"""
        ix = self._index
        before = json.dumps(ix, sort_keys=True)
        ix.setdefault("vault_id", uuid.uuid4().hex)      # 舊密碼庫第一次補上；補完立刻存檔，之後固定不變
        ix.setdefault("deleted_nbs", {})
        for key in ("pw_u", "rec_u", "order_u"):
            ix.setdefault(key, 0)
        for nb in ix.get("notebooks", []):
            nb.setdefault("nu", 0)
        if json.dumps(ix, sort_keys=True) != before:
            try:
                self._save_index()
            except OSError:
                pass

    def _save_index(self) -> None:
        _atomic_write(self.index_path, json.dumps(self._index, ensure_ascii=False, indent=2).encode("utf-8"))
        cb = getattr(self, "on_change", None)
        if cb is not None:
            try:
                cb()
            except Exception:       # noqa: BLE001 — 通知失敗不能影響存檔
                pass

    @property
    def is_setup(self) -> bool:
        return self._index is not None

    @property
    def unlocked(self) -> bool:
        return self._dek is not None

    def _need_dek(self) -> bytes:
        if self._dek is None:
            raise VaultLocked("尚未解鎖")
        return self._dek

    # ───────── 建立 / 解鎖 / 密碼 ─────────
    def create(self, password: str) -> str:
        """第一次設定：建立 DEK，回傳「救援碼」（只會顯示這一次，呼叫端要叫使用者存起來）。已解鎖狀態。"""
        if self.is_setup:
            raise VaultError("已經設定過了")
        self._check_new_password(password)
        dek = secrets.token_bytes(32)
        recovery = generate_recovery_key()
        self._index = {
            "version": FORMAT_VERSION,
            "vault_id": uuid.uuid4().hex,
            "created": time.time(),
            "settings": dict(DEFAULT_SETTINGS),
            "notebooks": [],
            "deleted_nbs": {},
            "order_u": _now_ms(),
        }
        self._set_password_wrap(dek, password)
        self._set_recovery_wrap(dek, recovery)
        self._dek = dek
        self._save_index()
        return recovery

    @staticmethod
    def _check_new_password(password: str) -> None:
        if len(password) < MIN_PASSWORD_LEN:
            raise VaultError(f"密碼至少 {MIN_PASSWORD_LEN} 個字元")

    def _set_password_wrap(self, dek: bytes, password: str) -> None:
        salt = secrets.token_bytes(16)
        key = _derive(password.encode("utf-8"), salt)
        self._index["pw_kdf"] = {"name": "scrypt", "n": KDF_N, "r": KDF_R, "p": KDF_P, "salt": _b64e(salt)}
        self._index["pw_wrap"] = _wrap(key, dek, b"nv-dek-pw")
        self._index["pw_u"] = _now_ms()

    def _set_recovery_wrap(self, dek: bytes, recovery: str) -> None:
        salt = secrets.token_bytes(16)
        key = _derive(normalize_recovery_key(recovery).encode("ascii"), salt)
        self._index["rec_kdf"] = {"name": "scrypt", "n": KDF_N, "r": KDF_R, "p": KDF_P, "salt": _b64e(salt)}
        self._index["rec_wrap"] = _wrap(key, dek, b"nv-dek-rec")
        self._index["rec_u"] = _now_ms()

    def _dek_from_password(self, password: str) -> bytes:
        k = self._index["pw_kdf"]
        key = _derive(password.encode("utf-8"), _b64d(k["salt"]), k["n"], k["r"], k["p"])
        try:
            return _unwrap(key, self._index["pw_wrap"], b"nv-dek-pw")
        except InvalidTag:
            raise WrongPassword("密碼錯誤") from None

    def _dek_from_recovery(self, recovery: str) -> bytes:
        k = self._index["rec_kdf"]
        norm = normalize_recovery_key(recovery)
        key = _derive(norm.encode("ascii", "ignore"), _b64d(k["salt"]), k["n"], k["r"], k["p"])
        try:
            return _unwrap(key, self._index["rec_wrap"], b"nv-dek-rec")
        except InvalidTag:
            raise BadRecoveryKey("救援碼不正確") from None

    def unlock(self, password: str) -> None:
        self._dek = self._dek_from_password(password)

    def verify_password(self, password: str) -> bool:
        try:
            self._dek_from_password(password)
            return True
        except WrongPassword:
            return False

    def lock(self) -> None:
        self._dek = None
        self.show_hidden = False

    def change_password(self, old_password: str, new_password: str) -> None:
        dek = self._dek_from_password(old_password)
        self._check_new_password(new_password)
        self._set_password_wrap(dek, new_password)
        self._save_index()
        self._dek = dek

    def reset_password_with_recovery(self, recovery: str, new_password: str) -> None:
        """忘記密碼：用救援碼解出 DEK，換上新密碼。資料不用重新加密。"""
        dek = self._dek_from_recovery(recovery)
        self._check_new_password(new_password)
        self._set_password_wrap(dek, new_password)
        self._save_index()
        self._dek = dek

    def new_recovery_key(self, password: str) -> str:
        """重新產生救援碼（舊的立刻作廢）。需要主密碼。"""
        dek = self._dek_from_password(password)
        recovery = generate_recovery_key()
        self._set_recovery_wrap(dek, recovery)
        self._save_index()
        return recovery

    def wipe_everything(self) -> None:
        """連密碼和救援碼都沒了的最後手段：刪光所有密文與索引，回到「第一次使用」狀態。"""
        self._dek = None
        self._last.clear()
        for p in self.dir.glob("nb_*.dat*"):
            try:
                p.unlink()
            except OSError:
                pass
        for name in (INDEX_NAME, INDEX_NAME + ".bak", INDEX_NAME + ".tmp"):
            try:
                (self.dir / name).unlink()
            except OSError:
                pass
        self._index = None

    # ───────── 設定 ─────────
    def get_setting(self, key: str):
        return (self._index or {}).get("settings", {}).get(key, DEFAULT_SETTINGS.get(key))

    def set_setting(self, key: str, value) -> None:
        self._index.setdefault("settings", {})[key] = value
        self._save_index()

    # ───────── 筆記本清單（明文）─────────
    def notebooks(self, include_hidden: bool | None = None) -> list[dict]:
        """使用者看得到的筆記本。不含行程表的系統筆記本；被隱藏的（hidden）預設也不含，除非正在「暫時顯示」
        （self.show_hidden）或明確傳 include_hidden=True（管理隱藏用）。所有介面都該走這裡，才不會漏出被隱藏的名稱。"""
        show = self.show_hidden if include_hidden is None else include_hidden
        return [dict(nb) for nb in (self._index or {}).get("notebooks", [])
                if nb["id"] != SCHEDULE_ID and (show or not nb.get("hidden"))]

    def schedule_notebook(self, create: bool = False) -> dict | None:
        """行程表的系統筆記本。create=False 時還不存在就回 None（只是顯示行程表不該寫檔）；create=True 才建立。"""
        for nb in self._index["notebooks"]:
            if nb["id"] == SCHEDULE_ID:
                return dict(nb)
        if not create:
            return None
        nb = {"id": SCHEDULE_ID, "name": SCHEDULE_NAME, "system": "schedule", "color": NOTEBOOK_COLORS[0],
              "created": time.time(), "updated": time.time(), "nu": _now_ms()}
        self._index["notebooks"].append(nb)
        self._save_index()
        return dict(nb)

    def set_notebooks_hidden(self, ids: list[str], hidden: bool) -> None:
        """隱藏 / 取消隱藏（可多本）。旗標存在筆記本的索引資料裡，跟名稱 / 顏色一樣會同步（手機也跟著隱藏）。"""
        changed = False
        for nb_id in ids:
            if nb_id == SCHEDULE_ID:
                continue
            nb = self._find(nb_id)
            if bool(nb.get("hidden")) == bool(hidden):
                continue
            if hidden:
                nb["hidden"] = True
            else:
                nb.pop("hidden", None)
            nb["nu"] = _now_ms()
            changed = True
        if changed:
            self._save_index()

    def _find(self, nb_id: str) -> dict:
        for nb in self._index["notebooks"]:
            if nb["id"] == nb_id:
                return nb
        raise VaultError("找不到這本筆記本")

    def add_notebook(self, name: str) -> dict:
        # 顏色：挑目前用得最少的（平均分散，同樣少就依色盤順序）；之後固定不變
        used = [nb.get("color") or notebook_color(nb) for nb in self._index["notebooks"] if nb["id"] != SCHEDULE_ID]
        color = min(NOTEBOOK_COLORS, key=lambda c: (used.count(c), NOTEBOOK_COLORS.index(c)))
        nb = {"id": uuid.uuid4().hex[:12], "name": name.strip() or "新筆記本", "color": color,
              "created": time.time(), "updated": time.time(), "nu": _now_ms()}
        self._index["notebooks"].append(nb)
        self._index["order_u"] = _now_ms()
        self._save_index()
        return dict(nb)

    def set_notebook_color(self, nb_id: str, color: str) -> None:
        if not _COLOR_RE.match(color):
            raise VaultError("顏色格式不正確")
        nb = self._find(nb_id)
        nb["color"] = color.lower()
        nb["nu"] = _now_ms()
        self._save_index()

    def rename_notebook(self, nb_id: str, name: str) -> None:
        name = name.strip()
        if not name:
            return
        nb = self._find(nb_id)
        nb["name"] = name
        nb["nu"] = _now_ms()
        self._save_index()

    def reorder_notebooks(self, ids: list[str]) -> None:
        """依 ids 重新排列。沒列在 ids 裡的（被隱藏的、行程表系統筆記本）留在原本的位置，取消隱藏後不會亂掉。"""
        by_id = {nb["id"]: nb for nb in self._index["notebooks"]}
        seq = [by_id[i] for i in dict.fromkeys(ids) if i in by_id]
        listed = {nb["id"] for nb in seq}
        it = iter(seq)
        self._index["notebooks"] = [next(it) if nb["id"] in listed else nb for nb in self._index["notebooks"]]
        self._index["order_u"] = _now_ms()
        self._save_index()

    def delete_notebook(self, nb_id: str) -> None:
        self._find(nb_id)
        self._index["notebooks"] = [nb for nb in self._index["notebooks"] if nb["id"] != nb_id]
        self._index["deleted_nbs"][nb_id] = _now_ms()      # 墓碑：其他裝置同步後也會刪掉，不會又復活
        self._last.pop(nb_id, None)
        self._save_index()
        for suffix in ("", ".bak", ".tmp"):
            try:
                self._content_path(nb_id).with_name(f"nb_{nb_id}.dat{suffix}").unlink()
            except OSError:
                pass

    def has_content(self, nb_id: str) -> bool:
        return self._content_path(nb_id).exists()

    # ───────── 筆記本內容（密文）─────────
    def _content_path(self, nb_id: str) -> Path:
        return self.dir / f"nb_{nb_id}.dat"

    @staticmethod
    def empty_content() -> dict:
        return {"version": 1, "entries": [], "notes": "", "sort": "asc"}

    def load_notebook(self, nb_id: str) -> dict:
        dek = self._need_dek()
        self._find(nb_id)
        p = self._content_path(nb_id)
        if not p.exists():
            return self.empty_content()
        for cand in (p, p.with_name(p.name + ".bak")):
            try:
                blob = cand.read_bytes()
            except OSError:
                continue
            if not blob.startswith(BLOB_MAGIC) or len(blob) < len(BLOB_MAGIC) + 12 + 16:
                continue
            nonce = blob[3:15]
            try:
                plain = AESGCM(dek).decrypt(nonce, blob[15:], nb_id.encode("ascii"))
                data = json.loads(plain.decode("utf-8"))
            except (InvalidTag, ValueError):
                continue
            base = self.empty_content()
            base.update(data)
            self._last[nb_id] = copy.deepcopy(base)
            return base
        raise VaultError("筆記本檔案毀損，且備份也讀不出來")

    def save_notebook(self, nb_id: str, data: dict, *, stamp: bool = True) -> None:
        """存檔。stamp=True（使用者自己的修改）：比對上次存的內容，替改過 / 新增 / 刪除的網址與筆記蓋上時間戳
        （同步合併要用，見 cloudmerge.py；就地寫進 data）。stamp=False 只給「雲端合併結果」用，不可再蓋章。"""
        dek = self._need_dek()
        nb = self._find(nb_id)
        if stamp:
            prev = self._last.get(nb_id)
            if prev is None and self._content_path(nb_id).exists():
                try:
                    prev = self.load_notebook(nb_id)
                except VaultError:
                    prev = None
            cloudmerge.stamp_notebook(prev, data, _now_ms())
        plain = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        nonce = secrets.token_bytes(12)
        ct = AESGCM(dek).encrypt(nonce, plain, nb_id.encode("ascii"))
        _atomic_write(self._content_path(nb_id), BLOB_MAGIC + nonce + ct)
        if stamp:        # 合併結果不更新：_last 要代表「呼叫端（介面）看到的那一版」，否則介面還沒重新載入就存檔會把雲端的修改誤判成自己改的
            self._last[nb_id] = copy.deepcopy(data)
        nb["updated"] = time.time()
        self._save_index()

    # ───────── 雲端同步用的低階介面（見 cloudsync.py；不需要金鑰的操作都在這裡）─────────
    def sync_index(self) -> dict:
        """要上傳的索引：整份 vault.json，但不含這台自己的設定（settings）。"""
        return {k: copy.deepcopy(v) for k, v in self._index.items() if k != "settings"}

    def apply_index(self, merged: dict) -> list[str]:
        """套用合併後的索引（保留本機 settings）。回傳因為墓碑而被移除的筆記本 id（檔案一併刪除）。"""
        removed = [nb["id"] for nb in self._index["notebooks"] if nb["id"] in merged.get("deleted_nbs", {})]
        settings = self._index.get("settings", dict(DEFAULT_SETTINGS))
        self._index = {**merged, "settings": settings}
        self._ensure_sync_fields()
        self._save_index()
        for nb_id in removed:
            self._last.pop(nb_id, None)
            for suffix in ("", ".bak", ".tmp"):
                try:
                    self.dir.joinpath(f"nb_{nb_id}.dat{suffix}").unlink()
                except OSError:
                    pass
        return removed

    def adopt_index(self, remote: dict) -> None:
        """這台還沒有密碼庫（新裝置）：直接採用雲端的索引（含密碼 / 救援碼包裝）。"""
        self._index = {**remote, "settings": dict(DEFAULT_SETTINGS)}
        self._ensure_sync_fields()
        self._dek = None
        self._last.clear()
        self._save_index()

    def sync_blob_ids(self) -> list[str]:
        return [nb["id"] for nb in self._index["notebooks"] if self._content_path(nb["id"]).exists()]

    def read_blob(self, nb_id: str) -> bytes | None:
        try:
            return self._content_path(nb_id).read_bytes()
        except OSError:
            return None

    def write_blob(self, nb_id: str, blob: bytes) -> None:
        """直接寫入密文（雲端較新、本機沒改過時用；不需要金鑰）。"""
        _atomic_write(self._content_path(nb_id), blob)
        self._last.pop(nb_id, None)

    def decrypt_blob(self, nb_id: str, blob: bytes) -> dict:
        dek = self._need_dek()
        if not blob.startswith(BLOB_MAGIC) or len(blob) < len(BLOB_MAGIC) + 12 + 16:
            raise VaultError("雲端筆記本資料格式不正確")
        try:
            plain = AESGCM(dek).decrypt(blob[3:15], blob[15:], nb_id.encode("ascii"))
        except InvalidTag:
            raise VaultError("雲端資料無法用目前的金鑰解開（可能是另一個密碼庫）") from None
        base = self.empty_content()
        base.update(json.loads(plain.decode("utf-8")))
        return base

    def merge_remote_blob(self, nb_id: str, remote_blob: bytes) -> bool:
        """本機和雲端都改過 → 解開兩邊、合併、存回本機。需要已解鎖。回傳「合併結果是否和雲端內容相同」。"""
        remote = self.decrypt_blob(nb_id, remote_blob)
        local = self.load_notebook(nb_id)
        merged = cloudmerge.merge_notebook(local, remote, _now_ms())
        same = cloudmerge.stable(merged) == cloudmerge.stable(cloudmerge.merge_notebook(remote, remote, _now_ms()))
        self.save_notebook(nb_id, merged, stamp=False)
        return same


def _locked(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self._mu:
            return fn(self, *args, **kwargs)
    return wrapper


for _name in ("create", "unlock", "lock", "change_password", "reset_password_with_recovery", "new_recovery_key",
              "wipe_everything", "get_setting", "set_setting", "notebooks", "schedule_notebook", "set_notebooks_hidden",
              "add_notebook", "set_notebook_color",
              "rename_notebook", "reorder_notebooks", "delete_notebook", "has_content", "load_notebook", "save_notebook",
              "sync_index", "apply_index", "adopt_index", "sync_blob_ids", "read_blob", "write_blob", "decrypt_blob",
              "merge_remote_blob"):
    setattr(Vault, _name, _locked(getattr(Vault, _name)))
