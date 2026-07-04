"""セッションのJSON永続化ストア。

- 保存先は data/sessions/ 以下（0700）。
- ファイル名はサーバ生成の16桁hex id のみ。取得/削除時は許可リストで再検証し、
  パストラバーサルを不可能にする。
- 読み書きはアトミック（tmpファイル→os.replace）。
"""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import threading
from pathlib import Path

from app.models import HistoryMessage, SessionDetail, SessionMeta

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SESSIONS_DIR = DATA_DIR / "sessions"

# 許可するファイル名: 16桁の小文字hex + .json のみ。
_NAME_RE = re.compile(r"^[0-9a-f]{16}\.json$")

_lock = threading.Lock()


def ensure_data_dir() -> None:
    """data/ と data/sessions/ を mode 0700 で確保する。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(DATA_DIR, 0o700)
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(SESSIONS_DIR, 0o700)


def _safe_path(session_id: str) -> Path | None:
    """session_id から安全なファイルパスを得る。不正なら None。"""
    name = f"{session_id}.json"
    if not _NAME_RE.match(name):
        return None
    # 念のため basename 化してからディレクトリ結合（多重防御）。
    resolved = (SESSIONS_DIR / os.path.basename(name)).resolve()
    if resolved.parent != SESSIONS_DIR.resolve():
        return None
    return resolved


def list_sessions() -> list[SessionMeta]:
    """保存済みセッションの一覧（本文なし）を mtime 降順で返す。"""
    with _lock:
        ensure_data_dir()
        metas: list[SessionMeta] = []
        for entry in SESSIONS_DIR.iterdir():
            if not _NAME_RE.match(entry.name):
                continue
            try:
                raw = json.loads(entry.read_text(encoding="utf-8"))
                mtime = entry.stat().st_mtime
            except (OSError, json.JSONDecodeError):
                continue
            metas.append(
                SessionMeta(
                    id=entry.stem,
                    title=str(raw.get("title", ""))[:200],
                    mtime=mtime,
                )
            )
        metas.sort(key=lambda m: m.mtime, reverse=True)
        return metas


def save_session(title: str, messages: list[HistoryMessage]) -> str:
    """セッションを新規保存し、サーバ生成の id を返す。"""
    with _lock:
        ensure_data_dir()
        session_id = secrets.token_hex(8)  # 16桁hex
        path = _safe_path(session_id)
        if path is None:  # 生成値が万一不正な場合の保険（実際には起こらない）
            raise ValueError("セッションIDの生成に失敗しました")
        payload = json.dumps(
            {
                "title": title,
                "messages": [m.model_dump() for m in messages],
            },
            ensure_ascii=False,
            indent=2,
        )
        fd, tmp_path = tempfile.mkstemp(dir=str(SESSIONS_DIR), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)
            os.chmod(path, 0o600)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        return session_id


def load_session(session_id: str) -> SessionDetail | None:
    """id からセッション本体を読み込む。無ければ / 不正なら None。"""
    with _lock:
        path = _safe_path(session_id)
        if path is None or not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            mtime = path.stat().st_mtime
        except (OSError, json.JSONDecodeError):
            return None
        messages: list[HistoryMessage] = []
        for item in raw.get("messages", []):
            try:
                messages.append(HistoryMessage(**item))
            except (TypeError, ValueError):
                continue
        return SessionDetail(
            id=session_id,
            title=str(raw.get("title", ""))[:200],
            mtime=mtime,
            messages=messages,
        )


def delete_session(session_id: str) -> bool:
    """id のセッションを削除する。削除できたら True。"""
    with _lock:
        path = _safe_path(session_id)
        if path is None or not path.exists():
            return False
        try:
            path.unlink()
        except OSError:
            return False
        return True
