"""ClickHouse persistence layer using MergeTree tables via clickhouse-connect."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import clickhouse_connect

from .engine import ParsedDataset, Payment, parse_transactions_file

SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True, slots=True)
class ClickHouseConfig:
    """Connection configuration for ClickHouse Server or ClickHouse Cloud."""

    host: str
    port: int
    username: str
    password: str
    database: str
    secure: bool

    @classmethod
    def from_env(cls) -> "ClickHouseConfig":
        host = os.environ.get("CLICKHOUSE_HOST", "localhost").strip() or "localhost"
        port_raw = os.environ.get("CLICKHOUSE_PORT", "").strip()
        secure_raw = os.environ.get("CLICKHOUSE_SECURE", "").strip().lower()

        if port_raw:
            port = int(port_raw)
        else:
            port = 8443 if secure_raw in ("1", "true", "yes") else 8123

        if secure_raw in ("1", "true", "yes"):
            secure = True
        elif secure_raw in ("0", "false", "no"):
            secure = False
        else:
            secure = port == 8443

        database = os.environ.get("CLICKHOUSE_DATABASE", "money_trail").strip() or "money_trail"
        if not SAFE_IDENT_RE.match(database):
            raise ValueError(f"Invalid ClickHouse database identifier: {database!r}")

        return cls(
            host=host,
            port=port,
            username=os.environ.get("CLICKHOUSE_USER", "default").strip() or "default",
            password=os.environ.get("CLICKHOUSE_PASSWORD", ""),
            database=database,
            secure=secure,
        )


class ClickHouseStore:
    """ClickHouse storage backend implementing the same API as SQLiteStore."""

    backend_name = "clickhouse"

    def __init__(self, config: ClickHouseConfig, client: Any | None = None) -> None:
        self.config = config
        self._client = client

    @classmethod
    def from_env(cls) -> "ClickHouseStore":
        return cls(ClickHouseConfig.from_env())

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = clickhouse_connect.get_client(
                host=self.config.host,
                port=self.config.port,
                username=self.config.username,
                password=self.config.password,
                secure=self.config.secure,
            )
        return self._client

    def init_db(self) -> None:
        """Create database and MergeTree tables if they do not exist."""
        db = self.config.database
        client = self._get_client()
        client.command(f"CREATE DATABASE IF NOT EXISTS {db}")
        client.command(
            f"""
            CREATE TABLE IF NOT EXISTS {db}.datasets (
                id UInt64,
                name String,
                bad_rows UInt64,
                total_rows UInt64,
                duplicate_rows UInt64,
                valid_success_count UInt64,
                created_at String
            )
            ENGINE = MergeTree()
            ORDER BY id
            """
        )
        client.command(
            f"""
            CREATE TABLE IF NOT EXISTS {db}.transactions (
                dataset_id UInt64,
                txn_id String,
                paid_at_ts Int64,
                paid_at_str String,
                from_account String,
                to_account String,
                amount_text String,
                status LowCardinality(String)
            )
            ENGINE = MergeTree()
            ORDER BY (dataset_id, paid_at_ts, txn_id)
            """
        )

    def save_dataset(self, name: str, dataset: ParsedDataset) -> int:
        """Persist a ParsedDataset into ClickHouse and return its dataset ID."""
        self.init_db()
        db = self.config.database
        client = self._get_client()

        max_res = client.query(f"SELECT coalesce(max(id), 0) FROM {db}.datasets")
        current_max = int(max_res.result_rows[0][0]) if max_res.result_rows else 0
        dataset_id = current_max + 1
        created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        client.insert(
            f"{db}.datasets",
            [
                [
                    dataset_id,
                    name,
                    int(dataset.bad_rows),
                    int(dataset.total_rows),
                    int(dataset.duplicate_rows),
                    int(len(dataset.success_payments)),
                    created_at,
                ]
            ],
            column_names=[
                "id",
                "name",
                "bad_rows",
                "total_rows",
                "duplicate_rows",
                "valid_success_count",
                "created_at",
            ],
        )

        txn_rows: list[list[object]] = [
            [
                dataset_id,
                p.txn_id,
                int(p.paid_at_ts),
                p.paid_at_str,
                p.from_account,
                p.to_account,
                str(p.amount),
                "SUCCESS",
            ]
            for p in dataset.success_payments
        ]
        for txn_id, status in dataset.non_success_statuses.items():
            txn_rows.append([dataset_id, txn_id, 0, "", "", "", "0", status])

        if txn_rows:
            client.insert(
                f"{db}.transactions",
                txn_rows,
                column_names=[
                    "dataset_id",
                    "txn_id",
                    "paid_at_ts",
                    "paid_at_str",
                    "from_account",
                    "to_account",
                    "amount_text",
                    "status",
                ],
            )

        return dataset_id

    def list_datasets(self) -> list[dict[str, object]]:
        """Return metadata for all stored datasets, newest first."""
        self.init_db()
        db = self.config.database
        client = self._get_client()
        res = client.query(
            f"""
            SELECT id, name, bad_rows, total_rows, duplicate_rows,
                   valid_success_count, created_at
            FROM {db}.datasets
            ORDER BY id DESC
            """
        )
        return [
            {
                "id": int(row[0]),
                "name": str(row[1]),
                "bad_rows": int(row[2]),
                "total_rows": int(row[3]),
                "duplicate_rows": int(row[4]),
                "valid_success_count": int(row[5]),
                "created_at": str(row[6]),
            }
            for row in res.result_rows
        ]

    def load_dataset(self, dataset_id: int) -> ParsedDataset | None:
        """Load a ParsedDataset from ClickHouse by dataset ID."""
        self.init_db()
        db = self.config.database
        client = self._get_client()

        meta_res = client.query(
            f"""
            SELECT bad_rows, total_rows, duplicate_rows
            FROM {db}.datasets
            WHERE id = {{dataset_id:UInt64}}
            LIMIT 1
            """,
            parameters={"dataset_id": int(dataset_id)},
        )
        if not meta_res.result_rows:
            return None

        bad_rows, total_rows, duplicate_rows = meta_res.result_rows[0]
        txn_res = client.query(
            f"""
            SELECT txn_id, paid_at_ts, paid_at_str, from_account,
                   to_account, amount_text, status
            FROM {db}.transactions
            WHERE dataset_id = {{dataset_id:UInt64}}
            ORDER BY paid_at_ts ASC, txn_id ASC
            """,
            parameters={"dataset_id": int(dataset_id)},
        )

        success_payments: list[Payment] = []
        non_success_statuses: dict[str, str] = {}

        for row in txn_res.result_rows:
            txn_id = str(row[0])
            status = str(row[6])
            if status.upper() != "SUCCESS":
                non_success_statuses[txn_id] = status
                continue
            success_payments.append(
                Payment(
                    txn_id=txn_id,
                    paid_at_ts=int(row[1]),
                    paid_at_str=str(row[2]),
                    from_account=str(row[3]),
                    to_account=str(row[4]),
                    amount=Decimal(str(row[5])),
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
            bad_rows=int(bad_rows),
            total_rows=int(total_rows),
            duplicate_rows=int(duplicate_rows),
        )

    def ensure_default_dataset(self, default_csv_path: str | Path) -> int | None:
        """Seed ClickHouse with the default CSV if no datasets exist yet."""
        existing = self.list_datasets()
        if existing:
            return int(existing[0]["id"])

        csv_path = Path(default_csv_path)
        if not csv_path.is_file():
            return None

        dataset = parse_transactions_file(csv_path)
        return self.save_dataset(csv_path.name, dataset)
