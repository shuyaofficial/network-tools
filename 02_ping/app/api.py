"""Ping実行・確認アプリ — APIルータ。"""

from __future__ import annotations

import asyncio
import csv
import io
import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse, StreamingResponse

from app.models import (
    BulkIn,
    OneshotIn,
    OneshotResult,
    SessionStopIn,
    Target,
    TargetIn,
    TestSessionIn,
    TracerouteIn,
)
from app.report import list_reports, read_report
from app.services.pinger import KEEPALIVE_INTERVAL_SEC, monitor, run_oneshot, run_traceroute
from app.session import session_mgr
from app.store import load_targets, save_targets

router = APIRouter()


def _find_target(targets: list[Target], target_id: str) -> Target:
    for t in targets:
        if t.id == target_id:
            return t
    raise HTTPException(status_code=404, detail="ターゲットが見つかりません")


def _find_targets(targets: list[Target], target_ids: list[str]) -> list[Target]:
    by_id = {t.id: t for t in targets}
    result = []
    for tid in target_ids:
        t = by_id.get(tid)
        if t is None:
            raise HTTPException(status_code=404, detail=f"ターゲットが見つかりません: {tid}")
        result.append(t)
    return result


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
    await monitor.start(target.id, target.host, target.interval, target.src_ip, target.size)


@router.post("/targets/{target_id}/stop", status_code=204)
async def stop_target(target_id: str) -> None:
    targets = load_targets()
    _find_target(targets, target_id)
    await monitor.stop(target_id)


@router.post("/start-all", status_code=204)
async def start_all() -> None:
    targets = load_targets()
    await monitor.start_all([(t.id, t.host, t.interval, t.src_ip, t.size) for t in targets])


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


@router.post("/start-selected", status_code=204)
async def start_selected(body: BulkIn) -> None:
    targets = load_targets()
    selected = _find_targets(targets, body.target_ids)
    await monitor.start_all(
        [(t.id, t.host, t.interval, t.src_ip, t.size) for t in selected]
    )


@router.post("/stop-selected", status_code=204)
async def stop_selected(body: BulkIn) -> None:
    targets = load_targets()
    selected = _find_targets(targets, body.target_ids)
    await asyncio.gather(*(monitor.stop(t.id) for t in selected))


@router.get("/targets/{target_id}/outages")
def get_target_outages(target_id: str) -> list[dict]:
    targets = load_targets()
    _find_target(targets, target_id)
    return [
        {
            "start_ts": ev.start_ts,
            "end_ts": ev.end_ts,
            "duration_sec": ev.duration_sec,
        }
        for ev in monitor.get_outages(target_id)
    ]


@router.post("/traceroute", response_model=None)
async def traceroute(body: TracerouteIn) -> dict:
    output = await run_traceroute(body.host)
    return {"host": body.host, "output": output}


@router.post("/session/start")
async def session_start(body: TestSessionIn) -> dict:
    targets = load_targets()
    selected = _find_targets(targets, body.target_ids)
    try:
        session = await session_mgr.start(selected, monitor)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return session.to_dict()


@router.post("/session/stop")
async def session_stop(body: SessionStopIn) -> dict:
    state = session_mgr.state()
    if state is None or state["status"] != "running":
        raise HTTPException(status_code=409, detail="実行中の障害試験モードがありません")
    targets = load_targets()
    selected = _find_targets(targets, state["target_ids"])
    try:
        session = await session_mgr.stop(monitor, body.with_traceroute, selected)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return session.to_dict()


@router.get("/session/state")
def session_state() -> dict | None:
    return session_mgr.state()


@router.get("/reports")
def get_reports() -> list[dict]:
    return list_reports()


@router.get("/reports/{name}", response_class=PlainTextResponse)
def get_report(name: str) -> PlainTextResponse:
    content = read_report(name)
    if content is None:
        raise HTTPException(status_code=404, detail="レポートが見つかりません")
    return PlainTextResponse(content=content, media_type="text/plain")


@router.get("/reports/{name}/download")
def download_report(name: str) -> PlainTextResponse:
    content = read_report(name)
    if content is None:
        raise HTTPException(status_code=404, detail="レポートが見つかりません")
    return PlainTextResponse(
        content=content,
        media_type="text/plain",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
