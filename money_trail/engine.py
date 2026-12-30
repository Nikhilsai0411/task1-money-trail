"""Core parsing and chronological money-trail graph engine."""

from __future__ import annotations

import csv
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable, TextIO

REQUIRED_COLUMNS = (
    "txn_id",
    "paid_at",
    "from_account",
    "to_account",
    "amount",
    "status",
)
DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")


class TrailLookupError(Exception):
    """Raised when the starting transaction cannot initiate a trail."""

    def __init__(self, message: str, code: str = "INVALID_START") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(frozen=True, slots=True)
class Payment:
    """Validated, deduplicated payment row."""

    txn_id: str
    paid_at_ts: int
    paid_at_str: str
    from_account: str
    to_account: str
    amount: Decimal
    status: str


@dataclass(frozen=True, slots=True)
class TrailEdge:
    """Directed payment included in a money trail."""

    txn_id: str
    from_account: str
    to_account: str
    amount: float
    paid_at: str
    from_layer: int
    to_layer: int
    is_return_to_start: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "txn_id": self.txn_id,
            "from_account": self.from_account,
            "to_account": self.to_account,
            "amount": self.amount,
            "paid_at": self.paid_at,
            "from_layer": self.from_layer,
            "to_layer": self.to_layer,
            "is_return_to_start": self.is_return_to_start,
        }


@dataclass(slots=True)
class ParsedDataset:
    """Cleaned payment collection ready for fast repeated trail queries."""

    success_payments: list[Payment]
    success_timestamps: list[int]
    success_by_id: dict[str, Payment]
    non_success_statuses: dict[str, str]
    bad_rows: int
    total_rows: int = 0
    duplicate_rows: int = 0

    @classmethod
    def from_payments(
        cls,
        success_payments: list[Payment],
        non_success_statuses: dict[str, str],
        bad_rows: int,
        total_rows: int = 0,
        duplicate_rows: int = 0,
    ) -> "ParsedDataset":
        sorted_success = sorted(success_payments, key=lambda p: (p.paid_at_ts, p.txn_id))
        timestamps = [p.paid_at_ts for p in sorted_success]
        success_by_id = {p.txn_id: p for p in sorted_success}
        return cls(
            success_payments=sorted_success,
            success_timestamps=timestamps,
            success_by_id=success_by_id,
            non_success_statuses=non_success_statuses,
            bad_rows=bad_rows,
            total_rows=total_rows,
            duplicate_rows=duplicate_rows,
        )


@dataclass(slots=True)
class TrailResult:
    """Full money trail output for both CLI JSON export and UI visualization."""

    start_txn_id: str
    start_account: str
    start_payment: TrailEdge
    accounts: list[dict[str, object]]
    payment_ids: list[str]
    edges: list[TrailEdge] = field(default_factory=list)
    bad_rows: int = 0

    def to_expected_dict(self) -> dict[str, object]:
        """Serialize strictly in the format of expected_result.json."""
        return {
            "start_txn_id": self.start_txn_id,
            "accounts": self.accounts,
            "payment_ids": self.payment_ids,
            "bad_rows": self.bad_rows,
        }

    def to_api_dict(self) -> dict[str, object]:
        """Serialize expected fields plus graph analytics for the web UI."""
        from .scoring import enrich_trail_analytics

        payload = self.to_expected_dict()
        analytics = enrich_trail_analytics(self)
        payload["start_account"] = self.start_account
        payload["start_payment"] = self.start_payment.to_dict()
        payload["edges"] = analytics["edges"]
        payload["grouped_edges"] = analytics["grouped_edges"]
        payload["suspects"] = analytics["suspects"]
        return payload


def _parse_timestamp(raw_value: str) -> tuple[int, str] | None:
    """Parse supported timestamp strings into (epoch_seconds, canonical_str)."""
    for fmt in DATE_FORMATS:
        try:
            dt = datetime.strptime(raw_value, fmt)
            epoch_ts = int(dt.replace(tzinfo=timezone.utc).timestamp())
            return epoch_ts, dt.strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    return None


def _parse_amount(raw_value: str) -> Decimal | None:
    """Parse numeric amounts (including comma-grouped strings) safely."""
    cleaned = raw_value.replace(",", "").strip()
    if not cleaned:
        return None
    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not val.is_finite() or val < 0:
        return None
    return val


def parse_transactions_csv(lines: Iterable[str]) -> ParsedDataset:
    """Parse CSV lines into a deduplicated, sorted ParsedDataset.

    Rows with missing required fields, unparseable timestamps, or invalid
    amounts are counted in ``bad_rows`` and skipped. Duplicate ``txn_id`` rows
    are counted only once.
    """
    reader = csv.reader(lines)
    try:
        raw_header = next(reader)
    except StopIteration:
        raise ValueError("CSV file is empty.")

    header_map = {col.strip(): idx for idx, col in enumerate(raw_header)}
    missing_cols = [col for col in REQUIRED_COLUMNS if col not in header_map]
    if missing_cols:
        raise ValueError(f"CSV is missing required columns: {', '.join(missing_cols)}")

    idx_txn = header_map["txn_id"]
    idx_paid_at = header_map["paid_at"]
    idx_from = header_map["from_account"]
    idx_to = header_map["to_account"]
    idx_amount = header_map["amount"]
    idx_status = header_map["status"]
    min_len = max(idx_txn, idx_paid_at, idx_from, idx_to, idx_amount, idx_status) + 1

    seen_ids: set[str] = set()
    success_payments: list[Payment] = []
    non_success_statuses: dict[str, str] = {}
    bad_rows = 0
    total_rows = 0
    duplicate_rows = 0

    for row in reader:
        # Ignore completely blank trailing lines
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        total_rows += 1
        if len(row) < min_len:
            bad_rows += 1
            continue

        txn_id = row[idx_txn].strip()
        raw_paid_at = row[idx_paid_at].strip()
        from_account = row[idx_from].strip()
        to_account = row[idx_to].strip()
        raw_amount = row[idx_amount].strip()
        status = row[idx_status].strip()

        if not txn_id or not from_account or not to_account or not status:
            bad_rows += 1
            continue

        parsed_time = _parse_timestamp(raw_paid_at)
        if parsed_time is None:
            bad_rows += 1
            continue

        amount = _parse_amount(raw_amount)
        if amount is None:
            bad_rows += 1
            continue

        if txn_id in seen_ids:
            duplicate_rows += 1
            continue
        seen_ids.add(txn_id)

        if status.upper() != "SUCCESS":
            non_success_statuses[txn_id] = status
            continue

        paid_at_ts, paid_at_str = parsed_time
        success_payments.append(
            Payment(
                txn_id=txn_id,
                paid_at_ts=paid_at_ts,
                paid_at_str=paid_at_str,
                from_account=from_account,
                to_account=to_account,
                amount=amount,
                status="SUCCESS",
            )
        )

    return ParsedDataset.from_payments(
        success_payments=success_payments,
        non_success_statuses=non_success_statuses,
        bad_rows=bad_rows,
        total_rows=total_rows,
        duplicate_rows=duplicate_rows,
    )


def parse_transactions_file(file_path: str | Path) -> ParsedDataset:
    """Load and parse a CSV payments file from disk."""
    path = Path(file_path)
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return parse_transactions_csv(handle)


def parse_transactions_stream(stream: TextIO) -> ParsedDataset:
    """Parse an already-open text stream of CSV rows."""
    return parse_transactions_csv(stream)


def compute_trail(dataset: ParsedDataset, start_txn_id: str) -> TrailResult:
    """Trace all reachable accounts and payments after ``start_txn_id``."""
    clean_start_id = start_txn_id.strip()
    if not clean_start_id:
        raise TrailLookupError("Starting payment ID cannot be empty.", code="EMPTY_START")

    start_p = dataset.success_by_id.get(clean_start_id)
    if start_p is None:
        other_status = dataset.non_success_statuses.get(clean_start_id)
        if other_status is not None:
            raise TrailLookupError(
                f"Starting payment '{clean_start_id}' has status '{other_status}'. "
                "Only SUCCESS payments can start a money trail.",
                code="NOT_SUCCESS",
            )
        raise TrailLookupError(
            f"Starting payment '{clean_start_id}' was not found in valid transactions.",
            code="NOT_FOUND",
        )

    start_sender = start_p.from_account
    start_receiver = start_p.to_account
    start_ts = start_p.paid_at_ts

    payment_ids: list[str] = [start_p.txn_id]
    raw_edges: list[tuple[Payment, int, bool]] = []

    if start_receiver == start_sender:
        start_edge = TrailEdge(
            txn_id=start_p.txn_id,
            from_account=start_sender,
            to_account=start_receiver,
            amount=float(start_p.amount),
            paid_at=start_p.paid_at_str,
            from_layer=0,
            to_layer=0,
            is_return_to_start=True,
        )
        return TrailResult(
            start_txn_id=start_p.txn_id,
            start_account=start_sender,
            start_payment=start_edge,
            accounts=[],
            payment_ids=payment_ids,
            edges=[start_edge],
            bad_rows=dataset.bad_rows,
        )

    first_received: dict[str, tuple[int, str]] = {
        start_receiver: (start_ts, start_p.paid_at_str)
    }
    min_layer: dict[str, int] = {start_receiver: 1}
    received_total: dict[str, Decimal] = {start_receiver: start_p.amount}

    # Sweep strictly chronologically in timestamp batches so same-second payments
    # never chain onto each other, while shortest strictly-time-increasing paths
    # propagate accurately in O(N) after the initial sort.
    payments = dataset.success_payments
    idx = bisect_right(dataset.success_timestamps, start_ts)
    n = len(payments)

    while idx < n:
        batch_ts = payments[idx].paid_at_ts
        pending_layers: dict[str, int] = {}
        pending_first: dict[str, tuple[int, str]] = {}

        while idx < n and payments[idx].paid_at_ts == batch_ts:
            p = payments[idx]
            idx += 1

            src_layer = min_layer.get(p.from_account)
            if src_layer is None:
                continue

            payment_ids.append(p.txn_id)
            dst = p.to_account
            is_return = dst == start_sender
            raw_edges.append((p, src_layer, is_return))

            if is_return:
                # Rule 5: Include payment returning to S, but do not list or follow S.
                continue

            received_total[dst] = received_total.get(dst, Decimal("0")) + p.amount
            if dst not in first_received and dst not in pending_first:
                pending_first[dst] = (p.paid_at_ts, p.paid_at_str)

            candidate_layer = src_layer + 1
            prev_pending = pending_layers.get(dst)
            if prev_pending is None or candidate_layer < prev_pending:
                pending_layers[dst] = candidate_layer

        if pending_first:
            first_received.update(pending_first)
        for acc, cand_layer in pending_layers.items():
            existing_layer = min_layer.get(acc)
            if existing_layer is None or cand_layer < existing_layer:
                min_layer[acc] = cand_layer

    accounts = [
        {
            "account": acc,
            "layer": min_layer[acc],
            "first_received_at": first_received[acc][1],
            "received_total": float(received_total[acc]),
        }
        for acc in first_received
    ]
    accounts.sort(key=lambda item: (item["layer"], item["account"]))

    start_edge = TrailEdge(
        txn_id=start_p.txn_id,
        from_account=start_sender,
        to_account=start_receiver,
        amount=float(start_p.amount),
        paid_at=start_p.paid_at_str,
        from_layer=0,
        to_layer=1,
        is_return_to_start=False,
    )
    edges = [start_edge]
    for p, src_layer, is_return in raw_edges:
        edges.append(
            TrailEdge(
                txn_id=p.txn_id,
                from_account=p.from_account,
                to_account=p.to_account,
                amount=float(p.amount),
                paid_at=p.paid_at_str,
                from_layer=src_layer,
                to_layer=0 if is_return else min_layer[p.to_account],
                is_return_to_start=is_return,
            )
        )

    return TrailResult(
        start_txn_id=start_p.txn_id,
        start_account=start_sender,
        start_payment=start_edge,
        accounts=accounts,
        payment_ids=sorted(payment_ids),
        edges=edges,
        bad_rows=dataset.bad_rows,
    )
