"""App6 ターミナル — FastAPI エントリポイント（127.0.0.1:8606、start.sh で固定）。"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import api, ws
from .services.session import close_all
from .store import ensure_dirs

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_dirs()
    yield
    await close_all()  # 残存セッション/子プロセスを確実に始末する


app = FastAPI(title="ターミナル", lifespan=lifespan)
app.include_router(api.router, prefix="/api")
app.include_router(ws.router)
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
