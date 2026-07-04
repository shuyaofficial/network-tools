"""FastAPI アプリのエントリポイント。"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import router as api_router
from app.creds import ensure_data_dir as ensure_creds_dir
from app.store import ensure_data_dir as ensure_store_dir
from app.store import init_db

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="事後ログ取得・管理")
app.include_router(api_router, prefix="/api")
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")


@app.on_event("startup")
def _startup() -> None:
    ensure_store_dir()
    ensure_creds_dir()
    init_db()
