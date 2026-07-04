"""Ping実行・確認アプリ — APIルータ。"""

from __future__ import annotations

import asyncio
import csv
import io
import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse, StreamingResponse

from app.models import OneshotIn, OneshotResult, Target, TargetIn
from app.services.pinger import KEEPALIVE_INTERVAL_SEC, monitor, run_oneshot
from app.store import load_targets, save_targets

router = APIRouter()


def _find_target(targets: list[Target], target_id: str) -> Target:
    for t in targets:
        if t.id == target_id:
            return t
    raise HTTPException(status_code=404, detail="ターゲットが見つかりません")


@router.get("/targets", response_model=list[Target])
def get_targets() -> list[Target]:
    return load_targets()


@router.post("/targets", response_model=Target, status_code=201)
def create_target(body: TargetIn) -> Target:
    targets = load_targets()
    new_target = Target(**body.model_dump())
    targets.append(new_target)
    save_targets(targets)
    return new_target


@router.put("/targets/{target_id}", response_model=Target)
def update_target(target_id: str, body: TargetIn) -> Target:
    targets = load_targets()
    existing = _find_target(targets, target_id)
    updated = existing.model_copy(update=body.model_dump())
    targets = [updated if t.id == target_id else t for t in targets]
    save_targets(targets)
    return updated


@router.delete("/targets/{target_id}", status_code=204)
async def delete_target(target_id: str) -> None:
    targets = load_targets()
    _find_target(targets, target_id)
    await monitor.stop(target_id)
    monitor.remove_target(target_id)
    targets = [t for t in targets if t.id != target_id]
    save_targets(targets)


@router.post("/targets/{target_id}/start", status_code=204)
async def start_target(target_id: str) -> None:
    targets = load_targets()
    target = _find_target(targets, target_id)
    await monitor.start(target.id, target.host, target.interval)


@router.post("/targets/{target_id}/stop", status_code=204)
async def stop_target(target_id: str) -> None:
    targets = load_targets()
    _find_target(targets, target_id)
    await monitor.stop(target_id)


@router.post("/start-all", status_code=204)
async def start_all() -> None:
    targets = load_targets()
    await monitor.start_all([(t.id, t.host, t.interval) for t in targets])


@router.post("/stop-all", status_code=204)
async def stop_all() -> None:
    await monitor.stop_all()


@router.get("/status")
def get_status() -> dict:
    targets = load_targets()
    result = {}
    for t in targets:
        rt = monitor.get_runtime(t.id)
        running = monitor.is_running(t.id)
        last_sample = None
        loss_pct_60 = None
        avg_rtt_60 = None
        if rt is not None:
            last = rt.last_sample
            if last is not None:
                last_sample = {"ts": last.ts, "rtt_ms": last.rtt_ms, "ok": last.ok}
            loss_pct_60, avg_rtt_60 = rt.stats_60()
        result[t.id] = {
            "running": running,
            "last_sample": last_sample,
            "loss_pct_60": loss_pct_60,
            "avg_rtt_60": avg_rtt_60,
        }
    return result


@router.post("/oneshot", response_model=OneshotResult)
async def oneshot(body: OneshotIn) -> OneshotResult:
    stats = await run_oneshot(body.host, body.count)
    return OneshotResult(**stats.__dict__)


@router.get("/history.csv")
def history_csv(target_id: str) -> PlainTextResponse:
    targets = load_targets()
    _find_target(targets, target_id)
    rt = monitor.get_runtime(target_id)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ts", "rtt_ms", "ok"])
    if rt is not None:
        for sample in rt.history:
            writer.writerow([sample.ts, sample.rtt_ms if sample.rtt_ms is not None else "", sample.ok])
    return PlainTextResponse(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="history_{target_id}.csv"'},
    )


@router.get("/stream")
async def stream() -> StreamingResponse:
    async def event_generator():
        queue = monitor.subscribe()
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_INTERVAL_SEC)
                    yield f"data: {json.dumps(event)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            raise
        finally:
            monitor.unsubscribe(queue)

    return StreamingResponse(event_generator(), media_type="text/event-stream")
