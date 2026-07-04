"""最小限の telnet クライアントブリッジ（RFC 854 の必要最小限）。

macOS に /usr/bin/telnet が存在せず、telnetlib も Python 3.13 で標準削除されたため
自前実装する。方針は「サーバ主導のオプション交渉に受け身で応答する薄い層」:

- WILL ECHO / WILL SGA には DO で応じる（NW機器はサーバエコーが標準）
- それ以外の WILL には DONT、DO には SGA のみ WILL・他は WONT
- サブネゴシエーション (IAC SB ... IAC SE) は読み捨てる
- 送信時は 0xFF をエスケープし、改行は NVT 規約どおり CR NUL に変換
"""
from __future__ import annotations

import asyncio
from typing import Callable, Optional

from .session import SessionError

IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240
OPT_ECHO, OPT_SGA = 1, 3

CONNECT_TIMEOUT_S = 10


class TelnetSession:
    kind = "telnet"

    def __init__(self, host: str, port: int):
        self.host = host
        self.port = port
        self.on_output: Optional[Callable[[bytes], None]] = None
        self.on_exit: Optional[Callable[[], None]] = None
        self.reader: Optional[asyncio.StreamReader] = None
        self.writer: Optional[asyncio.StreamWriter] = None
        self._task: Optional[asyncio.Task] = None
        self._state = "data"
        self._cmd = 0
        self._answered: set[tuple[int, int]] = set()
        self._closed = False

    async def start(self, cols: int, rows: int) -> None:  # cols/rows は未使用（NAWS 非対応）
        try:
            self.reader, self.writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), timeout=CONNECT_TIMEOUT_S
            )
        except (OSError, asyncio.TimeoutError) as e:
            raise SessionError(f"telnet 接続に失敗しました: {self.host}:{self.port} ({e})") from e
        self._task = asyncio.create_task(self._pump())

    async def _pump(self) -> None:
        try:
            while True:
                data = await self.reader.read(65536)
                if not data:
                    break
                out = self._filter(data)
                if out and self.on_output:
                    self.on_output(out)
        except asyncio.CancelledError:
            return
        except OSError:
            pass
        finally:
            if not self._closed:
                self._closed = True
                if self.on_exit:
                    self.on_exit()

    def _filter(self, data: bytes) -> bytes:
        """IAC シーケンスを除去し、必要な応答を書き戻す。チャンク跨ぎ対応の状態機械。"""
        out = bytearray()
        replies = bytearray()
        for b in data:
            st = self._state
            if st == "data":
                if b == IAC:
                    self._state = "iac"
                else:
                    out.append(b)
            elif st == "iac":
                if b == IAC:
                    out.append(IAC)
                    self._state = "data"
                elif b in (DO, DONT, WILL, WONT):
                    self._cmd = b
                    self._state = "opt"
                elif b == SB:
                    self._state = "sb"
                else:  # NOP / GA など
                    self._state = "data"
            elif st == "opt":
                replies += self._negotiate(self._cmd, b)
                self._state = "data"
            elif st == "sb":
                if b == IAC:
                    self._state = "sb_iac"
            elif st == "sb_iac":
                if b == SE:
                    self._state = "data"
                else:
                    self._state = "sb"
        if replies and self.writer:
            self.writer.write(bytes(replies))
        return bytes(out)

    def _negotiate(self, cmd: int, opt: int) -> bytes:
        key = (cmd, opt)
        if key in self._answered:  # 交渉ループ防止
            return b""
        self._answered.add(key)
        if cmd == WILL:
            resp = DO if opt in (OPT_ECHO, OPT_SGA) else DONT
        elif cmd == DO:
            resp = WILL if opt == OPT_SGA else WONT
        elif cmd == WONT:
            resp = DONT
        else:  # DONT
            resp = WONT
        return bytes([IAC, resp, opt])

    def write(self, data: bytes) -> None:
        if not self.writer or self._closed:
            return
        # 改行を LF に正規化 → IAC エスケープ → NVT の CR NUL へ
        norm = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        payload = norm.replace(bytes([IAC]), bytes([IAC, IAC])).replace(b"\n", b"\r\x00")
        try:
            self.writer.write(payload)
        except (OSError, RuntimeError):
            pass

    def resize(self, cols: int, rows: int) -> None:
        pass  # NAWS 非対応

    async def close(self) -> None:
        self._closed = True
        if self._task:
            self._task.cancel()
        if self.writer:
            try:
                self.writer.close()
                await self.writer.wait_closed()
            except Exception:
                pass
