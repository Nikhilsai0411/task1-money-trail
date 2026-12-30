# Task 1: Money Trail

Traces all downstream accounts and payments reachable from a starting payment ID (`start_txn_id`) over time, with both a CLI tool and an offline-capable FastAPI + SQLite/ClickHouse + interactive SVG web application.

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

## Database Configuration (ClickHouse or SQLite)

Task 1 supports **ClickHouse** (`money_trail/clickhouse_db.py`, `MergeTree` tables via `clickhouse-connect`) as well as **SQLite** (`money_trail/db.py`).
- By default (when `CLICKHOUSE_HOST` is not set), it runs locally using SQLite (`trail.db`).
- To switch to ClickHouse, copy `.env.example` to `.env` and fill in your ClickHouse server or ClickHouse Cloud settings:
  - **Docker / WSL local ClickHouse:**
    ```bash
    docker run -d --name clickhouse -p 8123:8123 -p 9000:9000 clickhouse/clickhouse-server
    ```
    Then set `DB_BACKEND=clickhouse`, `CLICKHOUSE_HOST=localhost`, `CLICKHOUSE_PORT=8123`.
  - **ClickHouse Cloud:** set `DB_BACKEND=clickhouse`, `CLICKHOUSE_HOST=<your-host>.clickhouse.cloud`, `CLICKHOUSE_PORT=8443`, `CLICKHOUSE_SECURE=true`, `CLICKHOUSE_USER=default`, `CLICKHOUSE_PASSWORD=<your-password>`.
- Verify the active database at `GET /api/health` (`"database": "clickhouse"` or `"sqlite"`).

## Run the Web App (Offline)

Start the FastAPI server locally:

```bash
uvicorn app:app --reload --port 8000
```

Open `http://127.0.0.1:8000` in your browser.
- On startup, SQLite (`trail.db`) is initialized and automatically seeded with `data/transactions.csv` if no dataset is stored yet.
- Enter a starting payment ID (such as `T753254`), click a quick-test ID chip, or upload a new CSV file directly from the header.
- **Progressive layer-by-layer graph:** Trails start at **Layer 0** (Origin `S`). Click Layer 0 to reveal Layer 1, click Layer 1 to reveal Layer 2, and so on—or use the layer stepper bar (`L0..Ln`, **Reset to L0**, **Expand All**).
- **Simplify & Strong vs Weak links:** Parallel payments between the same two accounts collapse into one weighted edge (**Grouped Edges**), every edge is scored `strong` / `medium` / `weak` by amount share, time proximity, and layer depth, and **Hide Weak** filters out low-share/slow noise.
- **Possible Suspect Accounts:** Ranked table and node badges (`STRONG`, `MEDIUM`, `WEAK`) scoring pass-through ratio, hop speed, fan-out splits, convergence, and return-to-origin cycles from the transaction data.
- Click any node or edge in the SVG graph to inspect layers, amounts, timestamps, incoming/outgoing payments, and return-to-origin (`S`) edges.
- Optionally click **AI Identify Trails** or use **Ask AI** (powered by local Ollama `qwen2.5:1.5b` at `http://127.0.0.1:11434/api/chat`, configurable via `OLLAMA_MODEL` / `OLLAMA_URL`) to surface notable trails and ask plain-English questions over verified `compute_trail` facts.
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
- Candidate trail analyzer (`money_trail/analyzer.py`) and AI endpoints (`POST /api/ai/discover`, `POST /api/ai/ask`) including `503` handling when Ollama is offline.

## Main Design Choices & Why

1. **Chronological timestamp-batched sweep (`money_trail/engine.py`)**:
   - After sorting valid `SUCCESS` rows by `(paid_at_ts, txn_id)`, trail propagation runs in a single $O(N)$ pass grouped by timestamp batch.
   - Batching per second guarantees same-second payments never chain onto one another, while ensuring `min_layer` and `first_received_at` stay exact even when a faster-hop path arrives at a later timestamp than an earlier multi-hop path.
   - Using integer epoch seconds and `Decimal` amounts keeps 100,000-row runs around ~1 second without floating-point accumulation errors.
2. **Two-stage AI trail discovery & Q&A (`money_trail/analyzer.py`, `money_trail/ai_agent.py`)**:
   - Rather than feeding 100,000 raw CSV rows to an LLM, `summarize_candidate_trails` selects top diverse seeds in $O(N \log N)$ and computes exact `compute_trail()` metrics first.
   - Pattern/risk tags are computed deterministically and `qwen2.5:1.5b` generates grounded summaries constrained by JSON Schema (`format`) to only real `start_txn_id`s, while core `trail.py` and `/api/trail/{txn_id}` remain 100% deterministic.
3. **Dual storage backend (`money_trail/clickhouse_db.py`, `money_trail/db.py`, `app.py`)**:
   - `ClickHouseStore` uses `MergeTree` tables ordered by `(dataset_id, paid_at_ts, txn_id)` so chronological scans stream in sort order, while `SQLiteStore` provides zero-config local persistence when no ClickHouse server is running.
   - Parsed datasets are cached in memory for instant repeated queries from the web UI.
4. **Zero-dependency SVG frontend (`static/`)**:
   - Built with vanilla HTML/CSS/JS and custom SVG rendering rather than external CDN graph libraries so the web app works reliably offline with no Node build step.

## Known Limitations & What Could Break

- **Timestamp format**: Valid dates are parsed using `%Y-%m-%d %H:%M:%S` and `%Y-%m-%dT%H:%M:%S`. Other valid date formats (e.g., `DD/MM/YYYY` or timezone offsets) are currently counted as `bad_rows`.
- **Ollama availability for AI endpoints**: Core CLI (`trail.py`) and graph tracing (`/api/trail/{txn_id}`) work with zero AI dependencies, while `/api/ai/discover` and `/api/ai/ask` require local Ollama with `qwen2.5:1.5b` running (returning `503` otherwise).
- **Single-process in-memory dataset cache**: The FastAPI process caches loaded datasets in memory per worker; running multiple Uvicorn workers without sticky caching would reload from SQLite per worker.
- **Very dense graphs in the browser**: While the engine computes 100,000-row trails in ~1 second, rendering thousands of simultaneous SVG edges in a single browser view would become visually crowded without pagination or subgraph filtering.
