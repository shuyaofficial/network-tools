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

# 障害試験モード: 連続失敗がこの回数に達したら「断」開始とみなす。
# 将来的にユーザー設定で閾値化する余地を残すため、判定は必ずこの定数を参照すること。
OUTAGE_FAIL_THRESHOLD = 1

TRACEROUTE_BIN = "/usr/sbin/traceroute"
TRACEROUTE_TIMEOUT_SEC = 45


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


@dataclass
class OutageEvent:
    """通信断イベント（開始〜復旧）。"""

    start_ts: float
    end_ts: float | None = None

    @property
    def duration_sec(self) -> float | None:
        if self.end_ts is None:
            return None
        return round(self.end_ts - self.start_ts, 1)


async def _run_single_ping(
    host: str,
    timeout_ms: int,
    timeout_sec: int,
    src_ip: str | None = None,
    size: int | None = None,
) -> tuple[float | None, bool]:
    """ping -c 1 を1回実行してRTT(ms)と成否を返す。"""
    proc = None
    try:
        args: list[str] = [
            "-c",
            "1",
            "-W",
            str(timeout_ms),
            "-t",
            str(timeout_sec),
        ]
        if src_ip:
            args += ["-S", src_ip]
        if size is not None:
            args += ["-s", str(size)]
        args += ["--", host]  # 以降をオプションとして解釈させない（"-" 始まりホスト対策）
        proc = await asyncio.create_subprocess_exec(
            PING_BIN,
            *args,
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


async def run_traceroute(host: str) -> str:
    """traceroute を1回実行して生出力を文字列で返す（例外にせずタイムアウト文言を返す）。"""
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            TRACEROUTE_BIN,
            "-n",
            "-w",
            "2",
            "-q",
            "1",
            "-m",
            "30",
            "--",
            host,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            stdout_bytes, _ = await asyncio.wait_for(
                proc.communicate(), timeout=TRACEROUTE_TIMEOUT_SEC
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return f"traceroute {host}: タイムアウト（45秒超過）"
        return stdout_bytes.decode("utf-8", errors="replace")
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


@dataclass
class TargetRuntime:
    """稼働中ターゲットのランタイム状態。"""

    target_id: str
    host: str
    interval: float
    src_ip: str | None = None
    size: int | None = None
    task: asyncio.Task | None = None
    history: deque[PingSample] = field(default_factory=lambda: deque(maxlen=HISTORY_MAXLEN))
    outages: list[OutageEvent] = field(default_factory=list)
    _in_outage: bool = False
    fail_streak: int = 0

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

    def full_stats(self) -> dict:
        """history全体からの統計（sent/recv/fail/loss_pct/min/avg/max）を返す。"""
        samples = list(self.history)
        sent = len(samples)
        ok_samples = [s for s in samples if s.ok and s.rtt_ms is not None]
        recv = len(ok_samples)
        fail = sent - recv
        loss_pct = round(fail / sent * 100, 1) if sent else 0.0
        rtts = [s.rtt_ms for s in ok_samples if s.rtt_ms is not None]
        return {
            "sent": sent,
            "recv": recv,
            "fail": fail,
            "loss_pct": loss_pct,
            "min": round(min(rtts), 1) if rtts else None,
            "avg": round(sum(rtts) / len(rtts), 1) if rtts else None,
            "max": round(max(rtts), 1) if rtts else None,
        }


def _update_outage(rt: TargetRuntime, sample: PingSample) -> tuple[str, OutageEvent] | None:
    """failed/okサンプルを受けて断イベントの開始/終了を判定する。

    - 失敗: fail_streak を+1。streakが閾値に達し、かつ断中でなければ OutageEvent を開始。
    - 成功: fail_streak を0にリセット。断中であれば復旧としてイベントを終了。
    それ以外は None を返す（イベントの開始/終了なし）。
    """
    if not sample.ok:
        rt.fail_streak += 1
        if rt.fail_streak >= OUTAGE_FAIL_THRESHOLD and not rt._in_outage:
            ev = OutageEvent(start_ts=sample.ts)
            rt.outages.append(ev)
            rt._in_outage = True
            return ("start", ev)
        return None

    rt.fail_streak = 0
    if rt._in_outage:
        ev = rt.outages[-1]
        ev.end_ts = sample.ts
        rt._in_outage = False
        return ("end", ev)
    return None


class PingMonitor:
    """全ターゲットの連続監視を管理し、SSE購読者へブロードキャストする。"""

    def __init__(self) -> None:
        self._runtimes: dict[str, TargetRuntime] = {}
        self._subscribers: set[asyncio.Queue] = set()

    def _get_or_create_runtime(
        self,
        target_id: str,
        host: str,
        interval: float,
        src_ip: str | None = None,
        size: int | None = None,
    ) -> TargetRuntime:
        rt = self._runtimes.get(target_id)
        if rt is None:
            rt = TargetRuntime(
                target_id=target_id, host=host, interval=interval, src_ip=src_ip, size=size
            )
            self._runtimes[target_id] = rt
        else:
            rt.host = host
            rt.interval = interval
            rt.src_ip = src_ip
            rt.size = size
        return rt

    def is_running(self, target_id: str) -> bool:
        rt = self._runtimes.get(target_id)
        return rt.running if rt else False

    def get_runtime(self, target_id: str) -> TargetRuntime | None:
        return self._runtimes.get(target_id)

    def all_running_ids(self) -> list[str]:
        return [tid for tid, rt in self._runtimes.items() if rt.running]

    async def start(
        self,
        target_id: str,
        host: str,
        interval: float,
        src_ip: str | None = None,
        size: int | None = None,
    ) -> None:
        """ターゲットの連続監視ループを開始する（既に稼働中なら何もしない）。"""
        interval = max(MIN_INTERVAL, min(MAX_INTERVAL, interval))
        is_new = target_id not in self._runtimes
        rt = self._get_or_create_runtime(target_id, host, interval, src_ip, size)
        if rt.running:
            return
        if not is_new:
            # stop/start跨ぎの断状態持ち越し防止・断時間の過大計上防止:
            # 未クローズの断は「観測できた最後の時点」でクローズし、in_outage/fail_streakを清算する。
            if rt.outages and rt.outages[-1].end_ts is None:
                rt.outages[-1].end_ts = rt.last_sample.ts if rt.last_sample else time.time()
            rt._in_outage = False
            rt.fail_streak = 0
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

    async def start_all(
        self, targets: list[tuple[str, str, float, str | None, int | None]]
    ) -> None:
        """[(id, host, interval, src_ip, size), ...] を一括開始する。"""
        await asyncio.gather(
            *(
                self.start(tid, host, interval, src_ip, size)
                for tid, host, interval, src_ip, size in targets
            )
        )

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
                rtt, ok = await _run_single_ping(
                    rt.host, MONITOR_WAIT_MS, MONITOR_TIMEOUT_SEC, rt.src_ip, rt.size
                )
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
                outage_change = _update_outage(rt, sample)
                if outage_change is not None:
                    event_kind, ev = outage_change
                    self._broadcast(
                        {
                            "type": "outage",
                            "target_id": rt.target_id,
                            "event": event_kind,
                            "start_ts": ev.start_ts,
                            "end_ts": ev.end_ts,
                            "duration_sec": ev.duration_sec,
                        }
                    )
                await asyncio.sleep(rt.interval)
        except asyncio.CancelledError:
            raise

    def remove_target(self, target_id: str) -> None:
        """削除されたターゲットのランタイム状態を破棄する（呼び出し前にstop済みであること）。"""
        self._runtimes.pop(target_id, None)

    def get_outages(self, target_id: str) -> list[OutageEvent]:
        """指定ターゲットの断イベント一覧を返す。"""
        rt = self._runtimes.get(target_id)
        return rt.outages if rt else []

    def reset_outages(self, target_id: str) -> None:
        """指定ターゲットの断イベント記録をリセットする（試験開始時に使用）。"""
        rt = self._runtimes.get(target_id)
        if rt is None:
            return
        rt.outages = []
        rt._in_outage = False
        rt.fail_streak = 0

    def full_stats(self, target_id: str) -> dict:
        """指定ターゲットのhistory全体からの統計を返す。"""
        rt = self._runtimes.get(target_id)
        if rt is None:
            return {"sent": 0, "recv": 0, "fail": 0, "loss_pct": 0.0, "min": None, "avg": None, "max": None}
        return rt.full_stats()


monitor = PingMonitor()
