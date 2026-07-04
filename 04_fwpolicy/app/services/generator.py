"""ベンダー構文生成（Cisco ASA / FortiGate）。

同じ入力に対し常に同じ出力を返す（決定的）。src/dst は単一CIDR または "any"。
port は "80" / "8000-8080" / "any"。
"""

from __future__ import annotations

import ipaddress
from typing import Iterable

from app.models import Rule

ACL_NAME = "ACL_MAIN"


# ---------------------------------------------------------------------------
# 共通ヘルパ
# ---------------------------------------------------------------------------

def _net(value: str) -> ipaddress.IPv4Network:
    return ipaddress.ip_network(value, strict=False)


def _is_host(value: str) -> bool:
    return value != "any" and _net(value).prefixlen == 32


def _port_bounds(port: str) -> tuple[int, int] | None:
    """port を (lo, hi) に。"any" は None。"""
    if port == "any":
        return None
    if "-" in port:
        lo, hi = port.split("-", 1)
        return int(lo), int(hi)
    n = int(port)
    return n, n


def _line_safe(text: str) -> str:
    """改行・制御文字を除去（生成物への行注入を防ぐ。ASA remark 等の自由文用）。"""
    return "".join(ch for ch in text if ch >= " " and ch != "\x7f").strip()


def _forti_str(text: str) -> str:
    """FortiGate のダブルクォート文字列に安全に埋める（" と改行・制御文字を除去）。"""
    return _line_safe(text).replace('"', "")


# ---------------------------------------------------------------------------
# Cisco ASA
# ---------------------------------------------------------------------------

def _asa_addr(value: str) -> str:
    if value == "any":
        return "any"
    net = _net(value)
    if net.prefixlen == 32:
        return f"host {net.network_address}"
    return f"{net.network_address} {net.netmask}"


def _asa_port(port: str) -> str:
    bounds = _port_bounds(port)
    if bounds is None:
        return ""
    lo, hi = bounds
    if lo == hi:
        return f" eq {lo}"
    return f" range {lo} {hi}"


def _asa_proto(proto: str) -> str:
    # any は ip として扱う（全プロトコル）
    return "ip" if proto == "any" else proto


def generate_asa(rules: Iterable[Rule]) -> str:
    """ASA access-list 構文を生成する。disabled ルールは `! (disabled)` で出力。"""
    lines: list[str] = [f"! {ACL_NAME} — FWポリシー管理より生成", "!"]
    for r in rules:
        label = _line_safe(r.name) or f"seq{r.seq}"
        remark = f"access-list {ACL_NAME} remark seq {r.seq}: {label}"
        if r.comment:
            remark += f" — {_line_safe(r.comment)}"
        lines.append(remark)

        proto = _asa_proto(r.proto)
        src = _asa_addr(r.src)
        dst = _asa_addr(r.dst)
        # port は宛先側に付与（TCP/UDP のみ）
        port_part = _asa_port(r.port) if r.proto in ("tcp", "udp") else ""
        ace = (
            f"access-list {ACL_NAME} extended {r.action} {proto} "
            f"{src} {dst}{port_part}"
        )
        if not r.enabled:
            lines.append(f"! (disabled) {ace}")
        else:
            lines.append(ace)
        lines.append("!")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# FortiGate
# ---------------------------------------------------------------------------

def _forti_addr_name(value: str) -> str:
    if value == "any":
        return "all"
    net = _net(value)
    if net.prefixlen == 32:
        return f"HOST_{net.network_address}"
    return f"NET_{net.network_address}_{net.prefixlen}"


def _forti_service_name(proto: str, port: str) -> str:
    if proto == "icmp":
        return "ALL_ICMP"
    if proto == "any":
        return "ALL"
    bounds = _port_bounds(port)
    up = proto.upper()
    if bounds is None:
        return f"ALL_{up}"  # 全ポートは FortiOS 組込みの ALL_TCP / ALL_UDP
    lo, hi = bounds
    if lo == hi:
        return f"{up}_{lo}"
    return f"{up}_{lo}-{hi}"


def generate_fortigate(rules: Iterable[Rule]) -> str:
    """FortiGate 構文を生成する。アドレス／サービスをオブジェクト化してからポリシー。"""
    rule_list = list(rules)

    # --- アドレスオブジェクト収集（決定的順序: 出現順で重複排除） ---
    addr_defs: dict[str, str] = {}  # name -> config body
    for r in rule_list:
        for value in (r.src, r.dst):
            name = _forti_addr_name(value)
            if name == "all" or name in addr_defs:
                continue
            net = _net(value)
            addr_defs[name] = (
                f"    edit \"{name}\"\n"
                f"        set subnet {net.network_address} {net.netmask}\n"
                f"    next"
            )

    # --- サービスオブジェクト収集（ビルトインは除外） ---
    builtin = {"ALL", "ALL_ICMP", "ALL_TCP", "ALL_UDP"}
    svc_defs: dict[str, str] = {}
    for r in rule_list:
        name = _forti_service_name(r.proto, r.port)
        if name in builtin or name in svc_defs:
            continue
        bounds = _port_bounds(r.port)
        if bounds is None or r.proto not in ("tcp", "udp"):
            continue
        lo, hi = bounds
        rng = f"{lo}" if lo == hi else f"{lo}-{hi}"
        key = f"{r.proto}-portrange"
        svc_defs[name] = (
            f"    edit \"{name}\"\n"
            f"        set {key} {rng}\n"
            f"    next"
        )

    lines: list[str] = []

    lines.append("config firewall address")
    for name in addr_defs:  # dict は挿入順（=出現順）を保持
        lines.append(addr_defs[name])
    lines.append("end")
    lines.append("")

    lines.append("config firewall service custom")
    if svc_defs:
        for name in svc_defs:
            lines.append(svc_defs[name])
    lines.append("end")
    lines.append("")

    lines.append("config firewall policy")
    for r in rule_list:
        src_name = _forti_addr_name(r.src)
        dst_name = _forti_addr_name(r.dst)
        svc_name = _forti_service_name(r.proto, r.port)
        action = "accept" if r.action == "permit" else "deny"
        lines.append(f"    edit {r.seq}")
        if r.name:
            lines.append(f"        set name \"{_forti_str(r.name)}\"")
        lines.append("        set srcintf \"any\"")
        lines.append("        set dstintf \"any\"")
        lines.append(f"        set srcaddr \"{src_name}\"")
        lines.append(f"        set dstaddr \"{dst_name}\"")
        lines.append(f"        set service \"{svc_name}\"")
        lines.append(f"        set action {action}")
        lines.append("        set schedule \"always\"")
        lines.append("        set logtraffic all")
        if not r.enabled:
            lines.append("        set status disable")
        if r.comment:
            lines.append(f"        set comments \"{_forti_str(r.comment)}\"")
        lines.append("    next")
    lines.append("end")

    return "\n".join(lines) + "\n"


def generate(vendor: str, rules: Iterable[Rule]) -> str:
    rule_list = list(rules)
    if vendor == "asa":
        return generate_asa(rule_list)
    if vendor == "fortigate":
        return generate_fortigate(rule_list)
    raise ValueError(f"未対応ベンダー: {vendor!r}")
