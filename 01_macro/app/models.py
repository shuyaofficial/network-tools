"""Pydantic モデル定義。"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

VarType = Literal["ip", "cidr", "int", "vlan", "asn", "str", "choice", "list"]
TokenType = Literal["ip", "wildcard", "vlan", "asn", "int", "word", "rest"]


class LineToken(BaseModel):
    """list型の各行を構成するトークンの検証仕様。

    "rest" は残り全トークンを1つにまとめる（VLAN名など空白を含む値用）。
    """

    name: str
    type: TokenType
    required: bool = True


class ListItemSpec(BaseModel):
    """list型の1行に対するトークン列の検証仕様。"""

    tokens: list[LineToken]


class TemplateVar(BaseModel):
    """テンプレートの1変数のスキーマ。"""

    name: str
    label: str
    type: VarType
    required: bool = False
    placeholder: Optional[str] = None
    default: Optional[Any] = None
    min: Optional[int] = None
    max: Optional[int] = None
    choices: Optional[list[str]] = None
    item: Optional[ListItemSpec] = None


class TemplateSummary(BaseModel):
    """一覧表示用のテンプレート概要。"""

    id: str
    name: str
    category: str
    description: str


class TemplateDetail(TemplateSummary):
    """変数スキーマを含むテンプレート全体。"""

    vars: list[TemplateVar]
    body: str


class RenderRequest(BaseModel):
    """レンダリング要求ボディ。"""

    template_id: str
    vars: dict[str, Any] = Field(default_factory=dict)


class RenderSuccess(BaseModel):
    """レンダリング成功レスポンス。"""

    ok: Literal[True] = True
    txt: str
    ttl: str


class RenderFailure(BaseModel):
    """検証エラーレスポンス。"""

    ok: Literal[False] = False
    errors: dict[str, str]
