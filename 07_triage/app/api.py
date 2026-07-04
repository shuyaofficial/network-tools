"""障害トリアージAI — APIルータ。"""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app import llm
from app.models import (
    HistoryMessage,
    SessionDetail,
    SessionMeta,
    SessionSaveRequest,
    TriageRequest,
)
from app.store import delete_session, list_sessions, load_session, save_session

router = APIRouter()

# SSE keepalive の送出間隔（秒）。長い思考中でも接続が切れないようにする。
KEEPALIVE_INTERVAL_SEC = 15.0


@router.get("/meta")
def get_meta() -> dict:
    """認証の有無とモデル名を返す。キー値は絶対に返さない。"""
    return {"credentials": llm.has_credentials(), "model": llm.MODEL}


def _build_new_user_message(body: TriageRequest) -> str:
    """症状・証拠・任意コンテキストを見出し付きで1つの user テキストに結合する。"""
    parts: list[str] = []
    symptoms = body.symptoms.strip()
    evidence = body.evidence.strip()
    context = body.context.strip()
    if symptoms:
        parts.append(f"# 症状\n{symptoms}")
    if evidence:
        parts.append(f"# 証拠（show出力・ログ・状態）\n{evidence}")
    if context:
        parts.append(f"# 補足（機器/ベンダー/変更履歴）\n{context}")
    if not parts:
        parts.append("（入力なし）")
    return "\n\n".join(parts)


def _sse(payload: dict) -> str:
    """dict を SSE の data 行に整形する。"""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/triage/stream")
async def triage_stream(body: TriageRequest) -> StreamingResponse:
    """症状・証拠を解析し、SSE で thinking/text/error/done を流す。"""

    async def gen():
        # 認証が無ければ即エラーを流して終了（アプリは落とさない）。
        if not llm.has_credentials():
            yield _sse(
                {
                    "type": "error",
                    "msg": "ANTHROPIC_API_KEY が未設定です。環境変数を設定してから再実行してください。",
                }
            )
            yield _sse({"type": "done"})
            return

        # 履歴 + 新規 user メッセージを構築する。
        messages: list[dict] = [
            {"role": m.role, "content": m.content} for m in body.history
        ]
        messages.append({"role": "user", "content": _build_new_user_message(body)})

        # llm.stream_triage を回しつつ、無出力が続く場合は keepalive を挟む。
        queue: asyncio.Queue[tuple[str, str] | None] = asyncio.Queue()

        async def pump() -> None:
            try:
                async for item in llm.stream_triage(messages):
                    await queue.put(item)
            finally:
                await queue.put(None)  # 終端マーカ

        task = asyncio.create_task(pump())
        try:
            while True:
                try:
                    item = await asyncio.wait_for(
                        queue.get(), timeout=KEEPALIVE_INTERVAL_SEC
                    )
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if item is None:
                    break
                kind, text = item
                if kind == "done":
                    yield _sse({"type": "done"})
                else:
                    yield _sse({"type": kind, "text": text})
        finally:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/sessions", response_model=list[SessionMeta])
def get_sessions() -> list[SessionMeta]:
    return list_sessions()


@router.post("/sessions", status_code=201)
def create_session(body: SessionSaveRequest) -> dict:
    session_id = save_session(body.title, body.messages)
    return {"id": session_id}


@router.get("/sessions/{session_id}", response_model=SessionDetail)
def get_session(session_id: str) -> SessionDetail:
    detail = load_session(session_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="セッションが見つかりません")
    return detail


@router.delete("/sessions/{session_id}", status_code=204)
def remove_session(session_id: str) -> None:
    ok = delete_session(session_id)
    if not ok:
        raise HTTPException(status_code=404, detail="セッションが見つかりません")
