"""障害試験レポートの生成・一覧・読み取り。"""

from __future__ import annotations

import re
import time
from datetime import datetime

from app.models import Target
from app.services.pinger import PingMonitor
from app.store import REPORTS_DIR, ensure_reports_dir

REPORT_NAME_PATTERN = re.compile(r"試験_\d{8}-\d{6}\.txt")


def _fmt_ts(ts: float | None) -> str:
    if ts is None:
        return "--"
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def _target_label(t: Target) -> str:
    label = f"{t.name}({t.host})"
    extras = []
    if t.src_ip:
        extras.append(f"src={t.src_ip}")
    if t.size is not None:
        extras.append(f"size={t.size}")
    if extras:
        label += f"[{', '.join(extras)}]"
    return label


def _build_outage_section(targets: list[Target], monitor: PingMonitor) -> str:
    lines = ["【1】通信断サマリー"]
    for t in targets:
        lines.append(f" {_target_label(t)}")
        outages = monitor.get_outages(t.id)
        if not outages:
            lines.append("  断なし")
            continue
        total_duration = 0.0
        has_unresolved = False
        for ev in outages:
            start_str = _fmt_ts(ev.start_ts)
            if ev.end_ts is None:
                lines.append(f"  開始 {start_str} / 復旧 -- / 継続中(試験終了時点)")
                has_unresolved = True
            else:
                end_str = _fmt_ts(ev.end_ts)
                dur = ev.duration_sec or 0.0
                total_duration += dur
                lines.append(f"  開始 {start_str} / 復旧 {end_str} / 継続 {dur}秒")
        suffix = "（未復旧区間を除く）" if has_unresolved else ""
        lines.append(f"  合計断時間: {round(total_duration, 1)}秒{suffix}")
    return "\n".join(lines)


def _build_stats_section(targets: list[Target], monitor: PingMonitor) -> str:
    lines = ["【2】応答時間統計"]
    for t in targets:
        stats = monitor.full_stats(t.id)
        lines.append(f" {_target_label(t)}")
        lines.append(
            f"  送信 {stats['sent']} / 成功 {stats['recv']} / 失敗 {stats['fail']} / "
            f"ロス率 {stats['loss_pct']}% / Min {stats['min']} / Avg {stats['avg']} / Max {stats['max']} (ms)"
        )
    return "\n".join(lines)


def _build_traceroute_section(
    targets: list[Target], traceroutes: dict[str, str] | None
) -> str:
    lines = ["【3】Traceroute結果"]
    if traceroutes is None:
        lines.append(" 実施せず")
        return "\n".join(lines)
    seen_hosts: set[str] = set()
    for t in targets:
        if t.host in seen_hosts:
            continue
        seen_hosts.add(t.host)
        lines.append(f" {t.host}:")
        output = traceroutes.get(t.host, "（結果なし）")
        for line in output.splitlines() or [""]:
            lines.append(f"  {line}")
    return "\n".join(lines)


def build_and_save(
    session,
    targets: list[Target],
    monitor: PingMonitor,
    traceroutes: dict[str, str] | None,
) -> str:
    """レポート本文を生成し data/reports/ に保存してファイル名を返す。"""
    ensure_reports_dir()

    started_at = session.started_at
    ended_at = session.ended_at or time.time()
    started_str = _fmt_ts(started_at)
    ended_str = _fmt_ts(ended_at)
    target_labels = ", ".join(_target_label(t) for t in targets)

    header = (
        "============================================\n"
        " 障害試験レポート\n"
        f" 試験開始: {started_str} / 終了: {ended_str}\n"
        f" 対象: {target_labels}\n"
        "============================================"
    )

    body = "\n\n".join(
        [
            header,
            _build_outage_section(targets, monitor),
            _build_stats_section(targets, monitor),
            _build_traceroute_section(targets, traceroutes),
        ]
    )

    file_ts = datetime.fromtimestamp(started_at).strftime("%Y%m%d-%H%M%S")
    name = f"試験_{file_ts}.txt"
    path = REPORTS_DIR / name
    path.write_text(body + "\n", encoding="utf-8")
    return name


def list_reports() -> list[dict]:
    """data/reports/ 配下のレポート一覧をmtime降順で返す。"""
    ensure_reports_dir()
    items = []
    for path in REPORTS_DIR.iterdir():
        if not path.is_file():
            continue
        if not REPORT_NAME_PATTERN.fullmatch(path.name):
            continue
        st = path.stat()
        items.append({"name": path.name, "size": st.st_size, "mtime": st.st_mtime})
    items.sort(key=lambda item: item["mtime"], reverse=True)
    return items


def read_report(name: str) -> str | None:
    """レポート本文を読む。名前が許可パターンに一致し実在する場合のみ返す。"""
    if not REPORT_NAME_PATTERN.fullmatch(name):
        return None
    path = REPORTS_DIR / name
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8")
