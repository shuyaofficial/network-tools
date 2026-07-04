"""コンフィグ管理アプリ — FastAPIエントリポイント。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import router as api_router
from app.store import ensure_data_dir, init_db

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="コンフィグ管理")


@app.on_event("startup")
async def on_startup() -> None:
    ensure_data_dir()
    init_db()


app.include_router(api_router, prefix="/api")
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
