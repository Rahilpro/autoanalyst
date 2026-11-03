"""End-to-end orchestration: ingest -> validate -> clean -> profile -> plan -> execute -> narrate ->
verify/repair -> review routing -> report. Data lands in bronze/silver/gold layers on disk."""

from __future__ import annotations

import json
import re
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
        # Blank CSV fields are missing; literal category values such as "None" remain text.
        return _read_delimited(path, sep=",")
    if suf == ".tsv":
        return _read_delimited(path, sep="\t")
    if suf == ".parquet":
        return pd.read_parquet(path)
    if suf in (".xlsx", ".xls"):
        return pd.read_excel(path)  # needs openpyxl
    raise ValueError(f"Unsupported file type '{suf}' (use csv, tsv, parquet, xlsx)")


def _read_delimited(path: Path, *, sep: str) -> pd.DataFrame:
    df = pd.read_csv(path, sep=sep, dtype=str, keep_default_na=False, na_values=[""])
    literal_none_rows = {
        col: df.index[df[col].eq("None")].tolist()
        for col in df.columns if df[col].eq("None").any()
    }
    if literal_none_rows:
        df.attrs["literal_none_rows"] = literal_none_rows
    return df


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
                 llm: BaseLLM | None = None, repair: bool = True, run_id: str | None = None,
                 capture_failed_analysis_code: bool = False) -> dict:
    settings = settings or Settings.from_env()
    input_path = Path(input_path)
    run_id = run_id or time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    previous = store.get_run(settings.db_path, run_id)
    previous_manifest = load_run(settings, run_id)
    if ((previous and previous["status"] != "failed") or
            (previous_manifest and previous_manifest.get("status") != "failed")):
        raise ValueError(f"Run id '{run_id}' already exists")
    timings: dict[str, float] = {}
    current_stage = "initialize"
    db = settings.db_path
    store.add_audit(db, run_id, "system", "run_started", input_path.name)
    t_start = time.perf_counter()

    @contextmanager
    def tracked_stage(name: str):
        nonlocal current_stage
        current_stage = name
        with _stage(timings, name):
            yield

    try:
        llm = llm or make_llm(settings)
        with tracked_stage("ingest"):
            bronze = settings.data_dir / "bronze" / run_id
            bronze.mkdir(parents=True, exist_ok=True)
            shutil.copy(input_path, bronze / input_path.name)
            raw = read_table(bronze / input_path.name)
        with tracked_stage("validate"):
            issues = validate(raw)
            raise_on_errors(issues)
        with tracked_stage("clean"):
            clean, cleaning_log = clean_dataframe(raw)
            issues += [Issue("warning", "cleaning", m[len("WARNING: "):]) for m in cleaning_log if m.startswith("WARNING: ")]
            issues += validate_clean(clean)
            silver = settings.data_dir / "silver" / run_id
            silver.mkdir(parents=True, exist_ok=True)
            silver_path = silver / "clean.parquet"
            clean.to_parquet(silver_path, index=False)
        with tracked_stage("profile"):
            prof = profile(clean, dropped_duplicates=len(raw) - len(clean))
            ledger = FactLedger()
            profile_facts(prof, ledger)
            view = prompt_profile(prof)
            pii_columns = {c["name"] for c in prof["columns"] if c["pii_suspected"]}
            issue_dicts = [asdict(i) for i in issues
                           if not any(f"'{column}'" in i.message for column in pii_columns)]
            analysis_path = silver / "analysis.parquet"
            clean.drop(columns=list(pii_columns), errors="ignore").to_parquet(analysis_path, index=False)
        with tracked_stage("plan"):
            steps = plan_steps(llm, view, issue_dicts, goal, settings)
        with tracked_stage("execute"):
            outcomes = execute_steps(steps, analysis_path, ledger, llm, view, settings,
                                     capture_failed_analysis_code=capture_failed_analysis_code,
                                     capture_source_path=input_path)
        with tracked_stage("narrate_verify"):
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
        current_stage = "finalize"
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
        failed_at = time.time()
        failure = {"error_type": type(exc).__name__, "failed_at": failed_at, "stage": current_stage}
        http_status = getattr(exc, "http_status", None)
        if isinstance(http_status, int) and not isinstance(http_status, bool) and 100 <= http_status <= 599:
            failure["http_status"] = http_status
        step_failure = getattr(exc, "step_failure", None)
        if isinstance(step_failure, dict):
            step_id = step_failure.get("step_id")
            error_category = step_failure.get("error_category")
            safe_type = step_failure.get("safe_exception_type")
            categories = {"sandbox_blocked", "sandbox_timeout", "invalid_generated_code",
                          "sandbox_execution_failure"}
            if isinstance(step_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,32}", step_id):
                failure["step_failure"] = {
                    "step_id": step_id,
                    "error_category": (error_category if isinstance(error_category, str) and
                                        error_category in categories else "sandbox_execution_failure"),
                    "safe_exception_type": (safe_type if isinstance(safe_type, str) and
                                            re.fullmatch(r"[A-Z][A-Za-z0-9_]{0,63}", safe_type) else None),
                    "sandbox_blocked": step_failure.get("sandbox_blocked") is True,
                    "repair_attempted": step_failure.get("repair_attempted") is True,
                    "provider_repair_failed": step_failure.get("provider_repair_failed") is True,
                }
                phase = step_failure.get("sandbox_phase")
                if phase in {"analysis_code", "result_normalization", "chart_normalization"}:
                    failure["step_failure"]["sandbox_phase"] = phase
                line = step_failure.get("analysis_line")
                if isinstance(line, int) and not isinstance(line, bool) and 1 <= line <= 10_000:
                    failure["step_failure"]["analysis_line"] = line
                code_hash = step_failure.get("analysis_code_sha256")
                if isinstance(code_hash, str) and re.fullmatch(r"[0-9a-f]{64}", code_hash):
                    failure["step_failure"]["analysis_code_sha256"] = code_hash
                if step_failure.get("code_capture_status") in {"captured", "refused", "failed"}:
                    failure["step_failure"]["code_capture_status"] = step_failure["code_capture_status"]
        if timings:
            failure["stage_timings"] = timings
        if llm is not None:
            failure["usage"] = llm.totals()
        log(logger, "run_failed", run_id=run_id, error_type=type(exc).__name__, stage=current_stage)
        manifest_path = run_dir(settings, run_id) / "run.json"
        if manifest_path.exists():
            try:
                failed_run = json.loads(manifest_path.read_text())
                failed_run.update(status="failed", needs_review=False, failure=failure)
                manifest_path.write_text(json.dumps(failed_run, indent=2, default=str))
            except Exception as manifest_exc:
                log(logger, "run_failure_manifest_update_failed", run_id=run_id,
                    error_type=type(manifest_exc).__name__)
        try:
            usage = failure.get("usage", {})
            store.save_run(db, {"run_id": run_id, "created_at": time.time(), "dataset": input_path.name,
                                "provider": settings.provider, "model": settings.resolved_model, "status": "failed",
                                "needs_review": 0, "cost_usd": usage.get("cost_usd"),
                                "tokens_in": usage.get("input_tokens"), "tokens_out": usage.get("output_tokens"),
                                "latency_s": sum(timings.values()), "meta": {"failure": failure}})
            store.add_audit(db, run_id, "system", "run_failed",
                            f"error_type={type(exc).__name__}; stage={current_stage}")
        except Exception as persist_exc:
            log(logger, "run_failure_persistence_failed", run_id=run_id,
                error_type=type(persist_exc).__name__)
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
