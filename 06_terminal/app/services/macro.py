"""スニペット/マクロ送信エンジン。

delay モード: 各行送信後に固定ウェイト。
prompt モード: 送信後、出力にプロンプト正規表現が現れるまで待機（タイムアウト付き）。
TeraTerm マクロの sendln + wait に相当する。
"""
from __future__ import annotations

import asyncio
import re
from typing import Callable, Optional

DEFAULT_PROMPT = r"[\r\n][^\r\n]*[>#]\s*$"
MAX_LINES = 500
BUF_KEEP = 8192

# ANSI エスケープ除去（CSI / OSC / 2文字ESC）。
# zsh 等はプロンプト表示後に \x1b[?2004h などを出すため、除去しないと
# 末尾アンカー($)のプロンプト正規表現がマッチしない。
ANSI_RE = re.compile(
    r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])"
)


class MacroTimeout(Exception):
    pass


class MacroRunner:
    def __init__(self, send: Callable[[bytes], None]):
        self._send = send
        self._raw = ""   # 生の出力（ESCシーケンス途中割れに備えて保持）
        self._buf = ""   # ANSI 除去済みの照合用バッファ
        self._new_data = asyncio.Event()
        self._task: Optional[asyncio.Task] = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def feed(self, text: str) -> None:
        """セッション出力を監視バッファへ流し込む（WSハンドラから呼ばれる）。"""
        if not self.running:
            return
        # 生バッファに追記してから全体を ANSI 除去する（チャンク跨ぎのESC対応）
        self._raw = (self._raw + text)[-BUF_KEEP:]
        self._buf = ANSI_RE.sub("", self._raw).replace("\x07", "")
        self._new_data.set()

    def start(self, spec: dict, notify: Callable[[dict], None]) -> bool:
        if self.running:
            return False
        self._task = asyncio.create_task(self._run(spec, notify))
        return True

    def cancel(self) -> None:
        if self.running:
            self._task.cancel()

    async def _run(self, spec: dict, notify: Callable[[dict], None]) -> None:
        lines = [str(x) for x in spec.get("lines", [])][:MAX_LINES]
        mode = spec.get("mode", "delay")
        try:
            delay_s = min(max(int(spec.get("delay_ms", 500)), 0), 60000) / 1000
            timeout_s = min(max(int(spec.get("timeout_s", 15)), 1), 120)
        except (TypeError, ValueError):
            notify({"t": "macro_error", "msg": "マクロのパラメータが不正です"})
            return
        try:
            pattern = re.compile(spec.get("prompt_regex") or DEFAULT_PROMPT)
        except re.error as e:
            notify({"t": "macro_error", "msg": f"プロンプト正規表現が不正です: {e}"})
            return
        try:
            for i, line in enumerate(lines):
                self._raw = ""
                self._buf = ""
                self._new_data.clear()
                self._send((line + "\r").encode())
                notify({"t": "macro_progress", "index": i + 1, "total": len(lines)})
                if mode == "delay":
                    await asyncio.sleep(delay_s)
                else:
                    await self._wait_prompt(pattern, timeout_s, line)
            notify({"t": "macro_done", "total": len(lines)})
        except asyncio.CancelledError:
            notify({"t": "macro_error", "msg": "マクロを中断しました"})
            raise
        except MacroTimeout as e:
            notify({"t": "macro_error", "msg": str(e)})

    async def _wait_prompt(self, pattern: re.Pattern, timeout_s: float, line: str) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        while True:
            if pattern.search(self._buf[-2000:]):
                return
            remain = deadline - loop.time()
            if remain <= 0:
                raise MacroTimeout(
                    f"プロンプト待ちがタイムアウトしました（{int(timeout_s)}秒 / 行: {line[:40]}）"
                )
            self._new_data.clear()
            try:
                await asyncio.wait_for(self._new_data.wait(), timeout=min(remain, 1.0))
            except asyncio.TimeoutError:
                pass
