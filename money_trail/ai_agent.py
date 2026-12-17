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

PATTERNS = ["layering_chain", "round_trip_loop", "fan_out_split", "high_volume"]
RISK_LEVELS = ["high", "medium", "low"]


def _ollama_chat(payload: dict[str, object]) -> dict[str, object]:
    url = os.environ.get("OLLAMA_URL", DEFAULT_OLLAMA_URL)
    resp = httpx.post(url, json=payload, timeout=90.0)
    resp.raise_for_status()
    return resp.json()


def discover_trails_with_qwen(dataset: ParsedDataset) -> dict[str, object]:
    """Use qwen2.5:1.5b (schema-constrained) to identify notable trails from candidates."""
    model = os.environ.get("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)
    candidates = summarize_candidate_trails(dataset, top_k=12)
    if not candidates:
        return {"trails": [], "note": "No multi-hop trails were found in this dataset."}

    valid_ids = [str(c["start_txn_id"]) for c in candidates]
    schema = {
        "type": "object",
        "properties": {
            "identified_trails": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "start_txn_id": {"type": "string", "enum": valid_ids},
                        "pattern": {"type": "string", "enum": PATTERNS},
                        "risk_level": {"type": "string", "enum": RISK_LEVELS},
                        "reason": {"type": "string"},
                    },
                    "required": ["start_txn_id", "pattern", "risk_level", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["identified_trails"],
        "additionalProperties": False,
    }

    payload = {
        "model": model,
        "stream": False,
        "format": schema,
        "options": {"temperature": 0.0, "num_predict": 512},
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a financial-crime trail analyst. Review the candidate trail "
                    "metrics and identify the 3 to 5 most notable trails (deep layers, "
                    "money returning to origin, rapid hops, or high volume). "
                    "Return ONLY valid JSON."
                ),
            },
            {
                "role": "user",
                "content": f"Candidate trails:\n{json.dumps(candidates, indent=2)}",
            },
        ],
    }

    data = _ollama_chat(payload)
    content = str(data["message"]["content"])
    parsed = json.loads(content)

    by_id = {str(c["start_txn_id"]): c for c in candidates}
    seen: set[str] = set()
    trails: list[dict[str, object]] = []
    for item in parsed.get("identified_trails", []):
        tid = str(item.get("start_txn_id", ""))
        if tid in by_id and tid not in seen:
            seen.add(tid)
            trails.append(
                {
                    "start_txn_id": tid,
                    "pattern": item.get("pattern", "high_volume"),
                    "risk_level": item.get("risk_level", "medium"),
                    "reason": str(item.get("reason", "")).strip(),
                    "metrics": by_id[tid],
                }
            )

    return {"trails": trails, "model": model}


def _execute_tool(dataset: ParsedDataset, name: str, args: dict[str, object]) -> object:
    if name == "get_candidate_trails":
        top_k = min(15, max(1, int(args.get("top_k", 10))))
        return summarize_candidate_trails(dataset, top_k=top_k)

    if name == "trace_trail":
        txn_id = str(args.get("start_txn_id", "")).strip()
        try:
            res = compute_trail(dataset, txn_id)
        except TrailLookupError as exc:
            return {"error": exc.message}
        return {
            "start_txn_id": res.start_txn_id,
            "start_account": res.start_account,
            "start_amount": res.start_payment.amount,
            "accounts": res.accounts[:20],
            "payment_ids": res.payment_ids[:30],
            "return_to_start_edges": [
                e.to_dict() for e in res.edges if e.is_return_to_start
            ],
        }

    return {"error": f"Unknown tool: {name}"}


def answer_trail_question(dataset: ParsedDataset, question: str) -> dict[str, object]:
    """Answer a natural-language question by letting qwen2.5:1.5b call trail tools."""
    clean_q = question.strip()
    if not clean_q:
        return {"answer": "Please enter a question.", "referenced_txn_ids": [], "model": DEFAULT_OLLAMA_MODEL}

    model = os.environ.get("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_candidate_trails",
                "description": "Get top candidate money trails with layer depth, volume, and return-to-origin counts.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "top_k": {"type": "integer", "description": "Number of top candidate trails (1-15)."}
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "trace_trail",
                "description": "Compute exact downstream accounts, layers, and return loops for a starting txn_id.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "start_txn_id": {"type": "string", "description": "Starting payment ID, e.g. T753254."}
                    },
                    "required": ["start_txn_id"],
                },
            },
        },
    ]

    messages: list[dict[str, object]] = [
        {
            "role": "system",
            "content": (
                "You help analysts find and understand money trails. Always call "
                "get_candidate_trails or trace_trail before answering so every txn_id, "
                "account, and number you cite comes from verified tool results."
            ),
        },
        {"role": "user", "content": clean_q},
    ]

    final_answer = ""
    for _ in range(4):
        data = _ollama_chat(
            {
                "model": model,
                "stream": False,
                "tools": tools,
                "options": {"temperature": 0.0, "num_predict": 400},
                "messages": messages,
            }
        )
        msg = data["message"]
        messages.append(msg)
        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            final_answer = str(msg.get("content", "")).strip()
            break

        for tc in tool_calls:
            fn = tc.get("function", {})
            fn_name = str(fn.get("name", ""))
            raw_args = fn.get("arguments", {})
            fn_args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
            tool_out = _execute_tool(dataset, fn_name, fn_args)
            messages.append({"role": "tool", "content": json.dumps(tool_out)})

    # Find valid txn_ids mentioned in the answer so UI can render clickable pills
    found_ids = []
    for token in re.findall(r"\b[A-Za-z0-9_-]{3,}\b", final_answer):
        if token in dataset.success_by_id and token not in found_ids:
            found_ids.append(token)

    return {
        "answer": final_answer or "No response returned by model.",
        "referenced_txn_ids": found_ids,
        "model": model,
    }