"""SQLite永続化ストア（devices / snapshots / FTS5全文検索）。

FTS5 が使えない環境では起動時に判定し、検索は LIKE 検索へ自動フォールバックする。
"""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_FILE = DATA_DIR / "app.db"

_lock = threading.Lock()
_fts5_available: Optional[bool] = None


def ensure_data_dir() -> None:
    """data/ ディレクトリを mode 0700 で確保する。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(DATA_DIR, 0o700)


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    ensure_data_dir()
    conn = sqlite3.connect(str(DB_FILE))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _detect_fts5(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS _fts5_probe USING fts5(x)")
        conn.execute("DROP TABLE IF EXISTS _fts5_probe")
        return True
    except sqlite3.OperationalError:
        return False


def init_db() -> None:
    """テーブルとFTS5（利用可能なら）を初期化する。冪等。"""
    global _fts5_available
    with _lock:
        with _connect() as conn:
            _fts5_available = _detect_fts5(conn)

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS devices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    host TEXT NOT NULL,
                    port INTEGER NOT NULL DEFAULT 22,
                    device_type TEXT NOT NULL DEFAULT 'cisco_ios',
                    username TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
                    ts TEXT NOT NULL,
                    content TEXT NOT NULL,
                    line_count INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_snapshots_device_id ON snapshots(device_id)"
            )

            if _fts5_available:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS snapshots_fts
                    USING fts5(content, content='snapshots', content_rowid='id')
                    """
                )
                conn.execute(
                    """
                    CREATE TRIGGER IF NOT EXISTS snapshots_ai AFTER INSERT ON snapshots BEGIN
                        INSERT INTO snapshots_fts(rowid, content) VALUES (new.id, new.content);
                    END
                    """
                )
                conn.execute(
                    """
                    CREATE TRIGGER IF NOT EXISTS snapshots_ad AFTER DELETE ON snapshots BEGIN
                        INSERT INTO snapshots_fts(snapshots_fts, rowid, content) VALUES('delete', old.id, old.content);
                    END
                    """
                )


def fts5_available() -> bool:
    if _fts5_available is None:
        init_db()
    return bool(_fts5_available)


def _row_to_device(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "host": row["host"],
        "port": row["port"],
        "device_type": row["device_type"],
        "username": row["username"],
    }


# ---------- devices ----------


def list_devices() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute("SELECT * FROM devices ORDER BY name COLLATE NOCASE").fetchall()
        result = []
        for row in rows:
            device = _row_to_device(row)
            count_row = conn.execute(
                "SELECT COUNT(*) AS c FROM snapshots WHERE device_id = ?", (device["id"],)
            ).fetchone()
            device["snapshot_count"] = count_row["c"] if count_row else 0
            result.append(device)
        return result


def get_device(device_id: int) -> Optional[dict]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        return _row_to_device(row) if row else None


def create_device(name: str, host: str, port: int, device_type: str, username: str) -> dict:
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO devices (name, host, port, device_type, username) VALUES (?, ?, ?, ?, ?)",
            (name, host, port, device_type, username),
        )
        device_id = cur.lastrowid
        row = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        return _row_to_device(row)


def update_device(
    device_id: int, name: str, host: str, port: int, device_type: str, username: str
) -> Optional[dict]:
    with _connect() as conn:
        cur = conn.execute(
            """
            UPDATE devices SET name = ?, host = ?, port = ?, device_type = ?, username = ?
            WHERE id = ?
            """,
            (name, host, port, device_type, username, device_id),
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        return _row_to_device(row)


def delete_device(device_id: int) -> bool:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))
        return cur.rowcount > 0


# ---------- snapshots ----------


def insert_snapshot(device_id: int, content: str) -> dict:
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    line_count = len(content.splitlines())
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO snapshots (device_id, ts, content, line_count) VALUES (?, ?, ?, ?)",
            (device_id, ts, content, line_count),
        )
        return {"snapshot_id": cur.lastrowid, "line_count": line_count}


def list_snapshots(device_id: int) -> list[dict]:
    """新しい順。直前版（1つ古い版）との差分行数を付与する。"""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, ts, content, line_count FROM snapshots WHERE device_id = ? ORDER BY id DESC",
            (device_id,),
        ).fetchall()

    import difflib

    result = []
    for i, row in enumerate(rows):
        diff_lines = None
        if i + 1 < len(rows):
            prev = rows[i + 1]
            sm = difflib.SequenceMatcher(
                None, prev["content"].splitlines(), row["content"].splitlines(), autojunk=False
            )
            changed = 0
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag == "equal":
                    continue
                changed += max(i2 - i1, j2 - j1)
            diff_lines = changed
        result.append(
            {
                "id": row["id"],
                "ts": row["ts"],
                "line_count": row["line_count"],
                "diff_lines": diff_lines,
            }
        )
    return result


def get_snapshot(snapshot_id: int) -> Optional[dict]:
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, device_id, ts, content, line_count FROM snapshots WHERE id = ?",
            (snapshot_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "device_id": row["device_id"],
            "ts": row["ts"],
            "content": row["content"],
            "line_count": row["line_count"],
        }


def delete_snapshot(snapshot_id: int) -> bool:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM snapshots WHERE id = ?", (snapshot_id,))
        return cur.rowcount > 0


# ---------- 検索 ----------

SEARCH_LIMIT = 100
SNIPPET_CONTEXT_CHARS = 40


def search(query: str) -> list[dict]:
    """全スナップショット横断検索。FTS5があればsnippet()、無ければLIKEフォールバック。"""
    query = query.strip()
    if not query:
        return []

    with _connect() as conn:
        if fts5_available():
            rows = conn.execute(
                """
                SELECT s.id AS snapshot_id, s.device_id, s.ts, d.name AS device_name,
                       snippet(snapshots_fts, 0, '[', ']', '...', 12) AS snippet
                FROM snapshots_fts
                JOIN snapshots s ON s.id = snapshots_fts.rowid
                JOIN devices d ON d.id = s.device_id
                WHERE snapshots_fts MATCH ?
                ORDER BY s.id DESC
                LIMIT ?
                """,
                (_escape_fts_query(query), SEARCH_LIMIT),
            ).fetchall()
            return [
                {
                    "snapshot_id": r["snapshot_id"],
                    "device_id": r["device_id"],
                    "device_name": r["device_name"],
                    "ts": r["ts"],
                    "snippet": r["snippet"],
                }
                for r in rows
            ]

        # LIKE フォールバック
        rows = conn.execute(
            """
            SELECT s.id AS snapshot_id, s.device_id, s.ts, s.content, d.name AS device_name
            FROM snapshots s
            JOIN devices d ON d.id = s.device_id
            WHERE s.content LIKE ? ESCAPE '\\'
            ORDER BY s.id DESC
            LIMIT ?
            """,
            (f"%{_escape_like(query)}%", SEARCH_LIMIT),
        ).fetchall()
        results = []
        for r in rows:
            content = r["content"]
            idx = content.lower().find(query.lower())
            if idx == -1:
                snippet = content[:80]
            else:
                start = max(0, idx - SNIPPET_CONTEXT_CHARS)
                end = min(len(content), idx + len(query) + SNIPPET_CONTEXT_CHARS)
                snippet = ("..." if start > 0 else "") + content[start:end] + ("..." if end < len(content) else "")
            results.append(
                {
                    "snapshot_id": r["snapshot_id"],
                    "device_id": r["device_id"],
                    "device_name": r["device_name"],
                    "ts": r["ts"],
                    "snippet": snippet,
                }
            )
        return results


def _escape_fts_query(query: str) -> str:
    # FTS5クエリはパラメータバインドするが、演算子として解釈される記号を無害化するため
    # ダブルクオートで囲んでフレーズ検索として扱う（列指定/演算子注入を防ぐ）。
    escaped = query.replace('"', '""')
    return f'"{escaped}"'


def _escape_like(query: str) -> str:
    return query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
