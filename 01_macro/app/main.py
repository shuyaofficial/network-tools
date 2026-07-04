"""FastAPI アプリのエントリポイント。"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import router as api_router

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="マクロ作成")
app.include_router(api_router, prefix="/api")
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
