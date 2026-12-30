"""Deterministic edge strength, parallel-edge grouping, and suspect scoring."""

from __future__ import annotations

import math
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .engine import TrailResult


def _parse_ts(ts_str: str) -> int:
    return int(datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").timestamp())


def _format_duration(seconds: int | None) -> str:
    if seconds is None:
        return "—"
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        hrs = seconds / 3600.0
        return f"{hrs:.1f}h"
    days = seconds / 86400.0
    return f"{days:.1f}d"


def _strength_bucket(score: int) -> str:
    if score >= 60:
        return "strong"
    if score >= 35:
        return "medium"
    return "weak"


def _suspect_bucket(score: int) -> str:
    if score >= 65:
        return "strong"
    if score >= 40:
        return "medium"
    return "weak"


def enrich_trail_analytics(result: "TrailResult") -> dict[str, object]:
    """Compute edge strengths, collapsed (A->B) edges, and suspect rankings."""
    acc_info = {str(a["account"]): a for a in result.accounts}
    first_ts_by_acc = {
        str(a["account"]): _parse_ts(str(a["first_received_at"]))
        for a in result.accounts
    }
    received_by_acc = {
        str(a["account"]): float(a["received_total"])
        for a in result.accounts
    }

    start_amount = float(result.start_payment.amount) or 1.0
    start_ts = _parse_ts(result.start_payment.paid_at)

    # Track per-account outgoing/incoming metrics for suspect scoring
    sent_total_by_acc: dict[str, float] = {}
    outgoing_count_by_acc: dict[str, int] = {}
    outgoing_targets_by_acc: dict[str, set[str]] = {}
    incoming_count_by_acc: dict[str, int] = {}
    incoming_sources_by_acc: dict[str, set[str]] = {}
    fastest_forward_by_acc: dict[str, int] = {}
    returns_by_acc: dict[str, int] = {}

    enriched_edges: list[dict[str, object]] = []
    grouped_map: dict[tuple[str, str, bool], dict[str, object]] = {}

    for edge in result.edges:
        edge_dict = edge.to_dict()
        edge_ts = _parse_ts(edge.paid_at)

        # Accumulate node metrics (exclude origin S from downstream suspect metrics)
        incoming_count_by_acc[edge.to_account] = incoming_count_by_acc.get(edge.to_account, 0) + 1
        incoming_sources_by_acc.setdefault(edge.to_account, set()).add(edge.from_account)

        if edge.from_account in acc_info:
            sent_total_by_acc[edge.from_account] = sent_total_by_acc.get(edge.from_account, 0.0) + edge.amount
            outgoing_count_by_acc[edge.from_account] = outgoing_count_by_acc.get(edge.from_account, 0) + 1
            outgoing_targets_by_acc.setdefault(edge.from_account, set()).add(edge.to_account)
            if edge.is_return_to_start:
                returns_by_acc[edge.from_account] = returns_by_acc.get(edge.from_account, 0) + 1
            delta = max(0, edge_ts - first_ts_by_acc[edge.from_account])
            prev_fast = fastest_forward_by_acc.get(edge.from_account)
            if prev_fast is None or delta < prev_fast:
                fastest_forward_by_acc[edge.from_account] = delta

        # Edge strength score
        if edge.from_layer == 0:
            score = 100
            amount_share = 1.0
            delta_sec = 0
        else:
            sender_rec = received_by_acc.get(edge.from_account, 0.0)
            amount_share = min(1.0, edge.amount / sender_rec) if sender_rec > 0 else 0.0
            delta_sec = max(0, edge_ts - first_ts_by_acc.get(edge.from_account, start_ts))
            time_score = math.exp(-delta_sec / 86400.0)
            target_layer = edge.from_layer if edge.is_return_to_start else max(1, edge.to_layer)
            layer_score = 1.0 / target_layer
            score = round(100 * (0.45 * amount_share + 0.35 * time_score + 0.20 * layer_score))

        edge_dict["strength_score"] = score
        edge_dict["strength_label"] = _strength_bucket(score)
        edge_dict["amount_share"] = round(amount_share, 3)
        edge_dict["delta_seconds"] = delta_sec
        enriched_edges.append(edge_dict)

        # Group parallel edges (from_account, to_account, is_return_to_start)
        g_key = (edge.from_account, edge.to_account, edge.is_return_to_start)
        grp = grouped_map.get(g_key)
        if grp is None:
            grouped_map[g_key] = {
                "from_account": edge.from_account,
                "to_account": edge.to_account,
                "from_layer": edge.from_layer,
                "to_layer": edge.to_layer,
                "is_return_to_start": edge.is_return_to_start,
                "txn_count": 1,
                "total_amount": round(edge.amount, 2),
                "first_paid_at": edge.paid_at,
                "last_paid_at": edge.paid_at,
                "txn_ids": [edge.txn_id],
                "min_delta_seconds": delta_sec,
                "max_strength_score": score,
            }
        else:
            grp["txn_count"] = int(grp["txn_count"]) + 1
            grp["total_amount"] = round(float(grp["total_amount"]) + edge.amount, 2)
            if edge.paid_at < str(grp["first_paid_at"]):
                grp["first_paid_at"] = edge.paid_at
            if edge.paid_at > str(grp["last_paid_at"]):
                grp["last_paid_at"] = edge.paid_at
            grp["txn_ids"].append(edge.txn_id)
            grp["min_delta_seconds"] = min(int(grp["min_delta_seconds"]), delta_sec)
            grp["max_strength_score"] = max(int(grp["max_strength_score"]), score)

    grouped_edges: list[dict[str, object]] = []
    for grp in grouped_map.values():
        if int(grp["from_layer"]) == 0:
            grp_score = 100
        else:
            sender_rec = received_by_acc.get(str(grp["from_account"]), 0.0)
            grp_share = min(1.0, float(grp["total_amount"]) / sender_rec) if sender_rec > 0 else 0.0
            time_score = math.exp(-int(grp["min_delta_seconds"]) / 86400.0)
            target_layer = int(grp["from_layer"]) if grp["is_return_to_start"] else max(1, int(grp["to_layer"]))
            layer_score = 1.0 / target_layer
            grp_score = max(
                int(grp["max_strength_score"]),
                round(100 * (0.45 * grp_share + 0.35 * time_score + 0.20 * layer_score)),
            )
        grp["strength_score"] = grp_score
        grp["strength_label"] = _strength_bucket(grp_score)
        grouped_edges.append(grp)

    grouped_edges.sort(key=lambda g: (int(g["from_layer"]), -float(g["total_amount"])))

    # Score every account in the trail as a possible suspect vs weak/terminal recipient
    suspects: list[dict[str, object]] = []
    for acc_dict in result.accounts:
        acc = str(acc_dict["account"])
        layer = int(acc_dict["layer"])
        rec_total = float(acc_dict["received_total"])
        sent_total = round(sent_total_by_acc.get(acc, 0.0), 2)
        out_count = outgoing_count_by_acc.get(acc, 0)
        fan_out = len(outgoing_targets_by_acc.get(acc, set()))
        in_count = incoming_count_by_acc.get(acc, 0)
        in_sources = len(incoming_sources_by_acc.get(acc, set()))
        fast_sec = fastest_forward_by_acc.get(acc)
        ret_count = returns_by_acc.get(acc, 0)

        pass_ratio = min(1.0, sent_total / rec_total) if rec_total > 0 else 0.0

        if out_count > 0:
            pass_pts = 40.0 * pass_ratio
            speed_pts = 25.0 * math.exp(-(fast_sec if fast_sec is not None else 86400 * 7) / 43200.0)
            prox_pts = 20.0 * (1.0 / max(1, layer))
            pattern_pts = min(
                15.0,
                (5.0 if fan_out >= 2 else 0.0)
                + (5.0 if in_sources >= 2 else 0.0)
                + (5.0 if ret_count > 0 else 0.0),
            )
            suspect_score = min(100, round(pass_pts + speed_pts + prox_pts + pattern_pts))

            notes: list[str] = [
                f"forwarded {round(pass_ratio * 100)}% of {rec_total:,.2f} across {out_count} payment(s)"
            ]
            if fast_sec is not None:
                notes.append(f"fastest hop {_format_duration(fast_sec)}")
            if fan_out >= 2:
                notes.append(f"split to {fan_out} accounts")
            if in_sources >= 2:
                notes.append(f"collected from {in_sources} trail sources")
            if ret_count > 0:
                notes.append(f"{ret_count} return(s) to origin")
            reason = "; ".join(notes).capitalize()
        else:
            amt_share = min(1.0, rec_total / start_amount)
            suspect_score = min(100, round(25.0 * amt_share + 15.0 * (1.0 / max(1, layer))))
            reason = (
                f"Terminal receiver at Layer {layer} (received {rec_total:,.2f}, "
                "no downstream forwarding)"
            )

        suspects.append(
            {
                "account": acc,
                "layer": layer,
                "suspect_score": suspect_score,
                "suspect_level": _suspect_bucket(suspect_score),
                "received_total": round(rec_total, 2),
                "sent_total": sent_total,
                "pass_through_pct": round(pass_ratio * 100, 1),
                "outgoing_count": out_count,
                "incoming_count": in_count,
                "fan_out": fan_out,
                "fastest_forward_seconds": fast_sec,
                "fastest_forward_label": _format_duration(fast_sec),
                "returns_to_origin": ret_count,
                "reason": reason,
            }
        )

    suspects.sort(key=lambda s: (-int(s["suspect_score"]), int(s["layer"]), str(s["account"])))

    return {
        "edges": enriched_edges,
        "grouped_edges": grouped_edges,
        "suspects": suspects,
    }
