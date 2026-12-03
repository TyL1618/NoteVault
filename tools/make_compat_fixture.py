"""產生「桌面版 Python ↔ PWA JavaScript 加密互通」的測試資料（tests/fixtures/compat/）。

用 vault.py 建立一個**測試用**密碼庫（密碼 / 救援碼 / 內容都是假的），並輸出：
  vault.json、nb_<id>.dat   ← 桌面版真實格式的檔案
  expect.json               ← 密碼、救援碼、明文內容（給 Node 測試比對）
  scrypt_vectors.json       ← hashlib.scrypt 的標準答案（含小 N，測 JS 的 scrypt 實作）
重跑會產生新的隨機 salt / nonce，所以只在格式變動時才重跑並提交。
"""
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from notevault.vault import Vault  # noqa: E402

OUT = ROOT / "tests" / "fixtures" / "compat"


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    v = Vault(OUT)
    password = "test-password-123"
    recovery = v.create(password)
    nb = v.add_notebook("測試筆記本")
    content = {
        "version": 1,
        "entries": [
            {"id": "e1", "url": "https://mail.google.com.tw/inbox", "memo": "信箱", "user": "me@example.com", "pw": "p@ss/中文", "added": 1700000000},
            {"id": "e2", "url": "example.org", "memo": "", "user": "", "pw": "", "added": 1700000001},
        ],
        "notes": "第一行\n第二行 emoji 😀",
        "sort": "asc",
    }
    v.save_notebook(nb["id"], content)
    (OUT / "expect.json").write_text(json.dumps({
        "password": password, "recovery": recovery, "notebook": nb, "content": v.load_notebook(nb["id"]),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    for f in OUT.glob("*.bak"):
        f.unlink()

    vectors = []
    for pw, salt, n, r, p in [(b"", b"", 16, 1, 1), (b"password", b"NaCl", 1024, 8, 16),
                              ("密碼🔑".encode(), b"\x01\x02\x03", 256, 4, 2), (b"abc", b"0123456789abcdef", 32768, 8, 1)]:
        dk = hashlib.scrypt(pw, salt=salt, n=n, r=r, p=p, maxmem=256 * 1024 * 1024, dklen=32)
        vectors.append({"pw": pw.hex(), "salt": salt.hex(), "n": n, "r": r, "p": p, "dk": dk.hex()})
    (OUT / "scrypt_vectors.json").write_text(json.dumps(vectors, indent=2), encoding="utf-8")
    print("fixture written to", OUT)


if __name__ == "__main__":
    main()
