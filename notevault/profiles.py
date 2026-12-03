r"""多帳號（profile）：每個雲端帳號各自有一份獨立的本機密碼庫，可以隨時切換來看不同帳號的筆記本。

資料夾配置（base = vault_dir() = %AppData%\NoteVault\）：
  base\                      ← 「預設」那份（舊版就放在這裡，所以升級後原有資料不用搬）
  base\accounts\<電子郵件>\   ← 之後新增的每個帳號各一份（vault.json、nb_*.dat、cloud.json 都在裡面）
  base\profiles.json         ← 目前用哪一份 + 有哪些帳號

不依賴 Qt。切換帳號 = 改 profiles.json 的 active，然後由 app.main() 的迴圈重建視窗。
帳號之間的資料完全分開（不同密碼庫、不同主密碼），所以不會互相覆蓋，也不會觸發「雲端是不同密碼庫」。"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

DEFAULT_ID = ""                      # 預設那份（base 本身）
ACCOUNTS_DIR = "accounts"
REGISTRY_NAME = "profiles.json"


def slugify(email: str) -> str:
    """電子郵件 → 安全的資料夾名（小寫、只留英數與 @ . _ + -，其他換成底線；不會出現路徑分隔符或 ..）。"""
    s = re.sub(r"[^a-z0-9@._+\-]", "_", (email or "").strip().lower())
    s = s.strip(". ")[:80]
    return s or "account"


class ProfileRegistry:
    def __init__(self, base: Path):
        self.base = Path(base)
        self.path = self.base / REGISTRY_NAME
        self.active = DEFAULT_ID
        self.ids: list[str] = []
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            self.ids = [i for i in d.get("ids", []) if isinstance(i, str) and i and i == slugify(i)]
            a = d.get("active", DEFAULT_ID)
            self.active = a if isinstance(a, str) and (a == DEFAULT_ID or a in self.ids) else DEFAULT_ID
        except (OSError, ValueError, AttributeError):
            pass

    # ── 路徑 ──
    def dir_of(self, pid: str) -> Path:
        return self.base if pid == DEFAULT_ID else self.base / ACCOUNTS_DIR / pid

    @property
    def active_dir(self) -> Path:
        return self.dir_of(self.active)

    # ── 讀寫 ──
    def _save(self) -> None:
        self.base.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"active": self.active, "ids": self.ids}, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def set_active(self, pid: str) -> None:
        if pid != DEFAULT_ID and pid not in self.ids:
            raise KeyError(pid)
        self.active = pid
        self._save()

    @staticmethod
    def _cfg(d: Path) -> dict:
        try:
            c = json.loads((d / "cloud.json").read_text(encoding="utf-8"))
            return c if isinstance(c, dict) else {}
        except (OSError, ValueError):
            return {}

    def email_of(self, pid: str) -> str:
        return str(self._cfg(self.dir_of(pid)).get("email", "") or "")

    def info(self, pid: str) -> dict:
        d = self.dir_of(pid)
        cfg = self._cfg(d)
        email = str(cfg.get("email", "") or "")
        return {"id": pid, "dir": d, "email": email, "signed_in": bool(cfg.get("refresh_token")),
                "has_vault": (d / "vault.json").is_file(),
                "label": email or ("本機（未登入雲端）" if pid == DEFAULT_ID else pid),
                "active": pid == self.active}

    def list(self) -> list[dict]:
        return [self.info(i) for i in [DEFAULT_ID] + self.ids]

    def find_by_email(self, email: str) -> str | None:
        e = (email or "").strip().lower()
        if not e:
            return None
        for i in [DEFAULT_ID] + self.ids:
            if self.email_of(i).strip().lower() == e:
                return i
        return None

    # ── 新增 / 移除 ──
    def adopt(self, client) -> str:
        """把剛登入成功的 SupabaseClient 的登入狀態放進對應的帳號資料夾，回傳那個帳號的 id。
        這個電子郵件已經有對應的帳號（含預設那份）→ 只更新它的登入狀態，不新建、不動它的資料。"""
        email = client.email
        pid = self.find_by_email(email)
        if pid is None:
            pid = slugify(email)
            if pid in self.ids:                               # 極少見：不同信箱消毒後撞名
                n = 2
                while f"{pid}~{n}" in self.ids:
                    n += 1
                pid = f"{pid}~{n}"
            self.dir_of(pid).mkdir(parents=True, exist_ok=True)
            self.ids.append(pid)
        d = self.dir_of(pid)
        d.mkdir(parents=True, exist_ok=True)
        client.cfg_path = d / "cloud.json"
        client._save_cfg()
        self._save()
        return pid

    def remove(self, pid: str) -> None:
        """刪掉某個帳號在這台電腦上的資料（雲端不受影響）。預設那份不能移除。"""
        if pid == DEFAULT_ID or pid not in self.ids:
            raise KeyError(pid)
        d = self.dir_of(pid).resolve()
        if d.parent != (self.base / ACCOUNTS_DIR).resolve():     # 保險：只刪 accounts\<id>
            raise ValueError("路徑不在 accounts 底下")
        shutil.rmtree(d, ignore_errors=True)
        self.ids.remove(pid)
        if self.active == pid:
            self.active = DEFAULT_ID
        self._save()
