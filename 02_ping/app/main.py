"""Ping実行・確認アプリ — FastAPIエントリポイント。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import router as api_router
from app.services.pinger import monitor
from app.store import ensure_data_dir, ensure_reports_dir

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="Ping実行・確認")


@app.on_event("startup")
async def on_startup() -> None:
    ensure_data_dir()
    ensure_reports_dir()


@app.on_event("shutdown")
async def on_shutdown() -> None:
    await monitor.shutdown()


app.include_router(api_router, prefix="/api")
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
