"""認証情報の永続化。data/credentials.json に 0600 で保存する。

APIレスポンスには絶対にパスワードを含めない。呼び出し側は has_password フラグのみ返すこと。
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Optional, TypedDict

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CREDS_FILE = DATA_DIR / "credentials.json"

_lock = threading.Lock()


class Credential(TypedDict, total=False):
    password: str
    secret: str


def ensure_data_dir() -> None:
    """data/ ディレクトリを mode 0700 で確保する。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(DATA_DIR, 0o700)


def _load_all() -> dict[str, Credential]:
    if not CREDS_FILE.exists():
        return {}
    try:
        raw = json.loads(CREDS_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return raw


def _write_all(data: dict[str, Credential]) -> None:
    ensure_data_dir()
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    # O_WRONLY|O_CREAT|O_TRUNC, 0600 で新規作成。既存ファイルの権限もこの呼び出しで補正されない点に注意し、
    # 生成時点から一貫して 0600 を強制する。
    fd = os.open(str(CREDS_FILE), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
    finally:
        os.chmod(CREDS_FILE, 0o600)


def has_password(device_id: int) -> bool:
    """指定デバイスにパスワードが保存されているか。"""
    with _lock:
        entry = _load_all().get(str(device_id))
        return bool(entry and entry.get("password"))


def get_credential(device_id: int) -> Credential:
    """指定デバイスの認証情報を取得する（内部利用限定。API応答に混ぜない）。"""
    with _lock:
        return dict(_load_all().get(str(device_id), {}))


def set_credential(
    device_id: int, password: Optional[str], secret: Optional[str]
) -> None:
    """入力があった項目だけ上書きする。空/Noneなら既存値を維持。"""
    with _lock:
        data = _load_all()
        entry: Credential = dict(data.get(str(device_id), {}))
        if password:
            entry["password"] = password
        if secret:
            entry["secret"] = secret
        data[str(device_id)] = entry
        _write_all(data)


def delete_credential(device_id: int) -> None:
    """デバイス削除時に認証情報も削除する。"""
    with _lock:
        data = _load_all()
        data.pop(str(device_id), None)
        _write_all(data)
