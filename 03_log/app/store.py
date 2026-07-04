"""SQLite永続化ストア。devices / command_sets / runs / run_items を管理する。"""
from __future__ import annotations

import json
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

SEED_COMMAND_SETS = [
    (
        "標準・作業前",
        [
            "show version",
            "show running-config",
            "show ip interface brief",
            "show ip route",
            "show cdp neighbors",
            "show logging",
        ],
    ),
    (
        "標準・作業後",
        [
            "show version",
            "show running-config",
            "show ip interface brief",
            "show ip route",
            "show cdp neighbors",
            "show logging",
        ],
    ),
]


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


def init_db() -> None:
    """テーブルを作成し、コマンドセットのシードを投入する。"""
    with _lock, _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                host TEXT NOT NULL,
                port INTEGER NOT NULL DEFAULT 22,
                device_type TEXT NOT NULL DEFAULT 'cisco_ios',
                username TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS command_sets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                commands TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_name TEXT NOT NULL,
                work_name TEXT NOT NULL,
                phase TEXT NOT NULL,
                started_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'running'
            );

            CREATE TABLE IF NOT EXISTS run_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                device_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'ok',
                error TEXT,
                log_path TEXT
            );
            """
        )
        count = conn.execute("SELECT COUNT(*) AS c FROM command_sets").fetchone()["c"]
        if count == 0:
            for name, commands in SEED_COMMAND_SETS:
                conn.execute(
                    "INSERT INTO command_sets (name, commands) VALUES (?, ?)",
                    (name, json.dumps(commands, ensure_ascii=False)),
                )


# ---- devices ----

def list_devices() -> list[sqlite3.Row]:
    with _lock, _connect() as conn:
        return conn.execute("SELECT * FROM devices ORDER BY id").fetchall()


def get_device(device_id: int) -> Optional[sqlite3.Row]:
    with _lock, _connect() as conn:
        return conn.execute(
            "SELECT * FROM devices WHERE id = ?", (device_id,)
        ).fetchone()


def create_device(name: str, host: str, port: int, device_type: str, username: str) -> int:
    with _lock, _connect() as conn:
        cur = conn.execute(
            "INSERT INTO devices (name, host, port, device_type, username) VALUES (?, ?, ?, ?, ?)",
            (name, host, port, device_type, username),
        )
        return int(cur.lastrowid)


def update_device(
    device_id: int, name: str, host: str, port: int, device_type: str, username: str
) -> None:
    with _lock, _connect() as conn:
        conn.execute(
            "UPDATE devices SET name=?, host=?, port=?, device_type=?, username=? WHERE id=?",
            (name, host, port, device_type, username, device_id),
        )


def delete_device(device_id: int) -> None:
    with _lock, _connect() as conn:
        conn.execute("DELETE FROM devices WHERE id=?", (device_id,))


# ---- command_sets ----

def list_command_sets() -> list[sqlite3.Row]:
    with _lock, _connect() as conn:
        return conn.execute("SELECT * FROM command_sets ORDER BY id").fetchall()


def get_command_set(command_set_id: int) -> Optional[sqlite3.Row]:
    with _lock, _connect() as conn:
        return conn.execute(
            "SELECT * FROM command_sets WHERE id = ?", (command_set_id,)
        ).fetchone()


def create_command_set(name: str, commands: list[str]) -> int:
    with _lock, _connect() as conn:
        cur = conn.execute(
            "INSERT INTO command_sets (name, commands) VALUES (?, ?)",
            (name, json.dumps(commands, ensure_ascii=False)),
        )
        return int(cur.lastrowid)


# ---- runs / run_items ----

def create_run(case_name: str, work_name: str, phase: str) -> int:
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _lock, _connect() as conn:
        cur = conn.execute(
            "INSERT INTO runs (case_name, work_name, phase, started_at, status) VALUES (?, ?, ?, ?, 'running')",
            (case_name, work_name, phase, started_at),
        )
        return int(cur.lastrowid)


def create_run_item(run_id: int, device_id: int) -> int:
    with _lock, _connect() as conn:
        cur = conn.execute(
            "INSERT INTO run_items (run_id, device_id, status) VALUES (?, ?, 'ok')",
            (run_id, device_id),
        )
        return int(cur.lastrowid)


def update_run_item(item_id: int, status: str, error: Optional[str], log_path: Optional[str]) -> None:
    with _lock, _connect() as conn:
        conn.execute(
            "UPDATE run_items SET status=?, error=?, log_path=? WHERE id=?",
            (status, error, log_path, item_id),
        )


def update_run_status(run_id: int, status: str) -> None:
    with _lock, _connect() as conn:
        conn.execute("UPDATE runs SET status=? WHERE id=?", (status, run_id))


def list_runs() -> list[sqlite3.Row]:
    with _lock, _connect() as conn:
        return conn.execute("SELECT * FROM runs ORDER BY id DESC").fetchall()


def get_run(run_id: int) -> Optional[sqlite3.Row]:
    with _lock, _connect() as conn:
        return conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()


def list_run_items(run_id: int) -> list[sqlite3.Row]:
    with _lock, _connect() as conn:
        return conn.execute(
            "SELECT * FROM run_items WHERE run_id = ? ORDER BY id", (run_id,)
        ).fetchall()
