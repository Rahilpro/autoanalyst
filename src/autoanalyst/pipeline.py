"""End-to-end orchestration: ingest -> validate -> clean -> profile -> plan -> execute -> narrate ->
verify/repair -> review routing -> report. Data lands in bronze/silver/gold layers on disk."""

from __future__ import annotations

import json
import shutil
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from . import store
from .analysis import execute_steps, plan_steps
from .charts import render_chart
from .config import Settings
from .facts import FactLedger
from .llm import BaseLLM, make_llm
from .logging_utils import get_logger, log
from .narrator import narrate
from .profiling import clean_dataframe, profile, profile_facts, prompt_profile
from .report import render_html, render_markdown
from .validation import Issue, raise_on_errors, validate, validate_clean

logger = get_logger()
DEFAULT_GOAL = "Summarise the most decision-relevant patterns in this dataset."


def read_table(path: Path) -> pd.DataFrame:
    suf = path.suffix.lower()
    if suf in (".csv", ".txt"):
        return pd.read_csv(path, dtype=str)  # text first: the cleaner decides types, so "02134" keeps its zero
    if suf == ".tsv":
        return pd.read_csv(path, sep="\t", dtype=str)
    if suf == ".parquet":
        return pd.read_parquet(path)
    if suf in (".xlsx", ".xls"):
        return pd.read_excel(path)  # needs openpyxl
    raise ValueError(f"Unsupported file type '{suf}' (use csv, tsv, parquet, xlsx)")


@contextmanager
def _stage(timings: dict, name: str):
    t0 = time.perf_counter()
    try:
        yield
    finally:
        timings[name] = round(time.perf_counter() - t0, 3)


def run_dir(settings: Settings, run_id: str) -> Path:
    return settings.data_dir / "gold" / run_id


def run_pipeline(input_path: str | Path, settings: Settings | None = None, *, goal: str = DEFAULT_GOAL,
                 llm: BaseLLM | None = None, repair: bool = True, run_id: str | None = None) -> dict:
    settings = settings or Settings.from_env()
    input_path = Path(input_path)
    llm = llm or make_llm(settings)
    run_id = run_id or time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    timings: dict[str, float] = {}
    db = settings.db_path
    store.add_audit(db, run_id, "system", "run_started", input_path.name)
    t_start = time.perf_counter()
    try:
        with _stage(timings, "ingest"):
            bronze = settings.data_dir / "bronze" / run_id
            bronze.mkdir(parents=True, exist_ok=True)
            shutil.copy(input_path, bronze / input_path.name)
            raw = read_table(bronze / input_path.name)
        with _stage(timings, "validate"):
            issues = validate(raw)
            raise_on_errors(issues)
        with _stage(timings, "clean"):
            clean, cleaning_log = clean_dataframe(raw)
            issues += [Issue("warning", "cleaning", m[len("WARNING: "):]) for m in cleaning_log if m.startswith("WARNING: ")]
            issues += validate_clean(clean)
            silver = settings.data_dir / "silver" / run_id
            silver.mkdir(parents=True, exist_ok=True)
            silver_path = silver / "clean.parquet"
            clean.to_parquet(silver_path, index=False)
        with _stage(timings, "profile"):
            prof = profile(clean, dropped_duplicates=len(raw) - len(clean))
            ledger = FactLedger()
            profile_facts(prof, ledger)
            view = prompt_profile(prof)
            issue_dicts = [asdict(i) for i in issues]
        with _stage(timings, "plan"):
            steps = plan_steps(llm, view, issue_dicts, goal, settings)
        with _stage(timings, "execute"):
            outcomes = execute_steps(steps, silver_path, ledger, llm, view, settings)
        with _stage(timings, "narrate_verify"):
            result = narrate(llm, ledger, issue_dicts, goal, settings, repair=repair)
        verification, raw_verification = result["verification"], result["raw_verification"]

        reasons = []
        if verification.semantic_issues:
            reasons.append(f"{len(verification.semantic_issues)} semantic claim(s) contradicted or uncertain; human review required")
        if verification.unsupported:
            reasons.append(f"{len(verification.unsupported)} number(s) could not be traced to computed results")
        if verification.bad_refs:
            reasons.append("narrative cites non-existent fact ids")
        if verification.score < settings.review_threshold and not verification.unsupported:
            reasons.append(f"verification score {verification.score:.0%} below threshold")
        failed = [o for o in outcomes if not o.ok]
        if failed:
            reasons.append(f"{len(failed)} analysis step(s) failed")
        if not steps:
            reasons.append("no analysis steps were produced")
        if result["fallback"]:
            reasons.append("narrative fell back to template after model output was invalid")
        needs_review = bool(reasons)
        status = "pending_review" if needs_review else "completed"

        gold = run_dir(settings, run_id)
        (gold / "charts").mkdir(parents=True, exist_ok=True)
        charts = []
        for o in outcomes:
            if o.ok and o.chart:
                png = render_chart(o.chart)
                rel = f"charts/{o.id}.png"
                (gold / rel).write_bytes(png)
                charts.append({"step_id": o.id, "file": rel, "title": o.chart.get("title", o.title)})
        usage = llm.totals()
        run = {
            "run_id": run_id, "created_at": time.time(), "dataset": input_path.name, "goal": goal,
            "provider": settings.provider, "model": settings.resolved_model, "status": status,
            "needs_review": needs_review, "review_reasons": reasons, "profile": prof, "issues": issue_dicts,
            "cleaning_log": cleaning_log, "steps": [o.to_dict() for o in outcomes], "facts": ledger.to_list(),
            "narrative": result["narrative"], "verification": verification.to_dict(),
            "raw_verification": raw_verification.to_dict(), "repairs": result["repairs"],
            "fallback": result["fallback"], "charts": charts, "usage": usage, "llm_calls": llm.usage,
            "stage_timings": timings,
        }
        run["stage_timings"]["total"] = round(time.perf_counter() - t_start, 3)
        (gold / "run.json").write_text(json.dumps(run, indent=2, default=str))
        refresh_report(settings, run_id, run=run)
        store.save_run(db, {
            "run_id": run_id, "created_at": run["created_at"], "dataset": run["dataset"], "provider": run["provider"],
            "model": run["model"], "status": status, "score": verification.score, "needs_review": int(needs_review),
            "cost_usd": usage["cost_usd"], "tokens_in": usage["input_tokens"], "tokens_out": usage["output_tokens"],
            "latency_s": run["stage_timings"]["total"], "report_path": str(gold / "report.html"),
            "meta": {"review_reasons": reasons, "verification": {k: v for k, v in run["verification"].items() if k != "checks"}},
        })
        store.add_audit(db, run_id, "system", "run_finished", f"status={status}")
        log(logger, "run_finished", run_id=run_id, status=status, score=round(verification.score, 3),
            cost_usd=usage["cost_usd"], total_s=run["stage_timings"]["total"])
        return run
    except Exception as exc:
        store.save_run(db, {"run_id": run_id, "created_at": time.time(), "dataset": input_path.name,
                            "provider": settings.provider, "model": settings.resolved_model, "status": "failed",
                            "needs_review": 0, "meta": {"error": str(exc)}})
        store.add_audit(db, run_id, "system", "run_failed", str(exc)[:500])
        log(logger, "run_failed", run_id=run_id, error=str(exc)[:300])
        raise


def load_run(settings: Settings, run_id: str) -> dict | None:
    p = run_dir(settings, run_id) / "run.json"
    return json.loads(p.read_text()) if p.exists() else None


def refresh_report(settings: Settings, run_id: str, run: dict | None = None) -> Path:
    """(Re)render report files using the current review status (called after approve/reject)."""
    run = run or load_run(settings, run_id)
    db_run = store.get_run(settings.db_path, run_id)
    review = store.get_review(settings.db_path, run_id)
    if db_run:
        run = {**run, "status": db_run["status"]}
    gold = run_dir(settings, run_id)
    (gold / "run.json").write_text(json.dumps(run, indent=2, default=str))
    (gold / "report.html").write_text(render_html(run, review, gold))
    (gold / "report.md").write_text(render_markdown(run, review, gold))
    return gold / "report.html"
