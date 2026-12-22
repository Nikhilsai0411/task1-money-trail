"""SQLite persistence layer for datasets and parsed transactions."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from .engine import ParsedDataset, Payment, parse_transactions_file


def _connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: str | Path) -> None:
    """Create tables and indexes if they do not exist."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with _connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS datasets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                bad_rows INTEGER NOT NULL,
                total_rows INTEGER NOT NULL,
                duplicate_rows INTEGER NOT NULL,
                valid_success_count INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS transactions (
                dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
                txn_id TEXT NOT NULL,
                paid_at_ts INTEGER NOT NULL,
                paid_at_str TEXT NOT NULL,
                from_account TEXT NOT NULL,
                to_account TEXT NOT NULL,
                amount_text TEXT NOT NULL,
                status TEXT NOT NULL,
                PRIMARY KEY (dataset_id, txn_id)
            );

            CREATE INDEX IF NOT EXISTS idx_transactions_dataset_time
                ON transactions (dataset_id, paid_at_ts, txn_id);
            """
        )


def save_dataset(db_path: str | Path, name: str, dataset: ParsedDataset) -> int:
    """Persist a ParsedDataset into SQLite and return its dataset ID."""
    init_db(db_path)
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    with _connect(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO datasets (
                name, bad_rows, total_rows, duplicate_rows, valid_success_count, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                dataset.bad_rows,
                dataset.total_rows,
                dataset.duplicate_rows,
                len(dataset.success_payments),
                created_at,
            ),
        )
        dataset_id = int(cursor.lastrowid)

        rows_to_insert = [
            (
                dataset_id,
                p.txn_id,
                p.paid_at_ts,
                p.paid_at_str,
                p.from_account,
                p.to_account,
                str(p.amount),
                "SUCCESS",
            )
            for p in dataset.success_payments
        ]
        for txn_id, status in dataset.non_success_statuses.items():
            rows_to_insert.append(
                (
                    dataset_id,
                    txn_id,
                    0,
                    "",
                    "",
                    "",
                    "0",
                    status,
                )
            )

        conn.executemany(
            """
            INSERT INTO transactions (
                dataset_id, txn_id, paid_at_ts, paid_at_str,
                from_account, to_account, amount_text, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )
        conn.commit()
    return dataset_id


def list_datasets(db_path: str | Path) -> list[dict[str, object]]:
    """Return metadata for all stored datasets, newest first."""
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, name, bad_rows, total_rows, duplicate_rows,
                   valid_success_count, created_at
            FROM datasets
            ORDER BY id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def load_dataset(db_path: str | Path, dataset_id: int) -> ParsedDataset | None:
    """Load a ParsedDataset from SQLite by dataset ID."""
    init_db(db_path)
    with _connect(db_path) as conn:
        meta = conn.execute(
            """
            SELECT bad_rows, total_rows, duplicate_rows
            FROM datasets
            WHERE id = ?
            """,
            (dataset_id,),
        ).fetchone()
        if meta is None:
            return None

        txn_rows = conn.execute(
            """
            SELECT txn_id, paid_at_ts, paid_at_str, from_account,
                   to_account, amount_text, status
            FROM transactions
            WHERE dataset_id = ?
            ORDER BY paid_at_ts ASC, txn_id ASC
            """,
            (dataset_id,),
        ).fetchall()

    success_payments: list[Payment] = []
    non_success_statuses: dict[str, str] = {}

    for row in txn_rows:
        status = row["status"]
        if status.upper() != "SUCCESS":
            non_success_statuses[row["txn_id"]] = status
            continue
        success_payments.append(
            Payment(
                txn_id=row["txn_id"],
                paid_at_ts=int(row["paid_at_ts"]),
                paid_at_str=row["paid_at_str"],
                from_account=row["from_account"],
                to_account=row["to_account"],
                amount=Decimal(row["amount_text"]),
                status="SUCCESS",
            )
        )

    timestamps = [p.paid_at_ts for p in success_payments]
    success_by_id = {p.txn_id: p for p in success_payments}
    return ParsedDataset(
        success_payments=success_payments,
        success_timestamps=timestamps,
        success_by_id=success_by_id,
        non_success_statuses=non_success_statuses,
        bad_rows=int(meta["bad_rows"]),
        total_rows=int(meta["total_rows"]),
        duplicate_rows=int(meta["duplicate_rows"]),
    )


def ensure_default_dataset(db_path: str | Path, default_csv_path: str | Path) -> int | None:
    """Seed SQLite with the default CSV if no datasets exist yet."""
    existing = list_datasets(db_path)
    if existing:
        return int(existing[0]["id"])

    csv_path = Path(default_csv_path)
    if not csv_path.is_file():
        return None

    dataset = parse_transactions_file(csv_path)
    return save_dataset(db_path, csv_path.name, dataset)


class SQLiteStore:
    """SQLite storage backend matching the ClickHouseStore interface."""

    backend_name = "sqlite"

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    def init_db(self) -> None:
        init_db(self.db_path)

    def save_dataset(self, name: str, dataset: ParsedDataset) -> int:
        return save_dataset(self.db_path, name, dataset)

    def list_datasets(self) -> list[dict[str, object]]:
        return list_datasets(self.db_path)

    def load_dataset(self, dataset_id: int) -> ParsedDataset | None:
        return load_dataset(self.db_path, dataset_id)

    def ensure_default_dataset(self, default_csv_path: str | Path) -> int | None:
        return ensure_default_dataset(self.db_path, default_csv_path)


def get_store(db_path: str | Path) -> SQLiteStore | object:
    """Return ClickHouseStore when configured via DB_BACKEND/CLICKHOUSE_HOST, else SQLiteStore."""
    import os

    backend = os.environ.get("DB_BACKEND", "").strip().lower()
    if backend == "clickhouse" or (not backend and os.environ.get("CLICKHOUSE_HOST", "").strip()):
        from .clickhouse_db import ClickHouseStore

        return ClickHouseStore.from_env()
    return SQLiteStore(db_path)
