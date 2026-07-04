"""ログ収集の実行ロジック。デバイスごとに try/except し、失敗しても他デバイスの収集を継続する。"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from app import creds, store
from app.services.transport import TransportError, build_session

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
LOGS_DIR = DATA_DIR / "logs"

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._\-ぁ-んァ-ヶ一-龠ー]")


def sanitize_name(name: str) -> str:
    """案件名/作業名/デバイス名のサニタイズ。許可文字以外は _ に置換し、.. は拒否する。"""
    if ".." in name:
        raise ValueError("不正な名前です（.. は使用できません）")
    cleaned = _SAFE_NAME_RE.sub("_", name).strip()
    if not cleaned:
        raise ValueError("名前が空です")
    return cleaned


def _log_header(device_name: str, host: str, commands: list[str]) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        f"# デバイス名: {device_name}",
        f"# host: {host}",
        f"# 取得日時: {now}",
        f"# コマンド一覧: {', '.join(commands)}",
        "",
    ]
    return "\n".join(lines)


def run_collection(run_id: int, device_ids: list[int], command_set_id: int, case_name: str, work_name: str, phase: str) -> None:
    """BackgroundTasks から呼ばれる収集本体。デバイスを逐次処理する。"""
    cmd_set = store.get_command_set(command_set_id)
    if cmd_set is None:
        store.update_run_status(run_id, "failed")
        return

    import json

    commands: list[str] = json.loads(cmd_set["commands"])

    safe_case = sanitize_name(case_name)
    safe_work = sanitize_name(work_name)
    out_dir = LOGS_DIR / safe_case / safe_work
    out_dir.mkdir(parents=True, exist_ok=True)

    any_ok = False
    any_fail = False

    for device_id in device_ids:
        item_id = store.create_run_item(run_id, device_id)
        device = store.get_device(device_id)
        if device is None:
            store.update_run_item(item_id, "fail", "デバイスが見つかりません", None)
            any_fail = True
            continue

        try:
            log_path = _collect_one(device, commands, out_dir, phase)
            store.update_run_item(item_id, "ok", None, str(log_path.relative_to(LOGS_DIR)))
            any_ok = True
        except TransportError as exc:
            store.update_run_item(item_id, "fail", str(exc), None)
            any_fail = True
        except Exception as exc:  # 予期しない失敗も継続のため捕捉する
            store.update_run_item(item_id, "fail", f"予期しないエラー: {exc}", None)
            any_fail = True

    if any_ok and any_fail:
        store.update_run_status(run_id, "partial")
    elif any_fail:
        store.update_run_status(run_id, "failed")
    else:
        store.update_run_status(run_id, "done")


def _collect_one(device, commands: list[str], out_dir: Path, phase: str) -> Path:
    device_name = sanitize_name(device["name"])
    cred = creds.get_credential(device["id"])
    password = cred.get("password", "")
    secret = cred.get("secret", "")

    session = build_session(
        host=device["host"],
        port=device["port"],
        device_type=device["device_type"],
        username=device["username"],
        password=password,
        secret=secret,
    )

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = out_dir / f"{device_name}_{phase}_{timestamp}.log"

    body_parts = [_log_header(device["name"], device["host"], commands)]
    session.connect()
    try:
        for cmd in commands:
            output = session.run(cmd)
            body_parts.append(f"===== {cmd} =====\n{output}\n")
    finally:
        session.close()

    log_path.write_text("\n".join(body_parts), encoding="utf-8")
    return log_path
