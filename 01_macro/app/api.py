"""API ルーティング定義。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from app.models import RenderRequest, TemplateDetail, TemplateSummary
from app.services.renderer import (
    TemplateNotFoundError,
    build_ttl,
    get_template,
    load_templates,
    render_body,
    validate_vars,
)

router = APIRouter()


@router.get("/templates", response_model=list[TemplateSummary])
def list_templates() -> list[TemplateSummary]:
    """テンプレート一覧（概要のみ）を返す。"""
    templates = load_templates()
    return [
        TemplateSummary(id=t.id, name=t.name, category=t.category, description=t.description)
        for t in templates
    ]


@router.get("/templates/{template_id}", response_model=TemplateDetail)
def get_template_detail(template_id: str) -> TemplateDetail:
    """指定IDのテンプレート全体（vars含む）を返す。"""
    try:
        return get_template(template_id)
    except TemplateNotFoundError as exc:
        raise HTTPException(status_code=404, detail="テンプレートが見つかりません") from exc


@router.post("/render")
def render(req: RenderRequest) -> JSONResponse:
    """変数を検証し、IOSコマンド列とTTLマクロを生成する。"""
    try:
        tpl = get_template(req.template_id)
    except TemplateNotFoundError as exc:
        raise HTTPException(status_code=404, detail="テンプレートが見つかりません") from exc

    values, errors = validate_vars(tpl, req.vars)
    if errors:
        return JSONResponse(content={"ok": False, "errors": errors}, status_code=200)

    try:
        txt = render_body(tpl, values)
    except Exception as exc:  # レンダリング自体の予期しない失敗も検証エラーとして返す
        return JSONResponse(
            content={"ok": False, "errors": {"_template": f"生成に失敗しました: {exc}"}},
            status_code=200,
        )

    ttl = build_ttl(tpl.name, txt)
    return JSONResponse(content={"ok": True, "txt": txt, "ttl": ttl}, status_code=200)
