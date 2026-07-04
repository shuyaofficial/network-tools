"""FWポリシー解析エンジン（App4 の核心）。

shadow（遮蔽）／redundant（冗長）／duplicate（重複）／overlap（部分交差）を検出し、
パケットマッチ評価を行う。判定はすべて正規化タプルの集合演算で決定的に行う。

正規化:
  - src / dst → IPv4Network（"any" → 0.0.0.0/0）
  - proto     → 集合（"any" → {tcp, udp, icmp}、それ以外は単一要素集合）
  - port      → 閉区間 [lo, hi]（"any" → [0, 65535]。
                icmp/any プロトコルは port を比較に影響させないため [0, 65535] 扱い）

包含 contains(A, B): A ⊇ B（A が B を完全に含む）
  A.src ⊇ B.src ∧ A.dst ⊇ B.dst ∧ A.proto ⊇ B.proto ∧ A.port区間 ⊇ B.port区間
交差 overlaps(A, B): src網が交差 ∧ dst網が交差 ∧ proto が交わる ∧ port区間が交わる
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Iterable

from app.models import Rule

ANY_NET = ipaddress.ip_network("0.0.0.0/0")
ALL_PROTOS = frozenset({"tcp", "udp", "icmp"})
PORT_LO, PORT_HI = 0, 65535


@dataclass(frozen=True)
class NormRule:
    """比較用に正規化したルール表現。"""

    rule_id: int
    seq: int
    action: str
    src: ipaddress.IPv4Network
    dst: ipaddress.IPv4Network
    protos: frozenset[str]
    port_lo: int
    port_hi: int

    def key(self) -> tuple:
        """duplicate 判定用の完全一致キー（action 含む）。"""
        return (
            self.action,
            str(self.src),
            str(self.dst),
            tuple(sorted(self.protos)),
            self.port_lo,
            self.port_hi,
        )


def _norm_net(value: str) -> ipaddress.IPv4Network:
    if value == "any":
        return ANY_NET
    return ipaddress.ip_network(value, strict=False)


def _norm_protos(proto: str) -> frozenset[str]:
    if proto == "any":
        return ALL_PROTOS
    return frozenset({proto})


def _norm_port(port: str, proto: str) -> tuple[int, int]:
    # icmp / any プロトコルは port を比較に影響させない → 全域扱い
    if proto in ("icmp", "any"):
        return PORT_LO, PORT_HI
    if port == "any":
        return PORT_LO, PORT_HI
    if "-" in port:
        lo_s, hi_s = port.split("-", 1)
        return int(lo_s), int(hi_s)
    n = int(port)
    return n, n


def normalize(rule: Rule) -> NormRule:
    """Rule を比較用の NormRule に正規化する。"""
    return NormRule(
        rule_id=rule.id,
        seq=rule.seq,
        action=rule.action,
        src=_norm_net(rule.src),
        dst=_norm_net(rule.dst),
        protos=_norm_protos(rule.proto),
        port_lo=_norm_port(rule.port, rule.proto)[0],
        port_hi=_norm_port(rule.port, rule.proto)[1],
    )


def _net_contains(a: ipaddress.IPv4Network, b: ipaddress.IPv4Network) -> bool:
    """a が b を包含（b ⊆ a）。同一網も包含とみなす。"""
    return b.subnet_of(a)


def _net_overlaps(a: ipaddress.IPv4Network, b: ipaddress.IPv4Network) -> bool:
    return a.overlaps(b)


def _port_contains(a: NormRule, b: NormRule) -> bool:
    return a.port_lo <= b.port_lo and b.port_hi <= a.port_hi


def _port_overlaps(a: NormRule, b: NormRule) -> bool:
    return a.port_lo <= b.port_hi and b.port_lo <= a.port_hi


def contains(a: NormRule, b: NormRule) -> bool:
    """a が b を完全に包含するか（a のマッチ集合 ⊇ b のマッチ集合）。"""
    return (
        _net_contains(a.src, b.src)
        and _net_contains(a.dst, b.dst)
        and b.protos.issubset(a.protos)
        and _port_contains(a, b)
    )


def overlaps(a: NormRule, b: NormRule) -> bool:
    """a と b のマッチ集合が交差するか。"""
    return (
        _net_overlaps(a.src, b.src)
        and _net_overlaps(a.dst, b.dst)
        and bool(a.protos & b.protos)
        and _port_overlaps(a, b)
    )


def _svc_label(nr: NormRule) -> str:
    """proto/port の日本語ラベル（説明用）。"""
    protos = "/".join(sorted(nr.protos)) if nr.protos != ALL_PROTOS else "any"
    if nr.port_lo == PORT_LO and nr.port_hi == PORT_HI:
        port = "any"
    elif nr.port_lo == nr.port_hi:
        port = str(nr.port_lo)
    else:
        port = f"{nr.port_lo}-{nr.port_hi}"
    return f"{protos}/{port}"


def analyze(rules: Iterable[Rule]) -> list[dict]:
    """有効ルールのみを対象に問題を検出する。

    各ルール R について、seq が小さい先行有効ルール E を昇順で走査:
      1. shadowed  : contains(E, R) ∧ E.action ≠ R.action → R は到達不能（err）
      2. redundant : contains(E, R) ∧ E.action = R.action → R は不要（warn）
      3. duplicate : 正規化タプル+action が完全一致 → 後者を duplicate（warn）
                     ※ redundant より優先して報告する
      1/2/3 は最初にヒットした E で打ち切り（最も seq の小さい遮蔽元を報告）。
      4. overlap   : 包含でない部分交差 ∧ action 不一致 → 要確認（info）。全件収集。

    戻り値: [{type, severity, rule_id, other_rule_id, detail}]
    """
    active = [normalize(r) for r in rules if r.enabled]
    active.sort(key=lambda n: n.seq)
    findings: list[dict] = []

    for i, r in enumerate(active):
        priors = active[:i]  # seq が R より小さい先行ルール（昇順）

        # --- 1/2/3: 最初にヒットした先行ルールで打ち切り ---
        blocking = None  # ("shadowed"|"redundant"|"duplicate", E)
        for e in priors:
            is_dup = e.key() == r.key()
            is_contained = contains(e, r)
            if is_dup:
                # duplicate は redundant より優先
                blocking = ("duplicate", e)
                break
            if is_contained:
                if e.action != r.action:
                    blocking = ("shadowed", e)
                else:
                    blocking = ("redundant", e)
                break

        if blocking is not None:
            kind, e = blocking
            findings.append(_make_finding(kind, r, e))

        # --- 4: overlap（包含でない部分交差 ∧ action 不一致）を全件収集 ---
        for e in priors:
            if e.key() == r.key():
                continue
            if contains(e, r) or contains(r, e):
                continue  # 包含関係は 1/2/3 側で扱う
            if overlaps(e, r) and e.action != r.action:
                findings.append(_make_finding("overlap", r, e))

    return findings


def _make_finding(kind: str, r: NormRule, e: NormRule) -> dict:
    severity = {
        "shadowed": "err",
        "redundant": "warn",
        "duplicate": "warn",
        "overlap": "info",
    }[kind]
    r_svc = _svc_label(r)
    e_svc = _svc_label(e)
    if kind == "shadowed":
        detail = (
            f"seq {r.seq} は先行ルール seq {e.seq}（{e.action}）に完全に遮蔽され、"
            f"到達しません。seq {e.seq} が {e.src}→{e.dst} {e_svc} を先に処理します。"
        )
    elif kind == "redundant":
        detail = (
            f"seq {r.seq} は先行ルール seq {e.seq}（同一 {e.action}）に包含されるため冗長です。"
            f"削除しても挙動は変わりません。"
        )
    elif kind == "duplicate":
        detail = (
            f"seq {r.seq} は seq {e.seq} と完全に重複しています"
            f"（{r.src}→{r.dst} {r_svc} {r.action}）。後者は不要です。"
        )
    else:  # overlap
        detail = (
            f"seq {r.seq}（{r.action}）は先行 seq {e.seq}（{e.action}）と一部交差し、"
            f"アクションが異なります。意図した優先順位か確認してください。"
        )
    return {
        "type": kind,
        "severity": severity,
        "rule_id": r.rule_id,
        "other_rule_id": e.rule_id,
        "detail": detail,
    }


def match_packet(rules: Iterable[Rule], src_ip: str, dst_ip: str, proto: str, port: str) -> dict:
    """パケットを有効ルールに seq 順で評価する。

    最初にマッチした 1 件を有効ルール（applied）とし、マッチした全ルールも返す。
    どれにも当たらなければ暗黙 deny を明示する。

    戻り値: {applied: {...}|None, matched: [...], implicit_deny: bool}
    """
    pkt_src = ipaddress.ip_address(src_ip)
    pkt_dst = ipaddress.ip_address(dst_ip)
    pkt_port = None if port in ("", "any") else int(port)

    active = [(r, normalize(r)) for r in rules if r.enabled]
    active.sort(key=lambda pair: pair[1].seq)

    matched: list[dict] = []
    applied: dict | None = None

    for rule, nr in active:
        if pkt_src not in nr.src:
            continue
        if pkt_dst not in nr.dst:
            continue
        if proto not in nr.protos:
            continue
        # icmp または port 未指定なら port 条件は無視、それ以外は区間包含
        if proto != "icmp" and pkt_port is not None:
            if not (nr.port_lo <= pkt_port <= nr.port_hi):
                continue
        entry = {
            "id": rule.id,
            "seq": rule.seq,
            "name": rule.name,
            "action": rule.action,
        }
        matched.append(entry)
        if applied is None:
            applied = entry

    return {
        "applied": applied,
        "matched": matched,
        "implicit_deny": applied is None,
    }
