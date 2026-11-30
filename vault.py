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
import hashlib
import json
import os
import re
import secrets
import shutil
import time
import uuid
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

INDEX_NAME = "vault.json"
FORMAT_VERSION = 1
BLOB_MAGIC = b"NV1"
KDF_N = 2 ** 15          # scrypt 記憶體約 32 MiB、單次約 0.1~0.3 秒
KDF_R = 8
KDF_P = 1
KDF_MAXMEM = 128 * 1024 * 1024
MIN_PASSWORD_LEN = 6
DEFAULT_SETTINGS = {"grace_minutes": 0}   # 解鎖後幾分鐘內免再輸入密碼；0 = 每次雙擊都要輸入


# 筆記本顏色標記色盤（名稱, 色碼）。刻意避開 #ff2d78 粉紅：那是「開啟中」框的顏色，不要混淆。
NOTEBOOK_PALETTE = [("青", "#00e5ff"), ("紫", "#b57bff"), ("綠", "#00ff99"), ("琥珀", "#ffbb00"),
                    ("藍", "#4d9fff"), ("橘", "#ff8a3d"), ("萊姆", "#c6ff3d"), ("紫紅", "#e879f9")]
NOTEBOOK_COLORS = [c for _, c in NOTEBOOK_PALETTE]
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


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
                return

    def _save_index(self) -> None:
        _atomic_write(self.index_path, json.dumps(self._index, ensure_ascii=False, indent=2).encode("utf-8"))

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
            "created": time.time(),
            "settings": dict(DEFAULT_SETTINGS),
            "notebooks": [],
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

    def _set_recovery_wrap(self, dek: bytes, recovery: str) -> None:
        salt = secrets.token_bytes(16)
        key = _derive(normalize_recovery_key(recovery).encode("ascii"), salt)
        self._index["rec_kdf"] = {"name": "scrypt", "n": KDF_N, "r": KDF_R, "p": KDF_P, "salt": _b64e(salt)}
        self._index["rec_wrap"] = _wrap(key, dek, b"nv-dek-rec")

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
    def notebooks(self) -> list[dict]:
        return [dict(nb) for nb in (self._index or {}).get("notebooks", [])]

    def _find(self, nb_id: str) -> dict:
        for nb in self._index["notebooks"]:
            if nb["id"] == nb_id:
                return nb
        raise VaultError("找不到這本筆記本")

    def add_notebook(self, name: str) -> dict:
        # 顏色：挑目前用得最少的（平均分散，同樣少就依色盤順序）；之後固定不變
        used = [nb.get("color") or notebook_color(nb) for nb in self._index["notebooks"]]
        color = min(NOTEBOOK_COLORS, key=lambda c: (used.count(c), NOTEBOOK_COLORS.index(c)))
        nb = {"id": uuid.uuid4().hex[:12], "name": name.strip() or "新筆記本", "color": color,
              "created": time.time(), "updated": time.time()}
        self._index["notebooks"].append(nb)
        self._save_index()
        return dict(nb)

    def set_notebook_color(self, nb_id: str, color: str) -> None:
        if not _COLOR_RE.match(color):
            raise VaultError("顏色格式不正確")
        self._find(nb_id)["color"] = color.lower()
        self._save_index()

    def rename_notebook(self, nb_id: str, name: str) -> None:
        name = name.strip()
        if not name:
            return
        self._find(nb_id)["name"] = name
        self._save_index()

    def reorder_notebooks(self, ids: list[str]) -> None:
        by_id = {nb["id"]: nb for nb in self._index["notebooks"]}
        new = [by_id[i] for i in ids if i in by_id]
        new += [nb for nb in self._index["notebooks"] if nb["id"] not in ids]
        self._index["notebooks"] = new
        self._save_index()

    def delete_notebook(self, nb_id: str) -> None:
        self._find(nb_id)
        self._index["notebooks"] = [nb for nb in self._index["notebooks"] if nb["id"] != nb_id]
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
            return base
        raise VaultError("筆記本檔案毀損，且備份也讀不出來")

    def save_notebook(self, nb_id: str, data: dict) -> None:
        dek = self._need_dek()
        nb = self._find(nb_id)
        plain = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        nonce = secrets.token_bytes(12)
        ct = AESGCM(dek).encrypt(nonce, plain, nb_id.encode("ascii"))
        _atomic_write(self._content_path(nb_id), BLOB_MAGIC + nonce + ct)
        nb["updated"] = time.time()
        self._save_index()
