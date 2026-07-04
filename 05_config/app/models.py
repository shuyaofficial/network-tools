"""コンフィグ管理アプリ — データモデル定義。"""

from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

# ホスト名/IPv4/IPv6を緩く許可する正規表現。シェル特殊文字は一切許可しない。
HOST_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,253}$")


def validate_host(value: str) -> str:
    """ホスト文字列をサーバ側で厳密に検証する。"""
    if not HOST_PATTERN.match(value):
        raise ValueError(
            "ホストは英数字・ドット・コロン・ハイフン・アンダースコアのみ、253文字以内で指定してください"
        )
    return value


class DeviceCreate(BaseModel):
    """デバイス作成/更新リクエスト。password はあれば保存し、無ければ既存を維持。"""

    name: str = Field(min_length=1, max_length=100)
    host: str
    port: int = Field(default=22, ge=1, le=65535)
    device_type: str = Field(default="cisco_ios", max_length=50)
    username: str = Field(default="", max_length=100)
    password: Optional[str] = None
    secret: Optional[str] = None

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


class DeviceOut(BaseModel):
    """デバイス出力。パスワードは絶対に含めない。"""

    id: int
    name: str
    host: str
    port: int
    device_type: str
    username: str
    has_password: bool = False
    snapshot_count: int = 0


class SnapshotImportIn(BaseModel):
    """手動投入（ファイル持ち込み）リクエスト。"""

    device_id: int
    content: str = Field(min_length=1)


class SnapshotListItem(BaseModel):
    """スナップショット一覧の1件。"""

    id: int
    ts: str
    line_count: int
    diff_lines: Optional[int] = None  # 直前版との差分行数（増減の絶対値合計）


class SnapshotContentOut(BaseModel):
    """スナップショット本文。"""

    id: int
    device_id: int
    ts: str
    content: str
    line_count: int


class FetchResult(BaseModel):
    """取得実行結果。"""

    snapshot_id: int
    line_count: int


class DiffLinePair(BaseModel):
    """side-by-side 表示用の行ペア。"""

    tag: Literal["equal", "replace", "delete", "insert"]
    left_no: Optional[int] = None
    left_text: Optional[str] = None
    right_no: Optional[int] = None
    right_text: Optional[str] = None


class DiffResponse(BaseModel):
    """差分レスポンス。"""

    unified: str
    pairs: list[DiffLinePair]


class SearchHit(BaseModel):
    """全文検索のヒット1件。"""

    snapshot_id: int
    device_id: int
    device_name: str
    ts: str
    snippet: str
