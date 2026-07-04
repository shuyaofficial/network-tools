"""Pydantic モデルと入力バリデーション。"""
from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

# 先頭の "-" を禁止（ssh 等の argv でオプションと解釈されるのを防ぐ）
HOST_RE = re.compile(r"^[A-Za-z0-9._:][A-Za-z0-9._:-]{0,252}$")
USER_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
SERIAL_RE = re.compile(r"^/dev/(cu|tty)\.[A-Za-z0-9._-]+$")
BAUD_CHOICES = frozenset(
    {300, 1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600}
)

SessionType = Literal["local", "ssh", "telnet", "serial"]


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    type: SessionType
    host: Optional[str] = None
    port: Optional[int] = Field(default=None, ge=1, le=65535)
    username: Optional[str] = None
    serial_device: Optional[str] = None
    baud: int = 9600
    log_enabled: bool = True
    log_input: bool = False

    @field_validator("host")
    @classmethod
    def _host(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not HOST_RE.match(v):
            raise ValueError("ホスト名に使用できない文字が含まれています")
        return v

    @field_validator("username")
    @classmethod
    def _user(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v != "" and not USER_RE.match(v):
            raise ValueError("ユーザー名に使用できない文字が含まれています")
        return v or None

    @field_validator("serial_device")
    @classmethod
    def _serial(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v != "" and not SERIAL_RE.match(v):
            raise ValueError("シリアルデバイスは /dev/cu.* 形式で指定してください")
        return v or None

    @field_validator("baud")
    @classmethod
    def _baud(cls, v: int) -> int:
        if v not in BAUD_CHOICES:
            raise ValueError("サポートされていないボーレートです")
        return v

    @model_validator(mode="after")
    def _required_by_type(self) -> "ProfileIn":
        if self.type in ("ssh", "telnet") and not self.host:
            raise ValueError("接続先ホストは必須です")
        if self.type == "serial" and not self.serial_device:
            raise ValueError("シリアルデバイスは必須です")
        return self


class Profile(ProfileIn):
    id: str


class SnippetIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    lines: list[str] = Field(min_length=1, max_length=500)
    mode: Literal["delay", "prompt"] = "delay"
    delay_ms: int = Field(default=500, ge=0, le=60000)
    prompt_regex: str = r"[\r\n][^\r\n]*[>#]\s*$"
    timeout_s: int = Field(default=15, ge=1, le=120)

    @field_validator("lines")
    @classmethod
    def _lines(cls, v: list[str]) -> list[str]:
        for line in v:
            if len(line) > 1000:
                raise ValueError("1行は1000文字以内にしてください")
        return v

    @field_validator("prompt_regex")
    @classmethod
    def _regex(cls, v: str) -> str:
        try:
            re.compile(v)
        except re.error as e:
            raise ValueError(f"正規表現が不正です: {e}") from e
        return v


class Snippet(SnippetIn):
    id: str
