"""FWポリシー管理アプリ — FastAPI エントリポイント。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import router as api_router
from app.store import ensure_data_dir

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="FWポリシー管理")


@app.on_event("startup")
def on_startup() -> None:
    ensure_data_dir()


app.include_router(api_router, prefix="/api")
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
