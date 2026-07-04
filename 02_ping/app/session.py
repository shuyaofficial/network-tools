"""障害試験モードのセッション管理。"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from secrets import token_hex

from app.models import Target
from app.report import build_and_save
from app.services.pinger import PingMonitor, run_traceroute

TRACEROUTE_BATCH_TIMEOUT_SEC = 180


@dataclass
class TestSession:
    """障害試験モードの1セッション。"""

    id: str = field(default_factory=lambda: token_hex(6))
    started_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    target_ids: list[str] = field(default_factory=list)
    status: str = "running"  # "running" | "stopped"
    report_name: str | None = None

    def to_dict(self) -> dict:
        elapsed = (self.ended_at or time.time()) - self.started_at
        return {
            "id": self.id,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "target_ids": self.target_ids,
            "status": self.status,
            "report_name": self.report_name,
            "elapsed_sec": round(elapsed, 1),
        }


class TestSessionManager:
    """障害試験モードのセッションをシングルトンで管理する。"""

    def __init__(self) -> None:
        self._session: TestSession | None = None

    def state(self) -> dict | None:
        """現セッションの状態を返す（セッションが一度もなければNone）。"""
        if self._session is None:
            return None
        return self._session.to_dict()

    async def start(self, targets: list[Target], monitor: PingMonitor) -> TestSession:
        """指定ターゲットで障害試験モードを開始する。既に稼働中ならValueError。"""
        if self._session is not None and self._session.status == "running":
            raise ValueError("既に障害試験モードが実行中です")

        for t in targets:
            monitor.reset_outages(t.id)
            await monitor.start(t.id, t.host, t.interval, t.src_ip, t.size)

        session = TestSession(target_ids=[t.id for t in targets])
        self._session = session
        return session

    async def stop(
        self,
        monitor: PingMonitor,
        with_traceroute: bool,
        targets: list[Target],
    ) -> TestSession:
        """障害試験モードを停止し、レポートを生成する。"""
        if self._session is None or self._session.status != "running":
            raise ValueError("実行中の障害試験モードがありません")

        session = self._session
        for t in targets:
            await monitor.stop(t.id)

        traceroutes: dict[str, str] | None = None
        if with_traceroute:
            traceroutes = {}
            hosts = list({t.host for t in targets})
            try:
                results = await asyncio.wait_for(
                    asyncio.gather(*(run_traceroute(h) for h in hosts)),
                    timeout=TRACEROUTE_BATCH_TIMEOUT_SEC,
                )
                traceroutes = dict(zip(hosts, results))
            except asyncio.TimeoutError:
                traceroutes = {h: "traceroute: 全体タイムアウト（180秒超過）" for h in hosts}

        session.ended_at = time.time()
        session.status = "stopped"
        report_name = build_and_save(session, targets, monitor, traceroutes)
        session.report_name = report_name
        return session


session_mgr = TestSessionManager()
