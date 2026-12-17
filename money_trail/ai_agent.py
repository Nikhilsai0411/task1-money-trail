"""Ollama AI agent for trail discovery and natural-language trail Q&A."""

from __future__ import annotations

import json
import os
import re

import httpx

from money_trail.analyzer import summarize_candidate_trails
from money_trail.engine import ParsedDataset, TrailLookupError, compute_trail

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
DEFAULT_OLLAMA_MODEL = "qwen2.5:1.5b"


def _ollama_chat(payload: dict[str, object]) -> dict[str, object]:
    url = os.environ.get("OLLAMA_URL", DEFAULT_OLLAMA_URL)
    resp = httpx.post(url, json=payload, timeout=90.0)
    resp.raise_for_status()
    return resp.json()


def _classify_trail(metrics: dict[str, object]) -> tuple[str, str]:
    """Deterministically assign pattern and risk level from verified trail metrics."""
    returns = int(metrics.get("return_to_start_count", 0))
    max_layer = int(metrics.get("max_layer", 0))
    start_amount = float(metrics.get("start_amount", 0.0))
    total_volume = float(metrics.get("total_volume", 0.0))

    if returns > 0:
        pattern = "round_trip_loop"
    elif start_amount >= 100_000:
        pattern = "high_volume"
    elif max_layer >= 4:
        pattern = "layering_chain"
    else:
        pattern = "fan_out_split"

    if returns >= 2 or max_layer >= 6 or start_amount >= 100_000 or total_volume >= 2_000_000:
        risk_level = "high"
    elif max_layer >= 3 or returns == 1 or start_amount >= 25_000:
        risk_level = "medium"
    else:
        risk_level = "low"

    return pattern, risk_level


def discover_trails_with_qwen(dataset: ParsedDataset) -> dict[str, object]:
    """Identify top trails deterministically and have qwen2.5:1.5b write grounded summaries."""
    model = os.environ.get("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)
    candidates = summarize_candidate_trails(dataset, top_k=5)
    if not candidates:
        return {"trails": [], "note": "No multi-hop trails were found in this dataset."}

    tagged: list[dict[str, object]] = []
    for c in candidates:
        pattern, risk_level = _classify_trail(c)
        tagged.append(
            {
                "start_txn_id": c["start_txn_id"],
                "pattern": pattern,
                "risk_level": risk_level,
                "metrics": c,
            }
        )

    valid_ids = [str(item["start_txn_id"]) for item in tagged]
    schema = {
        "type": "object",
        "properties": {
            "summaries": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "start_txn_id": {"type": "string", "enum": valid_ids},
                        "reason": {"type": "string"},
                    },
                    "required": ["start_txn_id", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["summaries"],
        "additionalProperties": False,
    }

    compact_for_llm = [
        (
            f"{t['start_txn_id']} ({t['pattern']}): from {t['metrics']['start_account']} "
            f"amount {t['metrics']['start_amount']:,.2f}, reaches {t['metrics']['accounts_reached']} accounts "
            f"across {t['metrics']['max_layer']} layers, total volume {t['metrics']['total_volume']:,.2f}, "
            f"returns to start {t['metrics']['return_to_start_count']} time(s), "
            f"fastest hop {t['metrics']['fastest_hop_seconds']}s"
        )
        for t in tagged
    ]

    payload = {
        "model": model,
        "stream": False,
        "format": schema,
        "options": {"temperature": 0.0, "num_predict": 768},
        "messages": [
            {
                "role": "system",
                "content": (
                    "Rewrite each trail summary below into one clear, natural English sentence for a compliance analyst. "
                    "Do not output comma-separated lists of raw numbers. Return ONLY valid JSON."
                ),
            },
            {
                "role": "user",
                "content": "\n".join(compact_for_llm),
            },
        ],
    }

    data = _ollama_chat(payload)
    reasons_by_id: dict[str, str] = {}
    try:
        parsed = json.loads(str(data["message"]["content"]))
        reasons_by_id = {
            str(s.get("start_txn_id", "")): str(s.get("reason", "")).strip()
            for s in parsed.get("summaries", [])
        }
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
        reasons_by_id = {}

    trails: list[dict[str, object]] = []
    for item in tagged:
        tid = str(item["start_txn_id"])
        m = item["metrics"]
        fallback_reason = (
            f"Starts at {m['start_account']} with {m['start_amount']:,.2f}, reaching "
            f"{m['accounts_reached']} accounts across {m['max_layer']} layers "
            f"(total volume {m['total_volume']:,.2f})."
        )
        trails.append(
            {
                "start_txn_id": tid,
                "pattern": item["pattern"],
                "risk_level": item["risk_level"],
                "reason": reasons_by_id.get(tid) or fallback_reason,
                "metrics": m,
            }
        )

    return {"trails": trails, "model": model}


def answer_trail_question(dataset: ParsedDataset, question: str) -> dict[str, object]:
    """Answer a natural-language question grounded in pre-computed rankings and exact trail traces."""
    clean_q = question.strip()
    if not clean_q:
        return {
            "answer": "Please enter a question.",
            "referenced_txn_ids": [],
            "model": DEFAULT_OLLAMA_MODEL,
        }

    model = os.environ.get("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)
    candidates = summarize_candidate_trails(dataset, top_k=15)

    fact_lines: list[str] = []
    if candidates:
        deepest = max(candidates, key=lambda c: (int(c["max_layer"]), float(c["total_volume"])))
        most_ret = max(candidates, key=lambda c: (int(c["return_to_start_count"]), int(c["accounts_reached"])))
        biggest = max(candidates, key=lambda c: float(c["start_amount"]))
        highest_vol = max(candidates, key=lambda c: float(c["total_volume"]))
        fastest = min(
            [c for c in candidates if c["fastest_hop_seconds"] is not None],
            key=lambda c: int(c["fastest_hop_seconds"]),
            default=candidates[0],
        )
        fact_lines.extend(
            [
                f"- Deepest trail (highest max_layer): {deepest['start_txn_id']} ({deepest['max_layer']} layers, {deepest['accounts_reached']} accounts, volume {deepest['total_volume']:,.2f})",
                f"- Highest return-to-start count: {most_ret['start_txn_id']} ({most_ret['return_to_start_count']} returns to origin {most_ret['start_account']}, {most_ret['accounts_reached']} accounts)",
                f"- Largest starting payment amount: {biggest['start_txn_id']} (starts with {biggest['start_amount']:,.2f} from {biggest['start_account']}, {biggest['max_layer']} layers, {biggest['return_to_start_count']} returns)",
                f"- Highest total trail volume: {highest_vol['start_txn_id']} (total volume {highest_vol['total_volume']:,.2f}, {highest_vol['accounts_reached']} accounts)",
                f"- Fastest downstream hop: {fastest['start_txn_id']} ({fastest['fastest_hop_seconds']}s after start)",
                "",
                "Top candidate trails:",
            ]
        )
        for c in candidates[:6]:
            fact_lines.append(
                f"- {c['start_txn_id']}: {c['start_account']} -> {c['first_receiver']}, start {c['start_amount']:,.2f}, "
                f"{c['max_layer']} layers, {c['accounts_reached']} accounts, volume {c['total_volume']:,.2f}, returns {c['return_to_start_count']}"
            )

    for token in re.findall(r"\b[A-Za-z0-9_-]{3,}\b", clean_q):
        if token in dataset.success_by_id:
            try:
                res = compute_trail(dataset, token)
            except TrailLookupError:
                continue
            max_l = max((int(a["layer"]) for a in res.accounts), default=0)
            fact_lines.append(
                f"- Explicitly traced {res.start_txn_id}: from {res.start_account}, amount {res.start_payment.amount:,.2f}, "
                f"{len(res.accounts)} accounts, {len(res.payment_ids)} payments, max layer {max_l}"
            )

    data = _ollama_chat(
        {
            "model": model,
            "stream": False,
            "options": {"temperature": 0.0, "num_predict": 220},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Answer the question concisely in plain English using ONLY the verified facts below. "
                        "Cite every relevant start_txn_id (e.g. T753254, T293615)."
                    ),
                },
                {
                    "role": "user",
                    "content": "Verified facts:\n" + "\n".join(fact_lines) + f"\n\nQuestion: {clean_q}",
                },
            ],
        }
    )

    final_answer = str(data["message"].get("content", "")).strip()
    found_ids: list[str] = []
    for token in re.findall(r"\b[A-Za-z0-9_-]{3,}\b", final_answer):
        if token in dataset.success_by_id and token not in found_ids:
            found_ids.append(token)

    return {
        "answer": final_answer or "No response returned by model.",
        "referenced_txn_ids": found_ids,
        "model": model,
    }
