"""REST API: プロファイル / スニペット / シリアルポート列挙 / セッションログ。"""
from __future__ import annotations

import glob
import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

from .models import ProfileIn, SnippetIn
from .services.session import active_count
from .store import LOG_DIR, profiles_store, snippets_store

router = APIRouter()

_LOG_NAME_RE = re.compile(r"^[\w.\-ぁ-んァ-ヶ一-龠ー]+\.log$")


# ---------------------------------------------------------------- profiles

@router.get("/profiles")
def list_profiles() -> list[dict]:
    return profiles_store.load()


@router.post("/profiles")
def create_profile(body: ProfileIn) -> dict:
    items = profiles_store.load()
    item = body.model_dump()
    item["id"] = profiles_store.new_id()
    items.append(item)
    profiles_store.save(items)
    return item


@router.put("/profiles/{pid}")
def update_profile(pid: str, body: ProfileIn) -> dict:
    items = profiles_store.load()
    for i, p in enumerate(items):
        if p.get("id") == pid:
            item = body.model_dump()
            item["id"] = pid
            items[i] = item
            profiles_store.save(items)
            return item
    raise HTTPException(404, "プロファイルが見つかりません")


@router.delete("/profiles/{pid}")
def delete_profile(pid: str) -> dict:
    items = profiles_store.load()
    rest = [p for p in items if p.get("id") != pid]
    if len(rest) == len(items):
        raise HTTPException(404, "プロファイルが見つかりません")
    profiles_store.save(rest)
    return {"ok": True}


# ---------------------------------------------------------------- snippets

@router.get("/snippets")
def list_snippets() -> list[dict]:
    return snippets_store.load()


@router.post("/snippets")
def create_snippet(body: SnippetIn) -> dict:
    items = snippets_store.load()
    item = body.model_dump()
    item["id"] = snippets_store.new_id()
    items.append(item)
    snippets_store.save(items)
    return item


@router.put("/snippets/{sid}")
def update_snippet(sid: str, body: SnippetIn) -> dict:
    items = snippets_store.load()
    for i, s in enumerate(items):
        if s.get("id") == sid:
            item = body.model_dump()
            item["id"] = sid
            items[i] = item
            snippets_store.save(items)
            return item
    raise HTTPException(404, "スニペットが見つかりません")


@router.delete("/snippets/{sid}")
def delete_snippet(sid: str) -> dict:
    items = snippets_store.load()
    rest = [s for s in items if s.get("id") != sid]
    if len(rest) == len(items):
        raise HTTPException(404, "スニペットが見つかりません")
    snippets_store.save(rest)
    return {"ok": True}


# ---------------------------------------------------------------- serial / logs / meta

@router.get("/serial-ports")
def serial_ports() -> list[str]:
    return sorted(glob.glob("/dev/cu.*"))


@router.get("/logs")
def list_logs() -> list[dict]:
    if not LOG_DIR.exists():
        return []
    out = []
    for p in LOG_DIR.iterdir():
        if p.is_file() and p.suffix == ".log":
            st = p.stat()
            out.append({"name": p.name, "size": st.st_size, "mtime": st.st_mtime})
    return sorted(out, key=lambda x: x["mtime"], reverse=True)


def _log_path(name: str):
    if not _LOG_NAME_RE.match(name):
        raise HTTPException(400, "不正なファイル名です")
    path = (LOG_DIR / name).resolve()
    if path.parent != LOG_DIR.resolve() or not path.is_file():
        raise HTTPException(404, "ログが見つかりません")
    return path


@router.get("/logs/content")
def log_content(name: str) -> PlainTextResponse:
    path = _log_path(name)
    return PlainTextResponse(path.read_text(encoding="utf-8", errors="replace"))


@router.delete("/logs/{name}")
def delete_log(name: str) -> dict:
    path = _log_path(name)
    path.unlink()
    return {"ok": True}


@router.get("/meta")
def meta() -> dict:
    try:
        import serial  # noqa: F401
        serial_ok = True
    except ImportError:
        serial_ok = False
    return {"active_sessions": active_count(), "serial_available": serial_ok}
