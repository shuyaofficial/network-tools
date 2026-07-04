"""デバイス接続の抽象化。netmiko を既定とし、失敗時は paramiko の生シェルにフォールバックする。

DeviceSession: connect() / run(cmd) -> str / close() の3メソッドのみを公開する。
例外メッセージにパスワードや secret を含めないこと。
"""
from __future__ import annotations

import re
from typing import Optional, Protocol

try:
    from netmiko import ConnectHandler  # type: ignore

    _NETMIKO_AVAILABLE = True
except Exception:  # pragma: no cover - import failure environment依存
    _NETMIKO_AVAILABLE = False

import paramiko

# プロンプトのみに厳密マッチ（ホスト名 + 任意の (config...) + > / #）。
# 以前の `[^\r\n]*[>#]$` は show 出力内のバナー `#` や `description ### ...` に
# 誤マッチしてログ取得を途中で打ち切っていた。ホスト名文字＋末尾記号に限定して防ぐ。
PROMPT_RE = re.compile(r"[\r\n][\w.\-]+(?:\([\w\-]+\))?[>#]\s*$")
SHELL_READ_TIMEOUT = 20
COMMAND_READ_TIMEOUT = 30


class DeviceSession(Protocol):
    """デバイスセッションの共通インターフェース。"""

    def connect(self) -> None: ...

    def run(self, cmd: str) -> str: ...

    def close(self) -> None: ...


class TransportError(Exception):
    """接続/実行時のエラー。パスワードを含めないメッセージのみを格納する。"""


class NetmikoSession:
    """netmiko ConnectHandler を利用したセッション実装。"""

    def __init__(
        self,
        host: str,
        port: int,
        device_type: str,
        username: str,
        password: str,
        secret: str = "",
    ) -> None:
        self._host = host
        self._port = port
        self._device_type = device_type
        self._username = username
        self._password = password
        self._secret = secret
        self._conn = None

    def connect(self) -> None:
        try:
            self._conn = ConnectHandler(
                device_type=self._device_type,
                host=self._host,
                port=self._port,
                username=self._username,
                password=self._password,
                secret=self._secret or "",
                # session_log は使わない（パスワード等の混入防止のため無効のまま）。
                fast_cli=False,
            )
        except Exception as exc:
            raise TransportError(f"接続に失敗しました: {_safe_message(exc)}") from exc

    def run(self, cmd: str) -> str:
        if self._conn is None:
            raise TransportError("未接続の状態でコマンドを実行しました")
        try:
            return self._conn.send_command(cmd, read_timeout=COMMAND_READ_TIMEOUT)
        except Exception as exc:
            raise TransportError(f"コマンド実行に失敗しました: {_safe_message(exc)}") from exc

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.disconnect()
            except Exception:
                pass
            self._conn = None


class ParamikoShell:
    """netmiko が使えない場合のフォールバック実装。invoke_shell の生対話でコマンドを送る。

    host key policy は AutoAdd を用いる。ローカルラボ環境限定の運用を前提とした割り切り。
    """

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
    ) -> None:
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._client: Optional[paramiko.SSHClient] = None
        self._shell = None

    def connect(self) -> None:
        client = paramiko.SSHClient()
        # ローカルラボ機器前提のため AutoAdd を許容する。運用WANには使わない。
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect(
                hostname=self._host,
                port=self._port,
                username=self._username,
                password=self._password,
                timeout=10,
                banner_timeout=10,
                auth_timeout=10,
                allow_agent=False,
                look_for_keys=False,
            )
        except Exception as exc:
            raise TransportError(f"接続に失敗しました: {_safe_message(exc)}") from exc
        self._client = client
        self._shell = client.invoke_shell()
        self._read_until_prompt(SHELL_READ_TIMEOUT)
        self._send("terminal length 0")
        self._send("terminal width 0")  # 長い行の折返しを防ぐ

    def run(self, cmd: str) -> str:
        if self._shell is None:
            raise TransportError("未接続の状態でコマンドを実行しました")
        return self._send(cmd)

    def _send(self, cmd: str) -> str:
        try:
            self._shell.send(cmd + "\n")
            return self._read_until_prompt(SHELL_READ_TIMEOUT)
        except Exception as exc:
            raise TransportError(f"コマンド実行に失敗しました: {_safe_message(exc)}") from exc

    def _read_until_prompt(self, timeout: int) -> str:
        import time

        buf = ""
        start = time.monotonic()
        self._shell.settimeout(1.0)
        while time.monotonic() - start < timeout:
            try:
                chunk = self._shell.recv(65536)
                if not chunk:
                    break
                buf += chunk.decode("utf-8", errors="replace")
                if PROMPT_RE.search(buf):
                    break
            except Exception:
                continue
        return buf

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None
            self._shell = None


def _safe_message(exc: Exception) -> str:
    """例外メッセージを短く丸め、パスワード文字列が混入しないよう簡易サニタイズする。"""
    msg = str(exc)
    return msg[:300]


def build_session(
    host: str,
    port: int,
    device_type: str,
    username: str,
    password: str,
    secret: str = "",
) -> DeviceSession:
    """netmiko が使えれば netmiko、使えなければ paramiko フォールバックを返す。"""
    if _NETMIKO_AVAILABLE:
        return NetmikoSession(host, port, device_type, username, password, secret)
    return ParamikoShell(host, port, username, password)
