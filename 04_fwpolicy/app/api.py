"""FWポリシー管理 API ルータ。router prefix は main 側で "/api"。

CSV インポートは行数上限(5000) とフィールド検証を課し、エラーがあれば
全体を拒否して行番号つきエラーを返す（部分適用しない）。
"""

from __future__ import annotations

import csv
import io

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import ValidationError

from app import store
from app.models import MatchIn, ReorderIn, Rule, RuleIn
from app.services import analyzer, generator

router = APIRouter()

MAX_IMPORT_ROWS = 5000
CSV_HEADER = ["seq", "name", "src", "dst", "proto", "port", "action", "enabled", "comment"]


# ---------------------------------------------------------------------------
# ルール CRUD
# ---------------------------------------------------------------------------

@router.get("/rules")
def get_rules() -> list[Rule]:
    return store.list_rules()


@router.post("/rules")
def post_rule(data: RuleIn) -> Rule:
    return store.create_rule(data)


@router.put("/rules/{rule_id}")
def put_rule(rule_id: int, data: RuleIn) -> Rule:
    updated = store.update_rule(rule_id, data)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"ルール #{rule_id} が見つかりません")
    return updated


@router.delete("/rules/{rule_id}")
def del_rule(rule_id: int) -> dict:
    ok = store.delete_rule(rule_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"ルール #{rule_id} が見つかりません")
    return {"deleted": rule_id}


@router.post("/rules/reorder")
def reorder(data: ReorderIn) -> list[Rule]:
    return store.reorder_rules(data.ordered_ids)


# ---------------------------------------------------------------------------
# 解析・マッチ
# ---------------------------------------------------------------------------

@router.get("/analysis")
def analysis() -> dict:
    rules = store.list_rules()
    findings = analyzer.analyze(rules)
    counts = {"err": 0, "warn": 0, "info": 0}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    return {"findings": findings, "counts": counts, "total": len(findings)}


@router.post("/match")
def match(data: MatchIn) -> dict:
    rules = store.list_rules()
    return analyzer.match_packet(
        rules, data.src_ip, data.dst_ip, data.proto, data.port
    )


# ---------------------------------------------------------------------------
# エクスポート / インポート
# ---------------------------------------------------------------------------

@router.get("/export.csv")
def export_csv() -> PlainTextResponse:
    rules = store.list_rules()
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    for r in rules:
        writer.writerow([
            r.seq, r.name, r.src, r.dst, r.proto, r.port,
            r.action, 1 if r.enabled else 0, r.comment,
        ])
    return PlainTextResponse(
        buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=fwpolicy.csv"},
    )


def _first_validation_msg(exc: ValidationError) -> str:
    """pydantic ValidationError から最初の人間可読なメッセージを取り出す。"""
    for err in exc.errors():
        msg = err.get("msg", "")
        # "Value error, <本文>" の形式なら本文だけ返す
        if msg.startswith("Value error, "):
            return msg[len("Value error, "):]
        if msg:
            return msg
    return "入力が不正です"


def _parse_bool(value: str) -> bool:
    v = (value or "").strip().lower()
    if v in ("1", "true", "yes", "y", "on"):
        return True
    if v in ("0", "false", "no", "n", "off", ""):
        return False
    raise ValueError(f"enabled は 0/1 で指定してください: {value!r}")


@router.post("/import")
async def import_csv(request: Request) -> dict:
    """text/csv ボディを検証→全置換。エラー行があれば全体を拒否。"""
    raw = (await request.body()).decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(raw))
    try:
        rows = list(reader)
    except csv.Error as exc:
        raise HTTPException(status_code=400, detail=f"CSV解析エラー: {exc}")

    if not rows:
        raise HTTPException(status_code=400, detail="CSVが空です")

    header = [c.strip() for c in rows[0]]
    if header != CSV_HEADER:
        raise HTTPException(
            status_code=400,
            detail=f"ヘッダーが不正です。期待: {','.join(CSV_HEADER)}",
        )

    data_rows = rows[1:]
    if len(data_rows) > MAX_IMPORT_ROWS:
        raise HTTPException(
            status_code=400,
            detail=f"行数が上限({MAX_IMPORT_ROWS})を超えています: {len(data_rows)}行",
        )

    parsed: list[RuleIn] = []
    errors: list[str] = []
    for idx, row in enumerate(data_rows):
        line_no = idx + 2  # ヘッダー行を1行目としたときの実行番号
        if len(row) != len(CSV_HEADER):
            errors.append(f"{line_no}行目: 列数が {len(CSV_HEADER)} と一致しません（{len(row)}列）")
            continue
        # seq 列(row[0]) は取り込み時に無視し、順序で採番し直す
        _, name, src, dst, proto, port, action, enabled, comment = row
        try:
            item = RuleIn(
                name=name,
                src=src,
                dst=dst,
                proto=proto.strip().lower(),
                port=port,
                action=action.strip().lower(),
                enabled=_parse_bool(enabled),
                comment=comment,
            )
            parsed.append(item)
        except ValidationError as exc:
            errors.append(f"{line_no}行目: {_first_validation_msg(exc)}")
        except ValueError as exc:
            errors.append(f"{line_no}行目: {exc}")

    if errors:
        raise HTTPException(
            status_code=400,
            detail="インポートを中止しました:\n" + "\n".join(errors[:50]),
        )

    result = store.replace_all(parsed)
    return {"imported": len(result)}


# ---------------------------------------------------------------------------
# ベンダー構文生成
# ---------------------------------------------------------------------------

@router.get("/generate")
def generate_config(vendor: str = Query(...)) -> PlainTextResponse:
    v = vendor.strip().lower()
    if v not in ("asa", "fortigate"):
        raise HTTPException(status_code=400, detail="vendor は asa / fortigate のいずれか")
    rules = store.list_rules()
    text = generator.generate(v, rules)
    return PlainTextResponse(text, media_type="text/plain")
