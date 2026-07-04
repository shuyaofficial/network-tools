"""running-config 取得サービス。"""

from __future__ import annotations

from app import store
from app.services.transport import ConnectParams, TransportError, run_command

SHOW_RUNNING_CONFIG = "show running-config"


def fetch(device_row: dict, credential: dict) -> dict:
    """デバイスに接続して running-config を取得し、スナップショットとして保存する。

    device_row: store.get_device() が返す辞書（id, host, port, device_type, username 等）。
    credential: creds.get_credential() が返す辞書（password, secret）。
    戻り値: {"snapshot_id": int, "line_count": int}
    例外: TransportError（呼び出し元でHTTPエラーへ変換）
    """
    password = credential.get("password", "")
    if not password:
        raise TransportError("パスワードが未設定です。デバイス編集から設定してください")

    params = ConnectParams(
        host=device_row["host"],
        port=device_row["port"],
        device_type=device_row["device_type"],
        username=device_row["username"],
        password=password,
        secret=credential.get("secret", ""),
    )
    content = run_command(params, SHOW_RUNNING_CONFIG)
    # 先頭の "Building configuration..." 等のノイズ行はそのまま保存する（仕様どおり）。
    return store.insert_snapshot(device_row["id"], content)
