"""WebSocket ハンドラ。

プロトコル（text フレーム、先頭1バイトのタグで多重化）:
  '0' + データ         端末 I/O（UTF-8）
  '1' + JSON           制御・イベント
    client→server: {"t":"resize","cols":C,"rows":R} / {"t":"macro",...} / {"t":"macro_cancel"}
    server→client: {"t":"ready"} → {"t":"opened",...} / {"t":"exit"} / {"t":"error","msg"}
                   {"t":"macro_progress"|"macro_done"|"macro_error",...}

ハンドシェイク: accept → ready 送信 → クライアントの初回 resize を待ってから
セッションを spawn する（初期出力がレイアウト崩れしないように）。
"""
from __future__ import annotations

import asyncio
import codecs
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from .services.macro import MacroRunner
from .services.session import (
    MAX_SESSIONS,
    SessionError,
    SessionLogger,
    active_count,
    build_session,
    register,
    resolve_config,
    unregister,
)

router = APIRouter()

HANDSHAKE_TIMEOUT_S = 10


def _ctrl(obj: dict) -> str:
    return "1" + json.dumps(obj, ensure_ascii=False)


def _clamp(v, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(int(v), hi))
    except (TypeError, ValueError):
        return default


@router.websocket("/ws/session")
async def ws_session(ws: WebSocket) -> None:
    await ws.accept()

    if active_count() >= MAX_SESSIONS:
        await ws.send_text(_ctrl({"t": "error", "msg": f"同時セッション数の上限（{MAX_SESSIONS}）に達しています"}))
        await ws.close()
        return

    try:
        cfg = resolve_config(dict(ws.query_params))
    except SessionError as e:
        await ws.send_text(_ctrl({"t": "error", "msg": str(e)}))
        await ws.close()
        return

    # ハンドシェイク: 初回 resize を待つ（来なければ 80x24）
    await ws.send_text(_ctrl({"t": "ready"}))
    cols, rows = 80, 24
    try:
        raw = await asyncio.wait_for(ws.receive_text(), timeout=HANDSHAKE_TIMEOUT_S)
        if raw.startswith("1"):
            c = json.loads(raw[1:])
            if c.get("t") == "resize":
                cols = _clamp(c.get("cols"), 2, 500, 80)
                rows = _clamp(c.get("rows"), 2, 300, 24)
    except (asyncio.TimeoutError, json.JSONDecodeError):
        pass
    except WebSocketDisconnect:
        return

    session = build_session(cfg)
    logger = None  # 接続成功後に生成（失敗時に空ログを残さない）
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    macro = MacroRunner(session.write)
    q: asyncio.Queue = asyncio.Queue()

    def on_output(data: bytes) -> None:
        if logger:
            logger.write_out(data)
        text = decoder.decode(data)
        if text:
            macro.feed(text)
            q.put_nowait("0" + text)

    def on_exit() -> None:
        q.put_nowait(_ctrl({"t": "exit"}))
        q.put_nowait(None)

    session.on_output = on_output
    session.on_exit = on_exit

    try:
        await session.start(cols, rows)
    except SessionError as e:
        await ws.send_text(_ctrl({"t": "error", "msg": str(e)}))
        await ws.close()
        return

    if cfg.log_enabled:
        logger = SessionLogger(cfg.name, cfg.log_input)
    register(session)
    await ws.send_text(_ctrl({
        "t": "opened",
        "name": cfg.name,
        "type": cfg.type,
        "log": logger.path.name if logger else None,
    }))

    async def sender() -> None:
        while True:
            item = await q.get()
            if item is None:
                break
            try:
                await ws.send_text(item)
            except Exception:
                break

    send_task = asyncio.create_task(sender())

    def notify(obj: dict) -> None:
        q.put_nowait(_ctrl(obj))

    try:
        while True:
            raw = await ws.receive_text()
            if not raw:
                continue
            tag, payload = raw[0], raw[1:]
            if tag == "0":
                data = payload.encode()
                if logger:
                    logger.write_in(data)
                session.write(data)
            elif tag == "1":
                try:
                    c = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                t = c.get("t")
                if t == "resize":
                    session.resize(
                        _clamp(c.get("cols"), 2, 500, 80),
                        _clamp(c.get("rows"), 2, 300, 24),
                    )
                elif t == "macro":
                    if not macro.start(c, notify):
                        notify({"t": "macro_error", "msg": "別のマクロが実行中です"})
                elif t == "macro_cancel":
                    macro.cancel()
    except WebSocketDisconnect:
        pass
    finally:
        macro.cancel()
        unregister(session)
        try:
            await session.close()
        except Exception:
            pass
        if logger:
            logger.close()
        send_task.cancel()
        try:
            await ws.close()
        except Exception:
            pass
