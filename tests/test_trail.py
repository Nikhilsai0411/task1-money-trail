"""Automated tests for Money Trail parsing, graph logic, CLI, API, and 100k performance."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import create_app
from money_trail.engine import (
    TrailLookupError,
    compute_trail,
    parse_transactions_csv,
    parse_transactions_file,
)
from trail import main as cli_main

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CSV = PROJECT_ROOT / "data" / "transactions.csv"
EXPECTED_JSON = PROJECT_ROOT / "data" / "expected_result.json"


def test_matches_expected_result_exact() -> None:
    dataset = parse_transactions_file(SAMPLE_CSV)
    result = compute_trail(dataset, "T753254")
    expected = json.loads(EXPECTED_JSON.read_text(encoding="utf-8"))
    assert result.to_expected_dict() == expected


def test_cli_writes_expected_json_and_handles_errors(tmp_path: Path, capsys) -> None:
    out_file = tmp_path / "result.json"
    exit_code = cli_main(
        ["--file", str(SAMPLE_CSV), "--start", "T753254", "--out", str(out_file)]
    )
    assert exit_code == 0
    actual = json.loads(out_file.read_text(encoding="utf-8"))
    expected = json.loads(EXPECTED_JSON.read_text(encoding="utf-8"))
    assert actual == expected

    # Missing payment ID
    bad_out = tmp_path / "missing.json"
    exit_missing = cli_main(
        ["--file", str(SAMPLE_CSV), "--start", "T999999", "--out", str(bad_out)]
    )
    assert exit_missing == 1
    assert not bad_out.exists()
    assert "not found" in capsys.readouterr().err.lower()

    # Non-SUCCESS payment ID
    exit_failed = cli_main(
        ["--file", str(SAMPLE_CSV), "--start", "T630759", "--out", str(bad_out)]
    )
    assert exit_failed == 1
    assert "FAILED" in capsys.readouterr().err


def test_same_second_and_prior_payments_are_excluded() -> None:
    rows = [
        "txn_id,paid_at,from_account,to_account,amount,status",
        "T1,2025-03-05 10:00:00,S,A,100.00,SUCCESS",
        "T2,2025-03-05 09:59:59,A,BEFORE,50.00,SUCCESS",
        "T3,2025-03-05 10:00:00,A,SAME_SEC,50.00,SUCCESS",
        "T4,2025-03-05 10:00:01,A,AFTER,50.00,SUCCESS",
        "T5,2025-03-05 10:05:00,OUTSIDER,A,999.00,SUCCESS",
    ]
    dataset = parse_transactions_csv(rows)
    result = compute_trail(dataset, "T1")

    assert result.payment_ids == ["T1", "T4"]
    assert result.accounts == [
        {
            "account": "A",
            "layer": 1,
            "first_received_at": "2025-03-05 10:00:00",
            "received_total": 100.0,
        },
        {
            "account": "AFTER",
            "layer": 2,
            "first_received_at": "2025-03-05 10:00:01",
            "received_total": 50.0,
        },
    ]


def test_return_to_start_account_included_but_not_followed() -> None:
    rows = [
        "txn_id,paid_at,from_account,to_account,amount,status",
        "T1,2025-03-05 10:00:00,S,A,500.00,SUCCESS",
        "T2,2025-03-05 10:10:00,A,S,200.00,SUCCESS",
        "T3,2025-03-05 10:20:00,S,Z,150.00,SUCCESS",
    ]
    dataset = parse_transactions_csv(rows)
    result = compute_trail(dataset, "T1")

    assert result.payment_ids == ["T1", "T2"]
    assert [a["account"] for a in result.accounts] == ["A"]
    assert any(e.txn_id == "T2" and e.is_return_to_start for e in result.edges)


def test_minimum_layer_respects_strict_time_order() -> None:
    # S -> A (t=10, L1) -> B (t=11, L2) -> C (t=12, L3)
    # Later shortcut S -> D (t=10 -> skipped, let's do A -> C at t=14 giving C layer 2!)
    # Outgoing C -> E at t=13 must still use L3 (giving L4), whereas C -> F at t=15 uses L2 (giving L3).
    rows = [
        "txn_id,paid_at,from_account,to_account,amount,status",
        "T0,2025-03-05 10:00:00,S,A,1000,SUCCESS",
        "T1,2025-03-05 10:00:10,A,B,500,SUCCESS",
        "T2,2025-03-05 10:00:12,B,C,250,SUCCESS",
        "T3,2025-03-05 10:00:13,C,E,100,SUCCESS",
        "T4,2025-03-05 10:00:14,A,C,200,SUCCESS",
        "T5,2025-03-05 10:00:15,C,F,100,SUCCESS",
    ]
    dataset = parse_transactions_csv(rows)
    result = compute_trail(dataset, "T0")

    by_account = {item["account"]: item for item in result.accounts}
    assert by_account["C"]["layer"] == 2
    assert by_account["C"]["first_received_at"] == "2025-03-05 10:00:12"
    assert by_account["C"]["received_total"] == 450.0
    assert by_account["E"]["layer"] == 4
    assert by_account["F"]["layer"] == 3


def test_bad_rows_and_duplicate_txn_ids() -> None:
    rows = [
        "txn_id,paid_at,from_account,to_account,amount,status",
        "T1,2025-03-05 10:00:00,S,A,\"1,250.50\",SUCCESS",
        "T1,2025-03-05 10:00:00,S,A,\"1,250.50\",SUCCESS",
        "T2,2025-03-05 10:05:00,A,B,300.00,SUCCESS",
        "T3,2025-02-30 10:00:00,A,B,10.00,SUCCESS",  # invalid calendar date
        "T4,2025-03-05 10:00:00,,B,10.00,SUCCESS",      # missing from_account
        "T5,2025-03-05 10:00:00,A,B,-5.00,SUCCESS",     # negative amount
        "T6,2025-03-05 10:00:00,A,B,abc,SUCCESS",       # non-numeric amount
    ]
    dataset = parse_transactions_csv(rows)
    assert dataset.bad_rows == 4
    assert dataset.duplicate_rows == 1

    result = compute_trail(dataset, "T1")
    assert result.bad_rows == 4
    assert result.accounts[0]["received_total"] == 1250.5


def test_non_success_or_missing_start_raises_clear_error() -> None:
    rows = [
        "txn_id,paid_at,from_account,to_account,amount,status",
        "T_FAIL,2025-03-05 10:00:00,S,A,100,FAILED",
    ]
    dataset = parse_transactions_csv(rows)

    with pytest.raises(TrailLookupError) as exc_fail:
        compute_trail(dataset, "T_FAIL")
    assert exc_fail.value.code == "NOT_SUCCESS"
    assert "FAILED" in exc_fail.value.message

    with pytest.raises(TrailLookupError) as exc_missing:
        compute_trail(dataset, "DOES_NOT_EXIST")
    assert exc_missing.value.code == "NOT_FOUND"


def test_100k_payments_under_30_seconds(tmp_path: Path) -> None:
    csv_path = tmp_path / "hundred_k.csv"
    lines = ["txn_id,paid_at,from_account,to_account,amount,status\n"]
    lines.append("T000000,2025-03-01 00:00:00,AC0,AC1,1000000.00,SUCCESS\n")
    for i in range(1, 100_000):
        day = 1 + (i // 86400)
        rem = i % 86400
        hh = rem // 3600
        mm = (rem % 3600) // 60
        ss = rem % 60
        src = f"AC{(i - 1) % 500 + 1}"
        dst = f"AC{(i % 500) + 1}"
        lines.append(
            f"T{i:06d},2025-03-{day:02d} {hh:02d}:{mm:02d}:{ss:02d},{src},{dst},10.50,SUCCESS\n"
        )
    csv_path.write_text("".join(lines), encoding="utf-8")

    started = time.perf_counter()
    dataset = parse_transactions_file(csv_path)
    result = compute_trail(dataset, "T000000")
    elapsed = time.perf_counter() - started

    assert len(result.payment_ids) == 100_000
    assert elapsed < 30.0, f"100k run took {elapsed:.2f}s (limit: 30s)"


def test_fastapi_endpoints_sqlite_and_offline_html(tmp_path: Path) -> None:
    db_path = tmp_path / "test_trail.db"
    application = create_app(db_path=db_path, default_csv_path=SAMPLE_CSV)

    with TestClient(application) as client:
        # Offline web page and local static assets load with zero external script/stylesheet URLs
        home = client.get("/")
        assert home.status_code == 200
        assert 'src="http' not in home.text and 'href="http' not in home.text
        assert client.get("/static/styles.css").status_code == 200
        assert client.get("/static/app.js").status_code == 200

        # Seeded dataset exists in SQLite
        ds_resp = client.get("/api/datasets")
        assert ds_resp.status_code == 200
        datasets = ds_resp.json()["datasets"]
        assert len(datasets) == 1
        assert datasets[0]["bad_rows"] == 3

        # Valid trail query matches expected_result.json
        trail_resp = client.get("/api/trail/T753254")
        assert trail_resp.status_code == 200
        payload = trail_resp.json()
        expected = json.loads(EXPECTED_JSON.read_text(encoding="utf-8"))
        for key, value in expected.items():
            assert payload[key] == value
        assert payload["start_account"] == "AC1001"
        assert len(payload["edges"]) == len(expected["payment_ids"])

        # Missing & FAILED payment IDs return clear error details
        missing_resp = client.get("/api/trail/UNKNOWN_ID")
        assert missing_resp.status_code == 404
        assert "not found" in missing_resp.json()["detail"].lower()

        failed_resp = client.get("/api/trail/T630759")
        assert failed_resp.status_code == 400
        assert "FAILED" in failed_resp.json()["detail"]

        # Upload new CSV via API and query it
        custom_csv = (
            "txn_id,paid_at,from_account,to_account,amount,status\n"
            "TX1,2025-04-01 08:00:00,SRC,DST,420.00,SUCCESS\n"
            "TX2,2025-04-01 08:05:00,DST,END,100.00,SUCCESS\n"
        )
        upload_resp = client.post(
            "/api/datasets/upload",
            files={"file": ("custom.csv", custom_csv.encode("utf-8"), "text/csv")},
        )
        assert upload_resp.status_code == 200
        new_ds_id = upload_resp.json()["dataset"]["id"]

        custom_trail = client.get(f"/api/trail/TX1?dataset_id={new_ds_id}")
        assert custom_trail.status_code == 200
        assert custom_trail.json()["payment_ids"] == ["TX1", "TX2"]


def test_candidate_trail_analyzer_surfaces_diverse_trails() -> None:
    from money_trail.analyzer import summarize_candidate_trails

    dataset = parse_transactions_file(SAMPLE_CSV)
    candidates = summarize_candidate_trails(dataset, top_k=12)
    assert len(candidates) >= 3
    assert any(int(c["max_layer"]) >= 6 for c in candidates)
    assert any(c["start_txn_id"] == "T753254" and c["max_layer"] == 4 for c in candidates)


def test_ai_discover_and_ask_endpoints(tmp_path: Path, monkeypatch) -> None:
    import httpx

    db_path = tmp_path / "ai_test.db"
    application = create_app(db_path=db_path, default_csv_path=SAMPLE_CSV)

    class FakeResponse:
        def __init__(self, content: dict[str, object]) -> None:
            self._content = content

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return self._content

    def fake_post(url: str, json: dict[str, object], timeout: float) -> FakeResponse:
        if "format" not in json:
            return FakeResponse(
                {
                    "message": {
                        "role": "assistant",
                        "content": "T753254 reaches 6 accounts across 4 layers.",
                    }
                }
            )
        return FakeResponse(
            {
                "message": {
                    "role": "assistant",
                    "content": '{"summaries": [{"start_txn_id": "T753254", "reason": "Starts at AC1001 with 250,000.00 across 4 layers."}]}',
                }
            }
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    with TestClient(application) as client:
        disc = client.post("/api/ai/discover")
        assert disc.status_code == 200
        trails = disc.json()["trails"]
        assert len(trails) == 5
        t75 = next(t for t in trails if t["start_txn_id"] == "T753254")
        assert t75["pattern"] == "high_volume"
        assert t75["risk_level"] == "high"
        assert t75["reason"] == "Starts at AC1001 with 250,000.00 across 4 layers."
        assert t75["metrics"]["max_layer"] == 4

        ask = client.post("/api/ai/ask", json={"question": "Find deep layering trails"})
        assert ask.status_code == 200
        assert "T753254" in ask.json()["referenced_txn_ids"]

        # Verify clean 503 when Ollama is unreachable
        def offline_post(*args, **kwargs):
            raise httpx.ConnectError("Connection refused")

        monkeypatch.setattr(httpx, "post", offline_post)
        down = client.post("/api/ai/discover")
        assert down.status_code == 503


def test_clickhouse_store_mergetree_and_app_integration(monkeypatch) -> None:
    from types import SimpleNamespace
    import clickhouse_connect
    from money_trail.clickhouse_db import ClickHouseConfig, ClickHouseStore

    commands: list[str] = []
    tables: dict[str, list[list[object]]] = {"datasets": [], "transactions": []}

    class FakeClickHouseClient:
        def command(self, sql: str) -> None:
            commands.append(" ".join(sql.split()))

        def insert(self, table: str, rows: list[list[object]], column_names: list[str]) -> None:
            short = table.split(".")[-1]
            tables[short].extend(rows)

        def query(self, sql: str, parameters: dict[str, object] | None = None):
            norm = " ".join(sql.split())
            if "SELECT coalesce(max(id), 0)" in norm:
                max_id = max((int(r[0]) for r in tables["datasets"]), default=0)
                return SimpleNamespace(result_rows=[[max_id]])
            if "FROM money_trail.datasets ORDER BY id DESC" in norm:
                rows = sorted(tables["datasets"], key=lambda r: int(r[0]), reverse=True)
                return SimpleNamespace(result_rows=rows)
            if "SELECT bad_rows, total_rows, duplicate_rows" in norm:
                did = int((parameters or {})["dataset_id"])
                matched = [r for r in tables["datasets"] if int(r[0]) == did]
                if not matched:
                    return SimpleNamespace(result_rows=[])
                r = matched[0]
                return SimpleNamespace(result_rows=[[r[2], r[3], r[4]]])
            if "FROM money_trail.transactions" in norm:
                did = int((parameters or {})["dataset_id"])
                matched = [r[1:] for r in tables["transactions"] if int(r[0]) == did]
                matched.sort(key=lambda r: (int(r[1]), str(r[0])))
                return SimpleNamespace(result_rows=matched)
            raise AssertionError(f"Unexpected SQL: {norm}")

    fake_client = FakeClickHouseClient()
    monkeypatch.setattr(clickhouse_connect, "get_client", lambda **kwargs: fake_client)
    monkeypatch.setenv("DB_BACKEND", "clickhouse")
    monkeypatch.setenv("CLICKHOUSE_HOST", "localhost")
    monkeypatch.setenv("CLICKHOUSE_DATABASE", "money_trail")

    cfg = ClickHouseConfig.from_env()
    store = ClickHouseStore(cfg)
    assert store.backend_name == "clickhouse"

    application = create_app(default_csv_path=SAMPLE_CSV)
    with TestClient(application) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["database"] == "clickhouse"

        assert any("ENGINE = MergeTree() ORDER BY id" in c for c in commands)
        assert any(
            "ENGINE = MergeTree() ORDER BY (dataset_id, paid_at_ts, txn_id)" in c
            for c in commands
        )

        trail_resp = client.get("/api/trail/T753254")
        assert trail_resp.status_code == 200
        expected = json.loads(EXPECTED_JSON.read_text(encoding="utf-8"))
        for key, value in expected.items():
            assert trail_resp.json()[key] == value


def test_scoring_grouping_and_suspect_ranking() -> None:
    dataset = parse_transactions_file(SAMPLE_CSV)
    result = compute_trail(dataset, "T753254")
    api_payload = result.to_api_dict()

    # Core expected_result.json fields remain intact
    expected = json.loads(EXPECTED_JSON.read_text(encoding="utf-8"))
    for key, value in expected.items():
        assert api_payload[key] == value

    # Suspect ranking identifies fast high-pass-through intermediaries ahead of leaves
    suspects = {s["account"]: s for s in api_payload["suspects"]}
    assert suspects["AC2001"]["suspect_level"] == "strong"
    assert suspects["AC3001"]["suspect_level"] == "strong"
    assert suspects["AC3004"]["suspect_level"] == "weak"
    assert suspects["AC5001"]["suspect_level"] == "weak"
    assert suspects["AC2001"]["suspect_score"] > suspects["AC5001"]["suspect_score"]

    # Edge strength classifies T802812 (120k/270k in 30m) stronger than T224545 (18k/270k next day)
    edges_by_id = {e["txn_id"]: e for e in api_payload["edges"]}
    assert edges_by_id["T802812"]["strength_score"] > edges_by_id["T224545"]["strength_score"]
    assert edges_by_id["T753254"]["strength_label"] == "strong"

    # Parallel-edge grouping collapses duplicate routes when present
    rows = [
        "txn_id,paid_at,from_account,to_account,amount,status",
        "P0,2025-03-05 10:00:00,S,A,1000.00,SUCCESS",
        "P1,2025-03-05 10:05:00,A,B,400.00,SUCCESS",
        "P2,2025-03-05 10:10:00,A,B,500.00,SUCCESS",
        "P3,2025-03-15 10:10:00,A,C,10.00,SUCCESS",
    ]
    ds2 = parse_transactions_csv(rows)
    res2 = compute_trail(ds2, "P0").to_api_dict()
    grouped_ab = next(
        g for g in res2["grouped_edges"] if g["from_account"] == "A" and g["to_account"] == "B"
    )
    assert grouped_ab["txn_count"] == 2
    assert grouped_ab["total_amount"] == 900.0
    assert grouped_ab["strength_label"] == "strong"

    edge_ac = next(e for e in res2["edges"] if e["txn_id"] == "P3")
    assert edge_ac["strength_label"] == "weak"
