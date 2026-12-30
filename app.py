"""FastAPI web server and REST API for Money Trail."""

from __future__ import annotations

import io
import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from money_trail.ai_agent import answer_trail_question, discover_trails_with_qwen
from money_trail.db import SQLiteStore, get_store
from money_trail.engine import (
    ParsedDataset,
    TrailLookupError,
    compute_trail,
    parse_transactions_csv,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DEFAULT_DB_PATH = Path(os.environ.get("TRAIL_DB_PATH", str(BASE_DIR / "trail.db")))
DEFAULT_CSV_PATH = Path(
    os.environ.get("TRAIL_DEFAULT_CSV", str(BASE_DIR / "data" / "transactions.csv"))
)


def _load_dotenv_if_present(env_path: Path) -> None:
    """Populate os.environ from a local .env file without external dependencies."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


_load_dotenv_if_present(BASE_DIR / ".env")


class AiAskRequest(BaseModel):
    dataset_id: int | None = None
    question: str


def create_app(
    db_path: Path | str | None = None,
    default_csv_path: Path | str = DEFAULT_CSV_PATH,
    store: object | None = None,
) -> FastAPI:
    """Application factory supporting ClickHouse (via env/store) and isolated SQLite paths."""
    resolved_csv = Path(default_csv_path)
    if store is not None:
        active_store = store
    elif db_path is not None:
        active_store = SQLiteStore(Path(db_path))
    else:
        active_store = get_store(DEFAULT_DB_PATH)
    dataset_cache: dict[int, ParsedDataset] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        active_store.init_db()
        seeded_id = active_store.ensure_default_dataset(resolved_csv)
        if seeded_id is not None and seeded_id not in dataset_cache:
            loaded = active_store.load_dataset(seeded_id)
            if loaded is not None:
                dataset_cache[seeded_id] = loaded
        yield

    application = FastAPI(
        title="Money Trail",
        description="Trace downstream accounts and payments from a starting payment ID.",
        lifespan=lifespan,
    )

    if STATIC_DIR.is_dir():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    def _get_dataset_or_404(dataset_id: int | None) -> tuple[int, ParsedDataset]:
        if dataset_id is None:
            datasets = active_store.list_datasets()
            if not datasets:
                raise HTTPException(
                    status_code=404,
                    detail="No payment dataset is loaded yet. Please upload a CSV file first.",
                )
            dataset_id = int(datasets[0]["id"])

        cached = dataset_cache.get(dataset_id)
        if cached is not None:
            return dataset_id, cached

        loaded = active_store.load_dataset(dataset_id)
        if loaded is None:
            raise HTTPException(
                status_code=404,
                detail=f"Dataset #{dataset_id} was not found.",
            )
        dataset_cache[dataset_id] = loaded
        return dataset_id, loaded

    @application.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(
            str(STATIC_DIR / "index.html"),
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    @application.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "database": getattr(active_store, "backend_name", "sqlite")}

    @application.get("/api/datasets")
    async def get_datasets() -> dict[str, object]:
        return {"datasets": active_store.list_datasets(), "database": getattr(active_store, "backend_name", "sqlite")}

    @application.post("/api/datasets/upload")
    async def upload_dataset(file: UploadFile = File(...)) -> dict[str, object]:
        if not file.filename:
            raise HTTPException(status_code=400, detail="Please choose a CSV file to upload.")

        raw_bytes = await file.read()
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(
                status_code=400,
                detail="File must be UTF-8 encoded CSV text.",
            ) from exc

        try:
            dataset = parse_transactions_csv(io.StringIO(text, newline=""))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        dataset_id = active_store.save_dataset(file.filename, dataset)
        dataset_cache[dataset_id] = dataset
        datasets = active_store.list_datasets()
        created_meta = next((d for d in datasets if int(d["id"]) == dataset_id), None)
        return {
            "dataset": created_meta,
            "message": f"Loaded '{file.filename}' ({len(dataset.success_payments)} SUCCESS payments, {dataset.bad_rows} bad rows skipped).",
        }

    @application.get("/api/datasets/{dataset_id}/samples")
    async def get_sample_ids(dataset_id: int) -> dict[str, object]:
        _, dataset = _get_dataset_or_404(dataset_id)
        success_ids = []
        if "T753254" in dataset.success_by_id:
            success_ids.append("T753254")
        for payment in dataset.success_payments:
            if payment.txn_id not in success_ids:
                success_ids.append(payment.txn_id)
            if len(success_ids) >= 5:
                break

        non_success_ids = list(dataset.non_success_statuses.keys())[:3]
        return {
            "success_ids": success_ids,
            "non_success_ids": non_success_ids,
        }

    @application.get("/api/trail/{txn_id}")
    async def get_trail(
        txn_id: str,
        dataset_id: int | None = Query(default=None),
    ) -> dict[str, object]:
        resolved_id, dataset = _get_dataset_or_404(dataset_id)
        try:
            result = compute_trail(dataset, txn_id)
        except TrailLookupError as exc:
            status_code = 404 if exc.code == "NOT_FOUND" else 400
            raise HTTPException(status_code=status_code, detail=exc.message) from exc

        payload = result.to_api_dict()
        payload["dataset_id"] = resolved_id
        return payload

    @application.post("/api/ai/discover")
    async def ai_discover_trails(
        dataset_id: int | None = Query(default=None),
    ) -> dict[str, object]:
        resolved_id, dataset = _get_dataset_or_404(dataset_id)
        try:
            result = discover_trails_with_qwen(dataset)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Ollama is unreachable at 127.0.0.1:11434 ({exc}). Ensure Ollama is running.",
            ) from exc
        result["dataset_id"] = resolved_id
        return result

    @application.post("/api/ai/ask")
    async def ai_ask_trails(body: AiAskRequest) -> dict[str, object]:
        resolved_id, dataset = _get_dataset_or_404(body.dataset_id)
        try:
            result = answer_trail_question(dataset, body.question)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Ollama is unreachable at 127.0.0.1:11434 ({exc}). Ensure Ollama is running.",
            ) from exc
        result["dataset_id"] = resolved_id
        return result

    return application


app = create_app()
