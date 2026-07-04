"""SSH接続の抽象化。netmiko を優先し、import できない環境では paramiko の
生シェル操作にフォールバックする。App3（事後ログ）と同じ発想の自己完結コピー。
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import socket
import time

# プロンプトのみに厳密マッチ（ホスト名 + 任意の (config...) + > / #）。
# 以前の `[^\r\n]*[>#]$` は running-config 内のバナー `#` や `description ### ...` に
# 誤マッチして取得を途中で打ち切っていた。ホスト名文字＋末尾記号に限定して防ぐ。
PROMPT_PATTERN = re.compile(r"[\r\n]([\w.\-]+(?:\([\w\-]+\))?)([>#])\s*$")
PASSWORD_PROMPT = re.compile(r"[Pp]assword:\s*$")
PARAMIKO_TIMEOUT_SEC = 30
PARAMIKO_READ_CHUNK = 4096
PARAMIKO_POLL_INTERVAL_SEC = 0.2


def _safe_message(exc: Exception) -> str:
    """例外文字列を切り詰める（config 断片などの情報開示を抑える）。"""
    return str(exc)[:200]


@dataclass
class ConnectParams:
    host: str
    port: int
    device_type: str
    username: str
    password: str
    secret: str = ""


class TransportError(Exception):
    """接続・実行時のエラー。呼び出し元で日本語メッセージに変換する。"""


def _run_via_netmiko(params: ConnectParams, command: str) -> str:
    from netmiko import ConnectHandler  # type: ignore
    from netmiko.exceptions import NetmikoAuthenticationException, NetmikoTimeoutException  # type: ignore

    device = {
        "device_type": params.device_type,
        "host": params.host,
        "port": params.port,
        "username": params.username,
        "password": params.password,
        "secret": params.secret or params.password,
        "fast_cli": False,
        "session_log": None,  # session_log は使用しない（規約）
    }
    try:
        with ConnectHandler(**device) as conn:
            if params.secret:
                try:
                    conn.enable()
                except Exception:
                    pass
            return conn.send_command(command, read_timeout=PARAMIKO_TIMEOUT_SEC)
    except NetmikoAuthenticationException as e:
        raise TransportError("認証に失敗しました。ユーザー名/パスワードを確認してください") from e
    except NetmikoTimeoutException as e:
        raise TransportError("接続がタイムアウトしました。ホスト/ポートを確認してください") from e
    except Exception as e:  # noqa: BLE001 - 外部ライブラリの多様な例外を一括変換
        raise TransportError(f"接続に失敗しました: {_safe_message(e)}") from e


def _run_via_paramiko(params: ConnectParams, command: str) -> str:
    import paramiko  # type: ignore

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())  # ローカルラボ前提
    try:
        client.connect(
            hostname=params.host,
            port=params.port,
            username=params.username,
            password=params.password,
            timeout=PARAMIKO_TIMEOUT_SEC,
            look_for_keys=False,
            allow_agent=False,
        )
        shell = client.invoke_shell()
        shell.settimeout(PARAMIKO_TIMEOUT_SEC)

        # 初期プロンプトを取得し、ホスト名と特権レベル（> or #）を確定する
        banner = _drain_until_prompt(shell)
        m = PROMPT_PATTERN.search(banner)
        privileged = bool(m and m.group(2) == "#")

        # 非特権(>)着地かつ secret があれば enable 昇格する
        if not privileged and params.secret:
            shell.send("enable\n")
            resp = _drain_until(shell, lambda b: bool(PASSWORD_PROMPT.search(b) or PROMPT_PATTERN.search(b)))
            if PASSWORD_PROMPT.search(resp):
                shell.send(f"{params.secret}\n")
                _drain_until_prompt(shell)

        # ページャ無効化 + 折返し無効化（show run が途中で切れる/折り返すのを防ぐ）
        shell.send("terminal length 0\n")
        _drain_until_prompt(shell)
        shell.send("terminal width 0\n")
        _drain_until_prompt(shell)

        shell.send(f"{command}\n")
        output = _drain_until_prompt(shell)
        return output
    except paramiko.AuthenticationException as e:
        raise TransportError("認証に失敗しました。ユーザー名/パスワードを確認してください") from e
    except (socket.timeout, socket.error, paramiko.SSHException) as e:
        raise TransportError(f"接続に失敗しました: {_safe_message(e)}") from e
    finally:
        client.close()


def _drain_until(shell, done) -> str:
    """done(buf) が True になるまで読み続ける。汎用ドレイン。"""
    buf = ""
    deadline = time.monotonic() + PARAMIKO_TIMEOUT_SEC
    while time.monotonic() < deadline:
        if shell.recv_ready():
            buf += shell.recv(PARAMIKO_READ_CHUNK).decode("utf-8", errors="replace")
            if done(buf):
                return buf
        else:
            time.sleep(PARAMIKO_POLL_INTERVAL_SEC)
    raise TransportError("プロンプト待機がタイムアウトしました")


def _drain_until_prompt(shell) -> str:
    return _drain_until(shell, lambda b: bool(PROMPT_PATTERN.search(b)))


def run_command(params: ConnectParams, command: str) -> str:
    """コマンドを実行し出力を返す。netmiko優先、無ければparamikoフォールバック。"""
    try:
        import netmiko  # noqa: F401
    except ImportError:
        return _run_via_paramiko(params, command)
    return _run_via_netmiko(params, command)
