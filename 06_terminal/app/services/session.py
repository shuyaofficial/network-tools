"""セッション実装の中核。

- PtySession: local shell / ssh を PTY 上で動かす（pty.fork + execvpe）
- SerialSession: pyserial を fd ベースでイベントループにブリッジ
- SessionLogger: TeraTerm 風の自動セッションログ（生バイトを tee）
- build_session / resolve_config: プロファイル or アドホックパラメータ → セッション生成

macOS/Python 3.14 の落とし穴対応:
- 子プロセス終了後の master read は OSError(EIO) → 正常 EOF として扱う
- os.read の戻りはそのまま decode しない（呼び出し側で IncrementalDecoder を使う）
- 子プロセスの回収は WNOHANG ポーリング → 最終手段 SIGKILL でゾンビを残さない
"""
from __future__ import annotations

import asyncio
import fcntl
import os
import pty
import re
import signal
import struct
import termios
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from pydantic import ValidationError

from ..models import Profile, ProfileIn
from ..store import LOG_DIR, ensure_dirs, profiles_store

MAX_SESSIONS = 20
READ_CHUNK = 65536


class SessionError(Exception):
    """接続失敗などユーザーに見せるエラー。"""


# ---------------------------------------------------------------- PTY

class PtySession:
    kind = "pty"

    def __init__(self, argv: list[str]):
        self.argv = argv
        self.pid: Optional[int] = None
        self.master_fd: Optional[int] = None
        self.on_output: Optional[Callable[[bytes], None]] = None
        self.on_exit: Optional[Callable[[], None]] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._wbuf = b""
        self._writer_registered = False
        self._closed = False

    async def start(self, cols: int, rows: int) -> None:
        self._loop = asyncio.get_running_loop()
        pid, master_fd = pty.fork()
        if pid == 0:
            # 子プロセス: 即 exec。ここで Python コードを増やさないこと
            try:
                env = dict(os.environ)
                env["TERM"] = "xterm-256color"
                os.execvpe(self.argv[0], self.argv, env)
            except Exception:
                os._exit(127)
        self.pid = pid
        self.master_fd = master_fd
        os.set_blocking(master_fd, False)
        self.resize(cols, rows)
        self._loop.add_reader(master_fd, self._on_readable)

    def _on_readable(self) -> None:
        if self.master_fd is None:
            return
        try:
            data = os.read(self.master_fd, READ_CHUNK)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            data = b""  # EIO = 子プロセス終了 → 正常 EOF
        if data:
            if self.on_output:
                self.on_output(data)
            return
        self._teardown_fd()
        if not self._closed:
            self._closed = True
            self._loop.create_task(self._reap())
            if self.on_exit:
                self.on_exit()

    def write(self, data: bytes) -> None:
        if self.master_fd is None:
            return
        self._wbuf += data
        self._flush()

    def _flush(self) -> None:
        if self.master_fd is None:
            return
        try:
            if self._wbuf:
                n = os.write(self.master_fd, self._wbuf)
                self._wbuf = self._wbuf[n:]
        except (BlockingIOError, InterruptedError):
            pass
        except OSError:
            self._wbuf = b""
            return
        if self._wbuf and not self._writer_registered:
            self._writer_registered = True
            self._loop.add_writer(self.master_fd, self._flush)
        elif not self._wbuf and self._writer_registered:
            self._writer_registered = False
            self._loop.remove_writer(self.master_fd)

    def resize(self, cols: int, rows: int) -> None:
        if self.master_fd is None:
            return
        try:
            winsz = struct.pack("HHHH", rows, cols, 0, 0)
            fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, winsz)
        except OSError:
            pass

    def _teardown_fd(self) -> None:
        fd = self.master_fd
        if fd is None:
            return
        self.master_fd = None
        try:
            self._loop.remove_reader(fd)
        except (ValueError, OSError):
            pass
        if self._writer_registered:
            self._writer_registered = False
            try:
                self._loop.remove_writer(fd)
            except (ValueError, OSError):
                pass
        try:
            os.close(fd)
        except OSError:
            pass

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._teardown_fd()
        if self.pid:
            try:
                os.kill(self.pid, signal.SIGHUP)
            except ProcessLookupError:
                pass
            await self._reap()

    async def _reap(self) -> None:
        """WNOHANG ポーリングで回収。2秒で諦めて SIGKILL。ゾンビを残さない。"""
        if not self.pid:
            return
        for _ in range(40):
            try:
                pid, _ = os.waitpid(self.pid, os.WNOHANG)
            except ChildProcessError:
                return
            if pid:
                return
            await asyncio.sleep(0.05)
        try:
            os.kill(self.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            os.waitpid(self.pid, 0)
        except ChildProcessError:
            pass


# ---------------------------------------------------------------- Serial

class SerialSession:
    kind = "serial"

    def __init__(self, device: str, baud: int):
        self.device = device
        self.baud = baud
        self.on_output: Optional[Callable[[bytes], None]] = None
        self.on_exit: Optional[Callable[[], None]] = None
        self.ser = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._closed = False

    async def start(self, cols: int, rows: int) -> None:
        try:
            import serial  # 遅延 import: 未インストールでもアプリ本体は起動できる
        except ImportError as e:
            raise SessionError("pyserial がインストールされていません") from e
        if not Path(self.device).exists():
            raise SessionError(f"シリアルデバイスが見つかりません: {self.device}")
        try:
            self.ser = serial.Serial(self.device, self.baud, timeout=0, write_timeout=2)
        except serial.SerialException as e:
            raise SessionError(f"シリアルポートを開けません: {e}") from e
        self._loop = asyncio.get_running_loop()
        self._loop.add_reader(self.ser.fileno(), self._on_readable)

    def _on_readable(self) -> None:
        try:
            data = self.ser.read(4096)
        except Exception:
            self._teardown()
            if not self._closed:
                self._closed = True
                if self.on_exit:
                    self.on_exit()
            return
        if data and self.on_output:
            self.on_output(data)

    def write(self, data: bytes) -> None:
        if self.ser is None or self._closed:
            return
        try:
            self.ser.write(data)
        except Exception:
            pass

    def resize(self, cols: int, rows: int) -> None:
        pass

    def _teardown(self) -> None:
        if self.ser is None:
            return
        try:
            self._loop.remove_reader(self.ser.fileno())
        except (ValueError, OSError):
            pass
        try:
            self.ser.close()
        except Exception:
            pass
        self.ser = None

    async def close(self) -> None:
        self._closed = True
        self._teardown()


# ---------------------------------------------------------------- ロガー

_NAME_SAFE = re.compile(r"[^\w.\-ぁ-んァ-ヶ一-龠ー]")


def sanitize_name(name: str) -> str:
    return _NAME_SAFE.sub("_", name).strip("._")[:40] or "session"


class SessionLogger:
    """TeraTerm 風の自動セッションログ。出力の生バイトを毎回 flush 付きで追記する。"""

    def __init__(self, name: str, log_input: bool):
        ensure_dirs()
        ts = time.strftime("%Y%m%d-%H%M%S")
        self.path = LOG_DIR / f"{sanitize_name(name)}_{ts}.log"
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        self._f = os.fdopen(fd, "wb")
        self.log_input = log_input
        self._write(f"===== {name} / 開始 {time.strftime('%Y-%m-%d %H:%M:%S')} =====\r\n".encode())

    def _write(self, data: bytes) -> None:
        try:
            self._f.write(data)
            self._f.flush()
        except (OSError, ValueError):
            pass

    def write_out(self, data: bytes) -> None:
        self._write(data)

    def write_in(self, data: bytes) -> None:
        if self.log_input:
            self._write(data)

    def close(self) -> None:
        self._write(f"\r\n===== 終了 {time.strftime('%Y-%m-%d %H:%M:%S')} =====\r\n".encode())
        try:
            self._f.close()
        except (OSError, ValueError):
            pass


# ---------------------------------------------------------------- 設定解決・生成

@dataclass
class SessionConfig:
    type: str
    name: str
    host: Optional[str] = None
    port: Optional[int] = None
    username: Optional[str] = None
    serial_device: Optional[str] = None
    baud: int = 9600
    log_enabled: bool = True
    log_input: bool = False


def resolve_config(params: dict) -> SessionConfig:
    """WS の query string からセッション設定を解決する。全入力を models で検証する。"""
    profile_id = params.get("profile_id")
    if profile_id:
        for p in profiles_store.load():
            if p.get("id") == profile_id:
                prof = Profile(**p)
                break
        else:
            raise SessionError("プロファイルが見つかりません")
    else:
        try:
            prof = ProfileIn(
                name=params.get("name") or params.get("type", "local"),
                type=params.get("type", "local"),
                host=params.get("host") or None,
                port=int(params["port"]) if params.get("port") else None,
                username=params.get("username") or None,
                serial_device=params.get("serial_device") or None,
                baud=int(params.get("baud", 9600)),
                log_enabled=params.get("log", "1") != "0",
                log_input=params.get("log_input", "0") == "1",
            )
        except (ValidationError, ValueError) as e:
            if isinstance(e, ValidationError):
                msg = e.errors()[0].get("msg", "入力が不正です")
            else:
                msg = "入力が不正です"
            raise SessionError(msg) from e
    return SessionConfig(
        type=prof.type,
        name=prof.name,
        host=prof.host,
        port=prof.port,
        username=prof.username,
        serial_device=prof.serial_device,
        baud=prof.baud,
        log_enabled=prof.log_enabled,
        log_input=prof.log_input,
    )


def build_session(cfg: SessionConfig):
    if cfg.type == "local":
        shell = os.environ.get("SHELL") or "/bin/zsh"
        return PtySession([shell, "-l"])
    if cfg.type == "ssh":
        argv = ["/usr/bin/ssh"]
        if cfg.port and cfg.port != 22:
            argv += ["-p", str(cfg.port)]
        target = f"{cfg.username}@{cfg.host}" if cfg.username else cfg.host
        argv += ["--", target]  # "--" で以降をオプション解釈させない
        return PtySession(argv)
    if cfg.type == "telnet":
        from .telnet import TelnetSession
        return TelnetSession(cfg.host, cfg.port or 23)
    if cfg.type == "serial":
        return SerialSession(cfg.serial_device, cfg.baud)
    raise SessionError("不明なセッション種別です")


# ---------------------------------------------------------------- レジストリ

_ACTIVE: set = set()


def register(session) -> None:
    _ACTIVE.add(session)


def unregister(session) -> None:
    _ACTIVE.discard(session)


def active_count() -> int:
    return len(_ACTIVE)


async def close_all() -> None:
    for s in list(_ACTIVE):
        try:
            await s.close()
        except Exception:
            pass
    _ACTIVE.clear()
