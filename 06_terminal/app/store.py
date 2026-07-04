"""JSON 永続化（プロファイル / スニペット）。アトミック書き込み・0600。"""
from __future__ import annotations

import json
import os
import secrets
import threading
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = APP_ROOT / "data"
LOG_DIR = DATA_DIR / "logs"


def ensure_dirs() -> None:
    DATA_DIR.mkdir(mode=0o700, exist_ok=True)
    LOG_DIR.mkdir(mode=0o700, exist_ok=True)


class JsonStore:
    """1ファイル=1リストの小さな永続化。プロセス内はロックで直列化する。"""

    def __init__(self, filename: str):
        self.path = DATA_DIR / filename
        self._lock = threading.Lock()

    def load(self) -> list[dict]:
        with self._lock:
            if not self.path.exists():
                return []
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                return []

    def save(self, items: list[dict]) -> None:
        with self._lock:
            ensure_dirs()
            tmp = self.path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(items, f, ensure_ascii=False, indent=2)
            except Exception:
                tmp.unlink(missing_ok=True)
                raise
            os.replace(tmp, self.path)

    def new_id(self) -> str:
        return secrets.token_hex(8)


profiles_store = JsonStore("profiles.json")
snippets_store = JsonStore("snippets.json")
