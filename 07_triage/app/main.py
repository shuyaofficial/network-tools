"""障害トリアージAI — FastAPIエントリポイント。

- lifespan で data/ を 0700 確保する（Path(__file__) 基準）。
- /api に APIルータをマウントし、その後 StaticFiles(html=True) で静的配信する。
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import router as api_router
from app.store import ensure_data_dir

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_data_dir()
    yield


app = FastAPI(title="障害トリアージ AI", lifespan=lifespan)

app.include_router(api_router, prefix="/api")
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
