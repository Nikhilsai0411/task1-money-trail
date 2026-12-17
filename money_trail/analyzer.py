"""Fast candidate trail extraction for AI-assisted trail discovery."""

from __future__ import annotations

from bisect import bisect_right

from money_trail.engine import ParsedDataset, Payment, compute_trail


def summarize_candidate_trails(
    dataset: ParsedDataset,
    top_k: int = 12,
    max_seeds_to_trace: int = 30,
) -> list[dict[str, object]]:
    """Find and summarize the most notable downstream trails in O(N log N) + bounded traces."""
    # 1. Group outgoing timestamps per account (dataset.success_payments is already sorted)
    outgoing_ts_by_acc: dict[str, list[int]] = {}
    for payment in dataset.success_payments:
        outgoing_ts_by_acc.setdefault(payment.from_account, []).append(payment.paid_at_ts)

    # 2. Score payments whose receiver makes strictly later outgoing payments
    with_downstream: list[tuple[int, float, Payment]] = []
    for payment in dataset.success_payments:
        if payment.from_account == payment.to_account:
            continue
        out_ts = outgoing_ts_by_acc.get(payment.to_account)
        if not out_ts:
            continue
        later_count = len(out_ts) - bisect_right(out_ts, payment.paid_at_ts)
        if later_count > 0:
            with_downstream.append((later_count, float(payment.amount), payment))

    if not with_downstream:
        return []

    # 3. Pick top seeds by both downstream activity and payment size (deduplicated)
    half = max(1, max_seeds_to_trace // 2)
    by_activity = sorted(with_downstream, key=lambda x: (x[0], x[1]), reverse=True)[:half]
    by_amount = sorted(with_downstream, key=lambda x: (x[1], x[0]), reverse=True)[:half]

    seed_payments: list[Payment] = []
    seen_ids: set[str] = set()
    for _, _, payment in by_activity + by_amount:
        if payment.txn_id not in seen_ids:
            seen_ids.add(payment.txn_id)
            seed_payments.append(payment)

    # 4. Run exact compute_trail() only on those top candidate seeds
    candidates: list[dict[str, object]] = []
    for seed in seed_payments:
        res = compute_trail(dataset, seed.txn_id)
        max_layer = max((int(a["layer"]) for a in res.accounts), default=0)
        total_volume = round(sum(e.amount for e in res.edges), 2)
        return_count = sum(1 for e in res.edges if e.is_return_to_start)

        # Compute fastest downstream hop after the starting payment
        start_ts = seed.paid_at_ts
        later_deltas = [
            dataset.success_by_id[e.txn_id].paid_at_ts - start_ts
            for e in res.edges
            if e.txn_id != res.start_txn_id and e.txn_id in dataset.success_by_id
        ]
        fastest_hop_seconds = min(later_deltas) if later_deltas else None

        candidates.append(
            {
                "start_txn_id": res.start_txn_id,
                "start_account": res.start_account,
                "first_receiver": res.start_payment.to_account,
                "start_amount": res.start_payment.amount,
                "paid_at": res.start_payment.paid_at,
                "accounts_reached": len(res.accounts),
                "payment_count": len(res.payment_ids),
                "max_layer": max_layer,
                "total_volume": total_volume,
                "return_to_start_count": return_count,
                "fastest_hop_seconds": fastest_hop_seconds,
            }
        )

    # Select a diverse top_k across depth, return loops, fastest pass-throughs, and size
    selected: list[dict[str, object]] = []
    seen_out: set[str] = set()

    rankings = [
        sorted(candidates, key=lambda c: (int(c["max_layer"]), float(c["total_volume"])), reverse=True),
        sorted(candidates, key=lambda c: (int(c["return_to_start_count"]), int(c["accounts_reached"])), reverse=True),
        sorted(candidates, key=lambda c: (float(c["start_amount"]), int(c["max_layer"])), reverse=True),
        sorted(
            [c for c in candidates if c["fastest_hop_seconds"] is not None],
            key=lambda c: (int(c["fastest_hop_seconds"]), -float(c["start_amount"])),
        ),
    ]

    pos = 0
    while len(selected) < top_k and pos < len(candidates):
        added_any = False
        for ranked in rankings:
            if pos < len(ranked):
                item = ranked[pos]
                tid = str(item["start_txn_id"])
                if tid not in seen_out:
                    seen_out.add(tid)
                    selected.append(item)
                    added_any = True
                    if len(selected) >= top_k:
                        break
        if not added_any:
            break
        pos += 1

    return selected