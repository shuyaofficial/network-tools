"""ターゲット定義のJSON永続化ストア。読み書きはアトミック（tmp→rename）。"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from app.models import Target

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
TARGETS_FILE = DATA_DIR / "targets.json"
REPORTS_DIR = DATA_DIR / "reports"

_lock = threading.Lock()


def ensure_data_dir() -> None:
    """data/ ディレクトリを mode 0700 で確保する。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(DATA_DIR, 0o700)


def ensure_reports_dir() -> None:
    """data/reports/ ディレクトリを mode 0700 で確保する。"""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(REPORTS_DIR, 0o700)


def load_targets() -> list[Target]:
    """targets.json からターゲット一覧を読み込む。無ければ空リスト。"""
    with _lock:
        if not TARGETS_FILE.exists():
            return []
        try:
            raw = json.loads(TARGETS_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
        targets: list[Target] = []
        for item in raw:
            try:
                targets.append(Target(**item))
            except (TypeError, ValueError):
                continue
        return targets


def save_targets(targets: list[Target]) -> None:
    """ターゲット一覧をアトミックに保存する（tmpファイル→rename）。"""
    with _lock:
        ensure_data_dir()
        payload = json.dumps(
            [t.model_dump() for t in targets], ensure_ascii=False, indent=2
        )
        fd, tmp_path = tempfile.mkstemp(dir=str(DATA_DIR), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, TARGETS_FILE)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
