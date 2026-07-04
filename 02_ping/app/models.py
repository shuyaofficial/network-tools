"""Ping実行・確認アプリ — データモデル定義。"""

from __future__ import annotations

import re
import uuid

from pydantic import BaseModel, Field, field_validator

# ホスト名/IPv4/IPv6を緩く許可する正規表現。シェル特殊文字は一切許可しない。
HOST_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,253}$")

# 送信元IPはIPv4厳密形式のみ許可する（-S に渡す値。シェル特殊文字は一切許可しない）。
IPV4_PATTERN = re.compile(
    r"^(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(\.(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}$"
)

MIN_INTERVAL = 0.2
MAX_INTERVAL = 10.0
DEFAULT_INTERVAL = 1.0

MIN_ONESHOT_COUNT = 1
MAX_ONESHOT_COUNT = 20

MIN_PACKET_SIZE = 1
MAX_PACKET_SIZE = 65500


def validate_host(value: str) -> str:
    """ホスト文字列をサーバ側で厳密に検証する。"""
    if not HOST_PATTERN.match(value):
        raise ValueError(
            "ホストは英数字・ドット・コロン・ハイフン・アンダースコアのみ、253文字以内で指定してください"
        )
    return value


def validate_src_ip(value: str | None) -> str | None:
    """送信元IP文字列をIPv4厳密形式で検証する（Noneは許可）。"""
    if value is None or value == "":
        return None
    if not IPV4_PATTERN.match(value):
        raise ValueError("送信元IPはIPv4形式（例: 192.168.1.10）で指定してください")
    return value


class TargetIn(BaseModel):
    """ターゲット作成/更新リクエスト。"""

    name: str = Field(min_length=1, max_length=100)
    host: str
    group: str = Field(default="", max_length=50)
    interval: float = Field(default=DEFAULT_INTERVAL, ge=MIN_INTERVAL, le=MAX_INTERVAL)
    src_ip: str | None = Field(default=None)
    size: int | None = Field(default=None, ge=MIN_PACKET_SIZE, le=MAX_PACKET_SIZE)

    @field_validator("host")
    @classmethod
    def _validate_host(cls, v: str) -> str:
        return validate_host(v)

    @field_validator("src_ip")
    @classmethod
    def _validate_src_ip(cls, v: str | None) -> str | None:
        return validate_src_ip(v)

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
    src_ip: str | None = None
    size: int | None = None


class TestSessionIn(BaseModel):
    """障害試験モード開始リクエスト。"""

    target_ids: list[str] = Field(min_length=1)


class SessionStopIn(BaseModel):
    """障害試験モード停止リクエスト。"""

    with_traceroute: bool = True


class BulkIn(BaseModel):
    """選択一括操作（開始/停止）リクエスト。"""

    target_ids: list[str] = Field(min_length=1)


class TracerouteIn(BaseModel):
    """traceroute単体実行リクエスト。"""

    host: str

    @field_validator("host")
    @classmethod
    def _validate_host(cls, v: str) -> str:
        return validate_host(v)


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
