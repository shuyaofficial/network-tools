"""コンフィグ管理アプリ — APIルータ。"""

from __future__ import annotations

import difflib

from fastapi import APIRouter, HTTPException, Query

from app import creds, store
from app.models import (
    DeviceCreate,
    DeviceOut,
    DiffLinePair,
    DiffResponse,
    FetchResult,
    SearchHit,
    SnapshotContentOut,
    SnapshotImportIn,
    SnapshotListItem,
)
from app.services.fetcher import fetch
from app.services.transport import TransportError

router = APIRouter()


def _device_out(device: dict) -> DeviceOut:
    return DeviceOut(
        **device,
        has_password=creds.has_password(device["id"]),
    )


def _find_device_or_404(device_id: int) -> dict:
    device = store.get_device(device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="デバイスが見つかりません")
    return device


# ---------- devices ----------


@router.get("/devices", response_model=list[DeviceOut])
def get_devices() -> list[DeviceOut]:
    return [_device_out(d) for d in store.list_devices()]


@router.post("/devices", response_model=DeviceOut, status_code=201)
def create_device(body: DeviceCreate) -> DeviceOut:
    device = store.create_device(
        name=body.name,
        host=body.host,
        port=body.port,
        device_type=body.device_type,
        username=body.username,
    )
    if body.password or body.secret:
        creds.set_credential(device["id"], body.password, body.secret)
    device["snapshot_count"] = 0
    return _device_out(device)


@router.put("/devices/{device_id}", response_model=DeviceOut)
def update_device(device_id: int, body: DeviceCreate) -> DeviceOut:
    _find_device_or_404(device_id)
    device = store.update_device(
        device_id,
        name=body.name,
        host=body.host,
        port=body.port,
        device_type=body.device_type,
        username=body.username,
    )
    if device is None:
        raise HTTPException(status_code=404, detail="デバイスが見つかりません")
    if body.password or body.secret:
        creds.set_credential(device_id, body.password, body.secret)
    devices_by_id = {d["id"]: d["snapshot_count"] for d in store.list_devices()}
    device["snapshot_count"] = devices_by_id.get(device_id, 0)
    return _device_out(device)


@router.delete("/devices/{device_id}", status_code=204)
def delete_device(device_id: int) -> None:
    _find_device_or_404(device_id)
    store.delete_device(device_id)
    creds.delete_credential(device_id)


# ---------- fetch / import ----------


@router.post("/fetch/{device_id}", response_model=FetchResult)
def fetch_device(device_id: int) -> FetchResult:
    device = _find_device_or_404(device_id)
    credential = creds.get_credential(device_id)
    try:
        result = fetch(device, credential)
    except TransportError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return FetchResult(**result)


@router.post("/snapshots/import", response_model=FetchResult, status_code=201)
def import_snapshot(body: SnapshotImportIn) -> FetchResult:
    _find_device_or_404(body.device_id)
    result = store.insert_snapshot(body.device_id, body.content)
    return FetchResult(**result)


# ---------- snapshots ----------


@router.get("/devices/{device_id}/snapshots", response_model=list[SnapshotListItem])
def get_device_snapshots(device_id: int) -> list[SnapshotListItem]:
    _find_device_or_404(device_id)
    return [SnapshotListItem(**s) for s in store.list_snapshots(device_id)]


@router.get("/snapshots/{snapshot_id}", response_model=SnapshotContentOut)
def get_snapshot(snapshot_id: int) -> SnapshotContentOut:
    snapshot = store.get_snapshot(snapshot_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="スナップショットが見つかりません")
    return SnapshotContentOut(**snapshot)


@router.delete("/snapshots/{snapshot_id}", status_code=204)
def delete_snapshot(snapshot_id: int) -> None:
    if not store.delete_snapshot(snapshot_id):
        raise HTTPException(status_code=404, detail="スナップショットが見つかりません")


# ---------- diff ----------


@router.get("/diff", response_model=DiffResponse)
def get_diff(a: int = Query(...), b: int = Query(...)) -> DiffResponse:
    snap_a = store.get_snapshot(a)
    snap_b = store.get_snapshot(b)
    if snap_a is None or snap_b is None:
        raise HTTPException(status_code=404, detail="スナップショットが見つかりません")

    lines_a = snap_a["content"].splitlines()
    lines_b = snap_b["content"].splitlines()

    unified = "\n".join(
        difflib.unified_diff(
            lines_a,
            lines_b,
            fromfile=f"snapshot-{a}",
            tofile=f"snapshot-{b}",
            lineterm="",
        )
    )

    sm = difflib.SequenceMatcher(None, lines_a, lines_b, autojunk=False)
    pairs: list[DiffLinePair] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                pairs.append(
                    DiffLinePair(
                        tag="equal",
                        left_no=i1 + offset + 1,
                        left_text=lines_a[i1 + offset],
                        right_no=j1 + offset + 1,
                        right_text=lines_b[j1 + offset],
                    )
                )
        elif tag == "delete":
            for offset in range(i2 - i1):
                pairs.append(
                    DiffLinePair(tag="delete", left_no=i1 + offset + 1, left_text=lines_a[i1 + offset])
                )
        elif tag == "insert":
            for offset in range(j2 - j1):
                pairs.append(
                    DiffLinePair(tag="insert", right_no=j1 + offset + 1, right_text=lines_b[j1 + offset])
                )
        elif tag == "replace":
            max_len = max(i2 - i1, j2 - j1)
            for offset in range(max_len):
                left_idx = i1 + offset
                right_idx = j1 + offset
                pairs.append(
                    DiffLinePair(
                        tag="replace",
                        left_no=left_idx + 1 if left_idx < i2 else None,
                        left_text=lines_a[left_idx] if left_idx < i2 else None,
                        right_no=right_idx + 1 if right_idx < j2 else None,
                        right_text=lines_b[right_idx] if right_idx < j2 else None,
                    )
                )

    return DiffResponse(unified=unified, pairs=pairs)


# ---------- 検索 ----------


@router.get("/search", response_model=list[SearchHit])
def search_snapshots(q: str = Query(..., min_length=1)) -> list[SearchHit]:
    hits = store.search(q)
    return [SearchHit(**h) for h in hits]
