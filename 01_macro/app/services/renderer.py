"""テンプレート変数のバリデーションと IOS コマンド / TeraTerm マクロ生成。"""
from __future__ import annotations

import ipaddress
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from jinja2.sandbox import SandboxedEnvironment
from jinja2 import StrictUndefined

from app.models import TemplateDetail, TemplateVar

_TEMPLATES_PATH = Path(__file__).resolve().parent.parent / "templates_data.json"

_ASN_MIN = 1
_ASN_MAX = 4294967295
_VLAN_MIN = 1
_VLAN_MAX = 4094

_env = SandboxedEnvironment(undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)


class TemplateNotFoundError(Exception):
    """指定されたテンプレートIDが存在しない場合。"""


def load_templates() -> list[TemplateDetail]:
    """templates_data.json を読み込み TemplateDetail のリストを返す。"""
    raw = json.loads(_TEMPLATES_PATH.read_text(encoding="utf-8"))
    return [TemplateDetail(**item) for item in raw]


def get_template(template_id: str) -> TemplateDetail:
    """IDでテンプレートを1件取得する。無ければ TemplateNotFoundError。"""
    for tpl in load_templates():
        if tpl.id == template_id:
            return tpl
    raise TemplateNotFoundError(template_id)


def _validate_ip(value: Any, label: str) -> tuple[str | None, str | None]:
    try:
        ipaddress.ip_address(str(value).strip())
        return str(value).strip(), None
    except ValueError:
        return None, f"{label}: 有効なIPアドレスではありません"


def _validate_cidr(value: Any, label: str) -> tuple[str | None, str | None]:
    try:
        ipaddress.ip_network(str(value).strip(), strict=False)
        return str(value).strip(), None
    except ValueError:
        return None, f"{label}: 有効なCIDR表記ではありません（例: 10.0.0.0/24）"


def _validate_int_range(value: Any, label: str, lo: int, hi: int) -> tuple[int | None, str | None]:
    try:
        n = int(str(value).strip())
    except (ValueError, TypeError):
        return None, f"{label}: 整数を入力してください"
    if n < lo or n > hi:
        return None, f"{label}: {lo}〜{hi} の範囲で入力してください"
    return n, None


def _validate_int(value: Any, var: TemplateVar) -> tuple[int | None, str | None]:
    lo = var.min if var.min is not None else -(2**31)
    hi = var.max if var.max is not None else 2**31 - 1
    return _validate_int_range(value, var.label, lo, hi)


def _validate_vlan(value: Any, label: str) -> tuple[int | None, str | None]:
    return _validate_int_range(value, label, _VLAN_MIN, _VLAN_MAX)


def _validate_asn(value: Any, label: str) -> tuple[int | None, str | None]:
    return _validate_int_range(value, label, _ASN_MIN, _ASN_MAX)


def _validate_str(value: Any, var: TemplateVar) -> tuple[str | None, str | None]:
    s = str(value).strip()
    if var.required and not s:
        return None, f"{var.label}: 入力してください"
    return s, None


def _validate_choice(value: Any, var: TemplateVar) -> tuple[str | None, str | None]:
    s = str(value).strip()
    choices = var.choices or []
    if s not in choices:
        return None, f"{var.label}: {', '.join(choices)} のいずれかを選択してください"
    return s, None


def _validate_token(tok_type: str, value: str, label: str) -> str | None:
    """1トークンを型に応じて検証する。エラーメッセージ（日本語）or None。"""
    if tok_type in ("ip", "wildcard"):
        _, err = _validate_ip(value, label)
        return err
    if tok_type == "vlan":
        _, err = _validate_vlan(value, label)
        return err
    if tok_type == "asn":
        _, err = _validate_asn(value, label)
        return err
    if tok_type == "int":
        _, err = _validate_int_range(value, label, 0, 2**32 - 1)
        return err
    return None  # word / rest は文字列としてそのまま許容


def _validate_line(spec, line: str, line_no: int, label: str) -> str | None:
    """list の1行を item スキーマ（トークン列）に照らして検証する。

    テンプレート本文が `line.split()` で位置参照するため、ここでトークン数と各型を
    保証しておくことで、レンダリング時の IndexError（=500）や不完全コマンド投入を防ぐ。
    """
    parts = line.split()
    fixed = [t for t in spec.tokens if t.type != "rest"]
    has_rest = any(t.type == "rest" for t in spec.tokens)
    required_fixed = sum(1 for t in fixed if t.required)

    if len(parts) < required_fixed:
        names = " / ".join(t.name for t in fixed)
        return f"{label} {line_no}行目: 「{names}」が必要です（例: {line}）"
    if not has_rest and len(parts) > len(fixed):
        return f"{label} {line_no}行目: 項目が多すぎます（{len(fixed)}個まで）"

    for i, tok in enumerate(fixed):
        if i >= len(parts):
            if tok.required:
                return f"{label} {line_no}行目: 「{tok.name}」が不足しています"
            continue
        err = _validate_token(tok.type, parts[i], f"{label} {line_no}行目・{tok.name}")
        if err:
            return err
    return None


def _validate_list(value: Any, var: TemplateVar) -> tuple[list[str] | None, str | None]:
    if isinstance(value, list):
        lines = [str(v).strip() for v in value]
    else:
        lines = str(value or "").splitlines()
    lines = [line.strip() for line in lines if line.strip()]
    if var.required and not lines:
        return None, f"{var.label}: 1行以上入力してください"
    if var.item is not None:
        for idx, line in enumerate(lines, start=1):
            err = _validate_line(var.item, line, idx, var.label)
            if err:
                return None, err
    return lines, None


def validate_vars(tpl: TemplateDetail, raw_vars: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """テンプレートのvarsスキーマに従い値を検証・正規化する。

    戻り値は (正規化済みの値dict, エラーdict)。エラーがあれば値は使用しないこと。
    """
    values: dict[str, Any] = {}
    errors: dict[str, str] = {}

    for var in tpl.vars:
        raw = raw_vars.get(var.name, var.default)
        is_empty = raw is None or (isinstance(raw, str) and raw.strip() == "")

        if is_empty:
            if var.required:
                errors[var.name] = f"{var.label}: 必須項目です"
            else:
                values[var.name] = [] if var.type == "list" else ""
            continue

        if var.type == "ip":
            val, err = _validate_ip(raw, var.label)
        elif var.type == "cidr":
            val, err = _validate_cidr(raw, var.label)
        elif var.type == "int":
            val, err = _validate_int(raw, var)
        elif var.type == "vlan":
            val, err = _validate_vlan(raw, var.label)
        elif var.type == "asn":
            val, err = _validate_asn(raw, var.label)
        elif var.type == "choice":
            val, err = _validate_choice(raw, var)
        elif var.type == "list":
            val, err = _validate_list(raw, var)
        else:  # str
            val, err = _validate_str(raw, var)

        if err:
            errors[var.name] = err
        else:
            values[var.name] = val

    return values, errors


def render_body(tpl: TemplateDetail, values: dict[str, Any]) -> str:
    """Jinja2 SandboxedEnvironment でテンプレート本文をレンダリングする。"""
    template = _env.from_string(tpl.body)
    return template.render(**values)


def _ttl_quote(line: str) -> str:
    """TTL文字列リテラルとして安全な形式にする。

    行内にシングルクォートが含まれる場合はダブルクォート文字列を使う。
    両方含まれる場合はダブルクォートを優先しつつダブルクォート自体をエスケープ抜きで
    避けるため、二重引用符文字列内の `"` は `#34` の連結に切り替える。
    """
    if "'" not in line:
        return f"'{line}'"
    if '"' not in line:
        return f'"{line}"'
    # 両方含む場合: ダブルクォートの箇所だけ文字コード連結で分離する
    parts = line.split('"')
    quoted_parts = [f'"{p}"' for p in parts]
    return " #34 ".join(quoted_parts)


def build_ttl(tpl_name: str, txt: str) -> str:
    """レンダリング済みテキストから TeraTerm マクロ (.ttl) を生成する。"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        f"; 生成日時: {now}",
        f"; テンプレート: {tpl_name}",
        "",
    ]
    for raw_line in txt.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        lines.append(f"sendln {_ttl_quote(line)}")
        # enable後は '#'、ログイン直後の非特権は '>' を待つ（両対応）
        lines.append("wait '#' '>'")
    lines.append("")
    return "\n".join(lines)
