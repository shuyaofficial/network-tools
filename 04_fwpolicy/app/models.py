"""FWポリシーのデータモデルと入力バリデーション。

src/dst は単一CIDR（例 10.0.0.0/8、ホストは /32）または "any"。
入力は ipaddress.ip_network(strict=False) で正規化して保存する。
port は "80" / "8000-8080" / "any"。icmp・any プロトコルでは "any" 固定。
"""

from __future__ import annotations

import ipaddress
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Action = Literal["permit", "deny"]
Proto = Literal["tcp", "udp", "icmp", "any"]

MAX_PORT = 65535
_PORT_SINGLE = re.compile(r"^\d{1,5}$")
_PORT_RANGE = re.compile(r"^(\d{1,5})-(\d{1,5})$")


def normalize_addr(value: str) -> str:
    """src/dst を正規化する。"any" はそのまま、それ以外は CIDR に正規化。

    ipaddress.ip_network(strict=False) でホストビットを丸めた正規表記を返す。
    不正な入力は ValueError を送出。
    """
    v = (value or "").strip()
    if v.lower() == "any":
        return "any"
    try:
        net = ipaddress.ip_network(v, strict=False)
    except ValueError as exc:
        raise ValueError(f"不正なCIDR/アドレス: {value!r}") from exc
    if net.version != 4:
        raise ValueError(f"IPv4のみ対応しています: {value!r}")
    return str(net)


def normalize_port(value: str, proto: str) -> str:
    """port を正規化する。icmp / any プロトコルでは "any" 固定。

    "80" → "80"、"8000-8080" → "8000-8080"、"any" → "any"。
    範囲は lo <= hi かつ 0..65535。不正なら ValueError。
    """
    if proto in ("icmp", "any"):
        return "any"
    v = (value or "").strip()
    if v == "" or v.lower() == "any":
        return "any"
    if _PORT_SINGLE.match(v):
        n = int(v)
        if not (0 <= n <= MAX_PORT):
            raise ValueError(f"ポート範囲外(0-65535): {value!r}")
        return str(n)
    m = _PORT_RANGE.match(v)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        if not (0 <= lo <= MAX_PORT and 0 <= hi <= MAX_PORT):
            raise ValueError(f"ポート範囲外(0-65535): {value!r}")
        if lo > hi:
            raise ValueError(f"ポート範囲の下限が上限を超えています: {value!r}")
        return f"{lo}-{hi}"
    raise ValueError(f"不正なポート指定: {value!r}")


class RuleIn(BaseModel):
    """ルール作成・更新の入力DTO。全フィールドをサーバ側で正規化・検証する。"""

    name: str = Field(default="", max_length=120)
    src: str = Field(default="any", max_length=64)
    dst: str = Field(default="any", max_length=64)
    proto: Proto = "any"
    port: str = Field(default="any", max_length=24)
    action: Action = "permit"
    enabled: bool = True
    comment: str = Field(default="", max_length=300)

    @field_validator("name", "comment")
    @classmethod
    def _strip_text(cls, v: str) -> str:
        return (v or "").strip()

    @model_validator(mode="after")
    def _normalize(self) -> "RuleIn":
        # ipaddress で正規化（不正入力はここで ValueError）
        object.__setattr__(self, "src", normalize_addr(self.src))
        object.__setattr__(self, "dst", normalize_addr(self.dst))
        object.__setattr__(self, "port", normalize_port(self.port, self.proto))
        return self


class Rule(BaseModel):
    """永続化・API返却で使うルール。seq は 10,20,30... で採番。"""

    id: int
    seq: int
    name: str = ""
    src: str = "any"
    dst: str = "any"
    proto: Proto = "any"
    port: str = "any"
    action: Action = "permit"
    enabled: bool = True
    comment: str = ""


class ReorderIn(BaseModel):
    """並び替え入力。ordered_ids の順に seq を 10,20,... で振り直す。"""

    ordered_ids: list[int] = Field(default_factory=list)


class MatchIn(BaseModel):
    """パケットマッチ検索の入力。単一IP・単一ポート。"""

    src_ip: str = Field(max_length=64)
    dst_ip: str = Field(max_length=64)
    proto: Literal["tcp", "udp", "icmp"] = "tcp"
    port: str = Field(default="any", max_length=12)

    @field_validator("src_ip", "dst_ip")
    @classmethod
    def _valid_ip(cls, v: str) -> str:
        s = (v or "").strip()
        try:
            addr = ipaddress.ip_address(s)
        except ValueError as exc:
            raise ValueError(f"不正なIPアドレス: {v!r}") from exc
        if addr.version != 4:
            raise ValueError(f"IPv4のみ対応しています: {v!r}")
        return str(addr)

    @model_validator(mode="after")
    def _norm_port(self) -> "MatchIn":
        if self.proto == "icmp":
            object.__setattr__(self, "port", "any")
            return self
        v = (self.port or "").strip()
        if v == "" or v.lower() == "any":
            object.__setattr__(self, "port", "any")
            return self
        if not _PORT_SINGLE.match(v):
            raise ValueError(f"不正なポート: {self.port!r}")
        n = int(v)
        if not (0 <= n <= MAX_PORT):
            raise ValueError(f"ポート範囲外(0-65535): {self.port!r}")
        object.__setattr__(self, "port", str(n))
        return self
