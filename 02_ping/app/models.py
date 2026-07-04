"""Ping実行・確認アプリ — データモデル定義。"""

from __future__ import annotations

import re
import uuid

from pydantic import BaseModel, Field, field_validator

# ホスト名/IPv4/IPv6を緩く許可する正規表現。シェル特殊文字は一切許可しない。
HOST_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,253}$")

MIN_INTERVAL = 0.2
MAX_INTERVAL = 10.0
DEFAULT_INTERVAL = 1.0

MIN_ONESHOT_COUNT = 1
MAX_ONESHOT_COUNT = 20


def validate_host(value: str) -> str:
    """ホスト文字列をサーバ側で厳密に検証する。"""
    if not HOST_PATTERN.match(value):
        raise ValueError(
            "ホストは英数字・ドット・コロン・ハイフン・アンダースコアのみ、253文字以内で指定してください"
        )
    return value


class TargetIn(BaseModel):
    """ターゲット作成/更新リクエスト。"""

    name: str = Field(min_length=1, max_length=100)
    host: str
    group: str = Field(default="", max_length=50)
    interval: float = Field(default=DEFAULT_INTERVAL, ge=MIN_INTERVAL, le=MAX_INTERVAL)

    @field_validator("host")
    @classmethod
    def _validate_host(cls, v: str) -> str:
        return validate_host(v)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("名前を入力してください")
        return v


class Target(BaseModel):
    """永続化されるターゲット定義。"""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    name: str
    host: str
    group: str = ""
    interval: float = DEFAULT_INTERVAL


class OneshotIn(BaseModel):
    """ワンショットping実行リクエスト。"""

    host: str
    count: int = Field(default=4, ge=1, le=100)

    @field_validator("host")
    @classmethod
    def _validate_host(cls, v: str) -> str:
        return validate_host(v)

    @field_validator("count")
    @classmethod
    def _clamp_count(cls, v: int) -> int:
        return max(MIN_ONESHOT_COUNT, min(MAX_ONESHOT_COUNT, v))


class OneshotResult(BaseModel):
    """ワンショットping結果統計。"""

    sent: int
    recv: int
    loss_pct: float
    min: float | None = None
    avg: float | None = None
    max: float | None = None
