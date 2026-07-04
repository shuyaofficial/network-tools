"""ping実行コアロジック。

- /sbin/ping を asyncio.create_subprocess_exec で実行する（shell=False, リスト渡し）。
- BSD ping (macOS) のフラグのみを使用する: -c <count> -W <timeout_ms> -t <ttl_ish_timeout_sec>
  ここでは "-t 2" は全体タイムアウト秒(BSD ping の -t は総実行時間秒)として使う。
"""

from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from dataclasses import dataclass, field

PING_BIN = "/sbin/ping"
RTT_PATTERN = re.compile(r"time=([\d.]+)\s*ms")

ONESHOT_TIMEOUT_SEC = 2
ONESHOT_WAIT_MS = 1000

MONITOR_WAIT_MS = 1000
MONITOR_TIMEOUT_SEC = 2

HISTORY_MAXLEN = 3600
KEEPALIVE_INTERVAL_SEC = 15.0

MIN_INTERVAL = 0.2
MAX_INTERVAL = 10.0


@dataclass
class PingSample:
    """1回のpingサンプル。"""

    ts: float
    rtt_ms: float | None
    ok: bool


@dataclass
class OneshotStats:
    """ワンショットping統計。"""

    sent: int
    recv: int
    loss_pct: float
    min: float | None
    avg: float | None
    max: float | None


async def _run_single_ping(host: str, timeout_ms: int, timeout_sec: int) -> tuple[float | None, bool]:
    """ping -c 1 を1回実行してRTT(ms)と成否を返す。"""
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            PING_BIN,
            "-c",
            "1",
            "-W",
            str(timeout_ms),
            "-t",
            str(timeout_sec),
            "--",  # 以降をオプションとして解釈させない（"-" 始まりホスト対策）
            host,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            stdout_bytes, _ = await asyncio.wait_for(
                proc.communicate(), timeout=timeout_sec + 2
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return None, False
        exit_code = proc.returncode
        stdout = stdout_bytes.decode("utf-8", errors="replace")
        match = RTT_PATTERN.search(stdout)
        if exit_code != 0 or match is None:
            return None, False
        return float(match.group(1)), True
    except (OSError, asyncio.CancelledError):
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
                await proc.wait()
            except ProcessLookupError:
                pass
        raise
    finally:
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
                await proc.wait()
            except ProcessLookupError:
                pass


async def run_oneshot(host: str, count: int) -> OneshotStats:
    """count回連続で単発pingを実行し統計を返す。"""
    rtts: list[float] = []
    recv = 0
    for _ in range(count):
        rtt, ok = await _run_single_ping(host, ONESHOT_WAIT_MS, ONESHOT_TIMEOUT_SEC)
        if ok and rtt is not None:
            recv += 1
            rtts.append(rtt)
    sent = count
    loss_pct = round((sent - recv) / sent * 100, 1) if sent else 0.0
    return OneshotStats(
        sent=sent,
        recv=recv,
        loss_pct=loss_pct,
        min=round(min(rtts), 1) if rtts else None,
        avg=round(sum(rtts) / len(rtts), 1) if rtts else None,
        max=round(max(rtts), 1) if rtts else None,
    )


@dataclass
class TargetRuntime:
    """稼働中ターゲットのランタイム状態。"""

    target_id: str
    host: str
    interval: float
    task: asyncio.Task | None = None
    history: deque[PingSample] = field(default_factory=lambda: deque(maxlen=HISTORY_MAXLEN))

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    @property
    def last_sample(self) -> PingSample | None:
        return self.history[-1] if self.history else None

    def stats_60(self) -> tuple[float | None, float | None]:
        """直近60サンプルの loss_pct と avg_rtt を返す。"""
        recent = list(self.history)[-60:]
        if not recent:
            return None, None
        ok_samples = [s for s in recent if s.ok and s.rtt_ms is not None]
        loss_pct = round((len(recent) - len(ok_samples)) / len(recent) * 100, 1)
        avg_rtt = round(sum(s.rtt_ms for s in ok_samples) / len(ok_samples), 1) if ok_samples else None
        return loss_pct, avg_rtt


class PingMonitor:
    """全ターゲットの連続監視を管理し、SSE購読者へブロードキャストする。"""

    def __init__(self) -> None:
        self._runtimes: dict[str, TargetRuntime] = {}
        self._subscribers: set[asyncio.Queue] = set()

    def _get_or_create_runtime(self, target_id: str, host: str, interval: float) -> TargetRuntime:
        rt = self._runtimes.get(target_id)
        if rt is None:
            rt = TargetRuntime(target_id=target_id, host=host, interval=interval)
            self._runtimes[target_id] = rt
        else:
            rt.host = host
            rt.interval = interval
        return rt

    def is_running(self, target_id: str) -> bool:
        rt = self._runtimes.get(target_id)
        return rt.running if rt else False

    def get_runtime(self, target_id: str) -> TargetRuntime | None:
        return self._runtimes.get(target_id)

    def all_running_ids(self) -> list[str]:
        return [tid for tid, rt in self._runtimes.items() if rt.running]

    async def start(self, target_id: str, host: str, interval: float) -> None:
        """ターゲットの連続監視ループを開始する（既に稼働中なら何もしない）。"""
        interval = max(MIN_INTERVAL, min(MAX_INTERVAL, interval))
        rt = self._get_or_create_runtime(target_id, host, interval)
        if rt.running:
            return
        rt.task = asyncio.create_task(self._loop(rt))

    async def stop(self, target_id: str) -> None:
        """ターゲットの連続監視ループを停止し、子プロセスが残らないようにする。"""
        rt = self._runtimes.get(target_id)
        if rt is None or rt.task is None:
            return
        rt.task.cancel()
        try:
            await rt.task
        except asyncio.CancelledError:
            pass
        rt.task = None

    async def start_all(self, targets: list[tuple[str, str, float]]) -> None:
        """[(id, host, interval), ...] を一括開始する。"""
        await asyncio.gather(*(self.start(tid, host, interval) for tid, host, interval in targets))

    async def stop_all(self) -> None:
        """全ターゲットの監視を停止する。"""
        ids = list(self._runtimes.keys())
        await asyncio.gather(*(self.stop(tid) for tid in ids))

    async def shutdown(self) -> None:
        """アプリ終了時に全タスクをキャンセルし子プロセスを残さない。"""
        await self.stop_all()

    def subscribe(self) -> asyncio.Queue:
        """SSE購読用のキューを登録する。"""
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    def _broadcast(self, event: dict) -> None:
        for q in list(self._subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                # 遅い購読者は古いイベントを捨てて詰まらせない
                try:
                    q.get_nowait()
                    q.put_nowait(event)
                except asyncio.QueueEmpty:
                    pass

    async def _loop(self, rt: TargetRuntime) -> None:
        try:
            while True:
                rtt, ok = await _run_single_ping(rt.host, MONITOR_WAIT_MS, MONITOR_TIMEOUT_SEC)
                sample = PingSample(ts=time.time(), rtt_ms=rtt, ok=ok)
                rt.history.append(sample)
                self._broadcast(
                    {
                        "type": "sample",
                        "target_id": rt.target_id,
                        "ts": sample.ts,
                        "rtt_ms": sample.rtt_ms,
                        "ok": sample.ok,
                    }
                )
                await asyncio.sleep(rt.interval)
        except asyncio.CancelledError:
            raise

    def remove_target(self, target_id: str) -> None:
        """削除されたターゲットのランタイム状態を破棄する（呼び出し前にstop済みであること）。"""
        self._runtimes.pop(target_id, None)


monitor = PingMonitor()
