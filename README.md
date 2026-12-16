# Task 1: Money Trail

Traces all downstream accounts and payments reachable from a starting payment ID (`start_txn_id`) over time, with both a CLI tool and an offline-capable FastAPI + SQLite + interactive SVG web application.

## Setup

Create and activate a virtual environment, then install dependencies:

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

## Run the CLI

```bash
python trail.py --file data/transactions.csv --start T753254 --out result.json
```

If the starting payment ID does not exist or its status is not `SUCCESS`, the CLI exits with status `1` and prints a clear error message to `stderr` without writing an output file.

## Run the Web App (Offline)

Start the FastAPI server locally:

```bash
uvicorn app:app --reload --port 8000
```

Open `http://127.0.0.1:8000` in your browser.
- On startup, SQLite (`trail.db`) is initialized and automatically seeded with `data/transactions.csv` if no dataset is stored yet.
- Enter a starting payment ID (such as `T753254`), click a quick-test ID chip, or upload a new CSV file directly from the header.
- Click any node or edge in the SVG graph to inspect layers, amounts, timestamps, incoming/outgoing payments, and return-to-origin (`S`) edges.
- All HTML, CSS, and JavaScript assets are served locally—no internet connection or external CDNs are required.

## Run Automated Tests

```bash
pytest -v
```

The test suite verifies:
- Exact structural and value match against `data/expected_result.json` starting from `T753254`.
- CLI execution and error handling for missing and `FAILED` starting payment IDs.
- Strict timestamp ordering (same-second and pre-receipt payments excluded).
- Return-to-origin (`S`) payments included in `payment_ids` without listing or following `S`.
- Shortest strictly-time-increasing `layer` propagation when a later shortcut arrives with fewer hops.
- Duplicate `txn_id` deduplication and `bad_rows` counting.
- 100,000-row parse + trail computation well under the 30-second budget.
- FastAPI + SQLite endpoints and offline HTML verification.

## Main Design Choices & Why

1. **Chronological timestamp-batched sweep (`money_trail/engine.py`)**:
   - After sorting valid `SUCCESS` rows by `(paid_at_ts, txn_id)`, trail propagation runs in a single $O(N)$ pass grouped by timestamp batch.
   - Batching per second guarantees same-second payments never chain onto one another, while ensuring `min_layer` and `first_received_at` stay exact even when a faster-hop path arrives at a later timestamp than an earlier multi-hop path.
   - Using integer epoch seconds and `Decimal` amounts keeps 100,000-row runs around ~1 second without floating-point accumulation errors.
2. **SQLite persistence + in-memory cache (`money_trail/db.py`, `app.py`)**:
   - Uploaded and default datasets are persisted in SQLite (`trail.db`) with an index on `(dataset_id, paid_at_ts, txn_id)`, requiring zero external database server setup.
   - Parsed datasets are cached in memory for instant repeated queries from the web UI.
3. **Zero-dependency SVG frontend (`static/`)**:
   - Built with vanilla HTML/CSS/JS and custom SVG rendering rather than external CDN graph libraries so the web app works reliably offline with no Node build step.

## Known Limitations & What Could Break

- **Timestamp format**: Valid dates are parsed using `%Y-%m-%d %H:%M:%S` and `%Y-%m-%dT%H:%M:%S`. Other valid date formats (e.g., `DD/MM/YYYY` or timezone offsets) are currently counted as `bad_rows`.
- **Single-process in-memory dataset cache**: The FastAPI process caches loaded datasets in memory per worker; running multiple Uvicorn workers without sticky caching would reload from SQLite per worker.
- **Very dense graphs in the browser**: While the engine computes 100,000-row trails in ~1 second, rendering thousands of simultaneous SVG edges in a single browser view would become visually crowded without pagination or subgraph filtering.
