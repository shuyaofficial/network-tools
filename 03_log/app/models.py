"""Pydantic モデル定義。"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

Phase = Literal["before", "after"]
RunStatus = Literal["running", "done", "partial", "failed"]
ItemStatus = Literal["ok", "fail"]


class DeviceCreate(BaseModel):
    """デバイス作成/更新リクエスト。password はあれば保存し、無ければ既存を維持。"""

    name: str
    host: str
    port: int = 22
    device_type: str = "cisco_ios"
    username: str = ""
    password: Optional[str] = None
    secret: Optional[str] = None


class DeviceOut(BaseModel):
    """デバイス出力。パスワードは絶対に含めない。"""

    id: int
    name: str
    host: str
    port: int
    device_type: str
    username: str
    has_password: bool = False


class CommandSetCreate(BaseModel):
    """コマンドセット作成リクエスト。"""

    name: str
    commands: list[str] = Field(default_factory=list)


class CommandSetOut(BaseModel):
    """コマンドセット出力。"""

    id: int
    name: str
    commands: list[str]


class CollectRequest(BaseModel):
    """ログ収集リクエスト。"""

    case_name: str
    work_name: str
    phase: Phase
    device_ids: list[int]
    command_set_id: int


class CollectResponse(BaseModel):
    """ログ収集受付レスポンス。"""

    run_id: int


class RunItemOut(BaseModel):
    """1デバイス分の実行結果。"""

    id: int
    device_id: int
    device_name: str
    status: ItemStatus
    error: Optional[str] = None
    log_path: Optional[str] = None


class RunOut(BaseModel):
    """1回の収集実行サマリ。"""

    id: int
    case_name: str
    work_name: str
    phase: Phase
    started_at: str
    status: RunStatus


class RunDetailOut(RunOut):
    """実行詳細（items込み）。"""

    items: list[RunItemOut] = Field(default_factory=list)


class SearchHit(BaseModel):
    """全ログ検索のヒット1件。"""

    path: str
    line_no: int
    line: str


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
