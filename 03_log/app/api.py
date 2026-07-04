"""API ルーティング定義。"""
from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query

from app import creds, store
from app.models import (
    CollectRequest,
    CollectResponse,
    CommandSetCreate,
    CommandSetOut,
    DeviceCreate,
    DeviceOut,
    DiffLinePair,
    DiffResponse,
    RunDetailOut,
    RunItemOut,
    RunOut,
    SearchHit,
)
from app.services.collector import LOGS_DIR, run_collection, sanitize_name

router = APIRouter()

HOST_RE = re.compile(r"^[A-Za-z0-9._:-]{1,253}$")
MAX_SEARCH_HITS = 200


def _device_to_out(row) -> DeviceOut:
    return DeviceOut(
        id=row["id"],
        name=row["name"],
        host=row["host"],
        port=row["port"],
        device_type=row["device_type"],
        username=row["username"],
        has_password=creds.has_password(row["id"]),
    )


def _validate_host(host: str) -> None:
    if not HOST_RE.match(host):
        raise HTTPException(status_code=400, detail="ホスト名の形式が不正です")


# ---- devices ----

@router.get("/devices", response_model=list[DeviceOut])
def list_devices() -> list[DeviceOut]:
    return [_device_to_out(r) for r in store.list_devices()]


@router.post("/devices", response_model=DeviceOut)
def create_device(req: DeviceCreate) -> DeviceOut:
    _validate_host(req.host)
    if not req.name.strip():
        raise HTTPException(status_code=400, detail="デバイス名は必須です")
    device_id = store.create_device(
        req.name.strip(), req.host.strip(), req.port, req.device_type, req.username
    )
    if req.password or req.secret:
        creds.set_credential(device_id, req.password, req.secret)
    row = store.get_device(device_id)
    assert row is not None
    return _device_to_out(row)


@router.put("/devices/{device_id}", response_model=DeviceOut)
def update_device(device_id: int, req: DeviceCreate) -> DeviceOut:
    _validate_host(req.host)
    existing = store.get_device(device_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="デバイスが見つかりません")
    if not req.name.strip():
        raise HTTPException(status_code=400, detail="デバイス名は必須です")
    store.update_device(
        device_id, req.name.strip(), req.host.strip(), req.port, req.device_type, req.username
    )
    # 入力があった時だけ上書き（空/Noneなら既存パスワードを維持）
    if req.password or req.secret:
        creds.set_credential(device_id, req.password, req.secret)
    row = store.get_device(device_id)
    assert row is not None
    return _device_to_out(row)


@router.delete("/devices/{device_id}")
def delete_device(device_id: int) -> dict:
    store.delete_device(device_id)
    creds.delete_credential(device_id)
    return {"ok": True}


# ---- command sets ----

@router.get("/command-sets", response_model=list[CommandSetOut])
def list_command_sets() -> list[CommandSetOut]:
    return [
        CommandSetOut(id=r["id"], name=r["name"], commands=json.loads(r["commands"]))
        for r in store.list_command_sets()
    ]


@router.post("/command-sets", response_model=CommandSetOut)
def create_command_set(req: CommandSetCreate) -> CommandSetOut:
    if not req.name.strip():
        raise HTTPException(status_code=400, detail="コマンドセット名は必須です")
    if not req.commands:
        raise HTTPException(status_code=400, detail="コマンドを1つ以上指定してください")
    cs_id = store.create_command_set(req.name.strip(), req.commands)
    row = store.get_command_set(cs_id)
    assert row is not None
    return CommandSetOut(id=row["id"], name=row["name"], commands=json.loads(row["commands"]))


# ---- collect / runs ----

@router.post("/collect", response_model=CollectResponse)
def collect(req: CollectRequest, background_tasks: BackgroundTasks) -> CollectResponse:
    if not req.device_ids:
        raise HTTPException(status_code=400, detail="デバイスを1つ以上選択してください")
    if store.get_command_set(req.command_set_id) is None:
        raise HTTPException(status_code=404, detail="コマンドセットが見つかりません")
    try:
        sanitize_name(req.case_name)
        sanitize_name(req.work_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    run_id = store.create_run(req.case_name.strip(), req.work_name.strip(), req.phase)
    background_tasks.add_task(
        run_collection,
        run_id,
        req.device_ids,
        req.command_set_id,
        req.case_name.strip(),
        req.work_name.strip(),
        req.phase,
    )
    return CollectResponse(run_id=run_id)


@router.get("/runs", response_model=list[RunOut])
def list_runs() -> list[RunOut]:
    return [
        RunOut(
            id=r["id"],
            case_name=r["case_name"],
            work_name=r["work_name"],
            phase=r["phase"],
            started_at=r["started_at"],
            status=r["status"],
        )
        for r in store.list_runs()
    ]


@router.get("/runs/{run_id}", response_model=RunDetailOut)
def get_run(run_id: int) -> RunDetailOut:
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="実行が見つかりません")
    items = []
    for item in store.list_run_items(run_id):
        device = store.get_device(item["device_id"])
        items.append(
            RunItemOut(
                id=item["id"],
                device_id=item["device_id"],
                device_name=device["name"] if device else f"#{item['device_id']}",
                status=item["status"],
                error=item["error"],
                log_path=item["log_path"],
            )
        )
    return RunDetailOut(
        id=run["id"],
        case_name=run["case_name"],
        work_name=run["work_name"],
        phase=run["phase"],
        started_at=run["started_at"],
        status=run["status"],
        items=items,
    )


# ---- logs ----

def _resolve_log_path(rel_path: str) -> Path:
    """data/logs 配下に必ず resolve されることを検証する（パストラバーサル対策）。"""
    base = LOGS_DIR.resolve()
    candidate = (base / rel_path).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        raise HTTPException(status_code=400, detail="不正なパスです") from None
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="ログファイルが見つかりません")
    return candidate


@router.get("/logs/tree")
def logs_tree() -> dict:
    tree: dict[str, dict[str, list[str]]] = {}
    if not LOGS_DIR.exists():
        return tree
    for case_dir in sorted(p for p in LOGS_DIR.iterdir() if p.is_dir()):
        works: dict[str, list[str]] = {}
        for work_dir in sorted(p for p in case_dir.iterdir() if p.is_dir()):
            files = sorted(f.name for f in work_dir.iterdir() if f.is_file())
            works[work_dir.name] = files
        tree[case_dir.name] = works
    return tree


@router.get("/logs/content")
def logs_content(path: str = Query(...)) -> dict:
    file_path = _resolve_log_path(path)
    return {"path": path, "content": file_path.read_text(encoding="utf-8", errors="replace")}


@router.get("/logs/search", response_model=list[SearchHit])
def logs_search(q: str = Query(..., min_length=1)) -> list[SearchHit]:
    hits: list[SearchHit] = []
    if not LOGS_DIR.exists():
        return hits
    base = LOGS_DIR.resolve()
    for file_path in sorted(base.rglob("*.log")):
        if len(hits) >= MAX_SEARCH_HITS:
            break
        try:
            text = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = str(file_path.relative_to(base))
        for line_no, line in enumerate(text.splitlines(), start=1):
            if q in line:
                hits.append(SearchHit(path=rel, line_no=line_no, line=line))
                if len(hits) >= MAX_SEARCH_HITS:
                    break
    return hits


@router.get("/diff", response_model=DiffResponse)
def diff(a: str = Query(...), b: str = Query(...)) -> DiffResponse:
    path_a = _resolve_log_path(a)
    path_b = _resolve_log_path(b)
    lines_a = path_a.read_text(encoding="utf-8", errors="replace").splitlines()
    lines_b = path_b.read_text(encoding="utf-8", errors="replace").splitlines()

    unified = "\n".join(
        difflib.unified_diff(lines_a, lines_b, fromfile=a, tofile=b, lineterm="")
    )

    matcher = difflib.SequenceMatcher(a=lines_a, b=lines_b)
    pairs: list[DiffLinePair] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        span = max(i2 - i1, j2 - j1)
        for offset in range(span):
            li = i1 + offset
            rj = j1 + offset
            left_no = li + 1 if li < i2 else None
            right_no = rj + 1 if rj < j2 else None
            pairs.append(
                DiffLinePair(
                    tag=tag,
                    left_no=left_no,
                    left_text=lines_a[li] if left_no else None,
                    right_no=right_no,
                    right_text=lines_b[rj] if right_no else None,
                )
            )
    return DiffResponse(unified=unified, pairs=pairs)
