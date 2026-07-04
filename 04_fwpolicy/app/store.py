"""FWポリシーの SQLite 永続化ストア。

data/app.db に rules テーブルを保持。seq は 10,20,30... で採番し、
並び替え・全置換時に振り直す。書き込みはトランザクションで整合を保つ。
"""

from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path

from app.models import Rule, RuleIn

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_FILE = DATA_DIR / "app.db"
SEQ_STEP = 10

_lock = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS rules (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    seq     INTEGER UNIQUE NOT NULL,
    name    TEXT NOT NULL DEFAULT '',
    src     TEXT NOT NULL DEFAULT 'any',
    dst     TEXT NOT NULL DEFAULT 'any',
    proto   TEXT NOT NULL DEFAULT 'any',
    port    TEXT NOT NULL DEFAULT 'any',
    action  TEXT NOT NULL DEFAULT 'permit',
    enabled INTEGER NOT NULL DEFAULT 1,
    comment TEXT NOT NULL DEFAULT ''
);
"""


def ensure_data_dir() -> None:
    """data/ を mode 0700 で確保し、スキーマを初期化する。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(DATA_DIR, 0o700)
    with _connect() as conn:
        conn.executescript(_SCHEMA)


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_FILE))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _row_to_rule(row: sqlite3.Row) -> Rule:
    return Rule(
        id=row["id"],
        seq=row["seq"],
        name=row["name"],
        src=row["src"],
        dst=row["dst"],
        proto=row["proto"],
        port=row["port"],
        action=row["action"],
        enabled=bool(row["enabled"]),
        comment=row["comment"],
    )


def list_rules() -> list[Rule]:
    """seq 昇順で全ルールを返す。"""
    with _lock, _connect() as conn:
        rows = conn.execute("SELECT * FROM rules ORDER BY seq ASC").fetchall()
    return [_row_to_rule(r) for r in rows]


def get_rule(rule_id: int) -> Rule | None:
    with _lock, _connect() as conn:
        row = conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
    return _row_to_rule(row) if row else None


def _next_seq(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT MAX(seq) AS m FROM rules").fetchone()
    return (row["m"] or 0) + SEQ_STEP


def create_rule(data: RuleIn) -> Rule:
    """新規ルールを末尾（最大seq+10）に追加する。"""
    with _lock, _connect() as conn:
        seq = _next_seq(conn)
        cur = conn.execute(
            """INSERT INTO rules (seq, name, src, dst, proto, port, action, enabled, comment)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                seq, data.name, data.src, data.dst, data.proto,
                data.port, data.action, 1 if data.enabled else 0, data.comment,
            ),
        )
        conn.commit()
        rule_id = cur.lastrowid
        row = conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
    return _row_to_rule(row)


def update_rule(rule_id: int, data: RuleIn) -> Rule | None:
    """既存ルールを更新する。seq は変更しない。存在しなければ None。"""
    with _lock, _connect() as conn:
        exists = conn.execute("SELECT id FROM rules WHERE id = ?", (rule_id,)).fetchone()
        if not exists:
            return None
        conn.execute(
            """UPDATE rules SET name=?, src=?, dst=?, proto=?, port=?,
                   action=?, enabled=?, comment=? WHERE id=?""",
            (
                data.name, data.src, data.dst, data.proto, data.port,
                data.action, 1 if data.enabled else 0, data.comment, rule_id,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
    return _row_to_rule(row)


def delete_rule(rule_id: int) -> bool:
    """ルールを削除し、残りの seq を 10,20,... で振り直す。"""
    with _lock, _connect() as conn:
        cur = conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
        if cur.rowcount == 0:
            conn.commit()
            return False
        _renumber(conn)
        conn.commit()
    return True


def reorder_rules(ordered_ids: list[int]) -> list[Rule]:
    """ordered_ids の順に seq を 10,20,... で振り直す。

    与えられなかった既存IDは元の相対順で末尾に付ける。存在しないIDは無視。
    """
    with _lock, _connect() as conn:
        rows = conn.execute("SELECT id FROM rules ORDER BY seq ASC").fetchall()
        existing = [r["id"] for r in rows]
        existing_set = set(existing)
        ordered = [i for i in ordered_ids if i in existing_set]
        seen = set(ordered)
        tail = [i for i in existing if i not in seen]
        final_order = ordered + tail
        _apply_order(conn, final_order)
        conn.commit()
        rows = conn.execute("SELECT * FROM rules ORDER BY seq ASC").fetchall()
    return [_row_to_rule(r) for r in rows]


def _apply_order(conn: sqlite3.Connection, ids_in_order: list[int]) -> None:
    """UNIQUE(seq) 衝突を避けるため一旦負値を置いてから正値に振り直す。"""
    for offset, rid in enumerate(ids_in_order):
        conn.execute("UPDATE rules SET seq = ? WHERE id = ?", (-(offset + 1), rid))
    for offset, rid in enumerate(ids_in_order):
        conn.execute(
            "UPDATE rules SET seq = ? WHERE id = ?", ((offset + 1) * SEQ_STEP, rid)
        )


def _renumber(conn: sqlite3.Connection) -> None:
    rows = conn.execute("SELECT id FROM rules ORDER BY seq ASC").fetchall()
    _apply_order(conn, [r["id"] for r in rows])


def replace_all(items: list[RuleIn]) -> list[Rule]:
    """全ルールを与えられた並び順で置換する（CSVインポート用）。seq は 10,20,...。"""
    with _lock, _connect() as conn:
        conn.execute("DELETE FROM rules")
        for idx, data in enumerate(items):
            seq = (idx + 1) * SEQ_STEP
            conn.execute(
                """INSERT INTO rules (seq, name, src, dst, proto, port, action, enabled, comment)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    seq, data.name, data.src, data.dst, data.proto,
                    data.port, data.action, 1 if data.enabled else 0, data.comment,
                ),
            )
        conn.commit()
        rows = conn.execute("SELECT * FROM rules ORDER BY seq ASC").fetchall()
    return [_row_to_rule(r) for r in rows]
