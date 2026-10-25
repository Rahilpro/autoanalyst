"""REST API. Set AA_API_KEY to require an `X-API-Key` header on every call except /health."""

from __future__ import annotations

import hmac
import os
import re
import sqlite3
import tempfile
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import store
from .config import Settings
from .llm import BudgetExceededError, ConfigError
from .pipeline import DEFAULT_GOAL, load_run, refresh_report, run_dir, run_pipeline

RUN_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
ALLOWED_SUFFIX = {".csv", ".tsv", ".txt", ".parquet"}


class Decision(BaseModel):
    reviewer: str
    comment: str = ""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    app = FastAPI(title="AutoAnalyst", version="0.1.0")

    def auth(x_api_key: str | None = Header(default=None)) -> None:
        expected = os.environ.get("AA_API_KEY")
        if expected and not hmac.compare_digest(x_api_key or "", expected):
            raise HTTPException(401, "invalid or missing API key")

    def valid_id(run_id: str) -> str:
        if not RUN_ID.fullmatch(run_id):
            raise HTTPException(400, "malformed run id")
        if store.get_run(settings.db_path, run_id) is None:
            raise HTTPException(404, "run not found")
        return run_id

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "provider": settings.provider}

    @app.post("/analyze", dependencies=[Depends(auth)])
    def analyze(file: UploadFile = File(...), goal: str = Form(DEFAULT_GOAL)) -> dict:
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in ALLOWED_SUFFIX:
            raise HTTPException(415, f"unsupported file type '{suffix}'")
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "file too large (limit 25 MB)")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / Path(file.filename).name  # basename only: no path traversal
            path.write_bytes(data)
            try:
                run = run_pipeline(path, settings, goal=goal[:500])
            except ConfigError as exc:
                raise HTTPException(503, str(exc)) from exc
            except BudgetExceededError as exc:
                raise HTTPException(402, str(exc)) from exc
            except ValueError as exc:  # validation errors are the caller's problem
                raise HTTPException(422, str(exc)) from exc
        v = run["verification"]
        return {"run_id": run["run_id"], "status": run["status"], "score": v["score"], "unsupported": v["unsupported"],
                "review_reasons": run["review_reasons"], "cost_usd": run["usage"]["cost_usd"]}

    @app.get("/runs", dependencies=[Depends(auth)])
    def runs(limit: int = 50) -> list[dict]:
        return store.list_runs(settings.db_path, min(max(limit, 1), 200))

    @app.get("/runs/{run_id}", dependencies=[Depends(auth)])
    def run_detail(run_id: str) -> dict:
        valid_id(run_id)
        run = load_run(settings, run_id)
        if run is None:
            raise HTTPException(404, "run artifacts missing")
        return {k: run[k] for k in ("run_id", "status", "dataset", "goal", "narrative", "verification",
                                    "review_reasons", "usage", "stage_timings")}

    @app.get("/runs/{run_id}/report", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def report(run_id: str) -> str:
        valid_id(run_id)
        return (run_dir(settings, run_id) / "report.html").read_text()

    @app.get("/runs/{run_id}/audit", dependencies=[Depends(auth)])
    def audit(run_id: str) -> list[dict]:
        return store.get_audit(settings.db_path, valid_id(run_id))

    @app.get("/reviews/pending", dependencies=[Depends(auth)])
    def pending() -> list[dict]:
        return store.pending_reviews(settings.db_path)

    def _decide(run_id: str, decision: str, body: Decision) -> dict:
        valid_id(run_id)
        try:
            store.decide(settings.db_path, run_id, decision, body.reviewer, body.comment)
        except store.ReviewConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except sqlite3.Error as exc:
            raise HTTPException(503, "review decision could not be saved") from exc
        try:
            refresh_report(settings, run_id)
        except OSError as exc:
            raise HTTPException(500, "decision was saved, but report refresh failed") from exc
        return {"run_id": run_id, "status": decision}

    @app.post("/reviews/{run_id}/approve", dependencies=[Depends(auth)])
    def approve(run_id: str, body: Decision) -> dict:
        return _decide(run_id, "approved", body)

    @app.post("/reviews/{run_id}/reject", dependencies=[Depends(auth)])
    def reject(run_id: str, body: Decision) -> dict:
        return _decide(run_id, "rejected", body)

    return app


app = create_app()
