"""Failure-safe evaluation harness for frozen datasets.

The default run writes to a new ``eval/results/<experiment-id>/`` directory. Mock rows are
integration evidence only. ``--estimate-only`` performs local arithmetic and never constructs an LLM.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import os
import re
import subprocess
import tempfile
import time
import uuid
from contextlib import nullcontext
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from autoanalyst import store
from autoanalyst.config import Settings
from autoanalyst.llm import (
    GEMINI_FREE_TIER_MODELS,
    PRICED_PROVIDERS,
    PRICES,
    ConfigError,
    ExperimentBudget,
    estimate_cost,
    validate_gemini_bounded_pilot_attestation,
    validate_gemini_free_tier_attestation,
)
from autoanalyst.pipeline import load_run, run_pipeline
from autoanalyst.verifier import extract_numbers, number_matches

from .datasets import DATASETS, Insight

FROZEN_ROOT = Path(__file__).with_name("frozen") / "seed0-v1"
BOUNDED_LEDGER_ROOT = Path(__file__).with_name("results") / ".gemini_bounded_quota"
BOUNDED_MAX_API_ATTEMPTS = 4
EXPERIMENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MODEL_WARNINGS = {
    "gpt-5-mini": "OpenAI model documentation marks GPT-5 mini deprecated; confirm availability before a pilot.",
    "gemini-3.8-flash": "Published introductory rate ends 2026-12-31; recheck current pricing before a pilot.",
    "gemini-3.6-flash": "Published introductory rate ends 2026-12-31; recheck current pricing before a pilot.",
}
PILOT_BLOCKED_MODELS = {"gpt-5-mini"}
PRICE_VALID_THROUGH = {
    "gemini-3.8-flash": date(2026, 12, 31),
    "gemini-3.6-flash": date(2026, 12, 31),
}


def validate_pilot_manifest(path: str | Path, *, pricing_as_of: date | None = None) -> dict:
    """Validate a pilot snapshot; by default require pricing verification for today.

    ``pricing_as_of`` is for historical integrity checks only. Operational
    preflight leaves it unset so stale pricing evidence cannot authorize a run.
    """
    pricing_reference_date = pricing_as_of or date.today()
    manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    if manifest.get("executed") is not False:
        raise ValueError("pilot manifest must remain marked executed=false")
    if manifest.get("repeat_count_per_model") != 1 or manifest.get("concurrency") != 1:
        raise ValueError("pilot must specify one repeat per model and concurrency=1")
    if not isinstance(manifest.get("repair_enabled"), bool):
        raise ValueError("pilot manifest must explicitly set repair_enabled")
    if (not isinstance(manifest.get("budget_usd"), (int, float)) or
            not math.isfinite(manifest["budget_usd"]) or manifest["budget_usd"] <= 0):
        raise ValueError("pilot manifest needs a positive experiment budget")
    if not isinstance(manifest.get("max_api_attempts"), int) or manifest["max_api_attempts"] < 1:
        raise ValueError("pilot manifest needs a positive maximum API attempt count")

    data = manifest.get("dataset", {})
    name = data.get("name")
    metadata = _frozen_metadata(name)
    source = FROZEN_ROOT / metadata["file"]
    if data.get("seed") != 0 or data.get("sha256") != metadata["sha256"]:
        raise ValueError("pilot dataset SHA-256 or seed does not match the frozen reference")
    if hashlib.sha256(source.read_bytes()).hexdigest() != data["sha256"]:
        raise ValueError("pilot dataset SHA-256 does not match the frozen file")

    providers = set()
    for candidate in manifest.get("models", []):
        provider, model_id = candidate.get("provider"), candidate.get("model_id")
        if provider not in PRICED_PROVIDERS or provider in providers:
            raise ValueError("pilot must contain one unique candidate for each priced provider")
        if model_id in PILOT_BLOCKED_MODELS:
            raise ValueError(f"deprecated model is blocked from pilot: {model_id}")
        if model_id not in PRICES:
            raise ValueError(f"unknown or unpriced model is blocked from pilot: {model_id}")
        expected = {"input": PRICES[model_id][0], "output": PRICES[model_id][1]}
        recorded = candidate.get("price_usd_per_million_tokens")
        try:
            verified_on = date.fromisoformat(candidate.get("pricing_verified_at", ""))
            expiry_text = candidate.get("pricing_valid_through")
            valid_through = date.fromisoformat(expiry_text) if expiry_text else None
        except (TypeError, ValueError):
            raise ValueError(f"pricing verification date/expiry invalid for {model_id}") from None
        if recorded != expected:
            raise ValueError(f"pricing snapshot differs from local price table for {model_id}")
        if verified_on != pricing_reference_date:
            if pricing_as_of is None:
                raise ValueError(f"pricing verification date is not current for {model_id}")
            raise ValueError(f"pricing verification date does not match historical snapshot date for {model_id}")
        if valid_through is not None and pricing_reference_date > valid_through:
            raise ValueError(f"pricing snapshot expired for {model_id}; verify current price before pilot")
        providers.add(provider)
    if providers != {"openai", "gemini"}:
        raise ValueError("pilot candidates must explicitly include one OpenAI and one Gemini model")
    if manifest.get("execution_authorized") is not False:
        raise ValueError("real-model pilot manifest must remain unauthorized until separately approved")
    return manifest


def bounded_quota_ledger_path(project_fingerprint: str, reset_boundary_utc: str) -> Path:
    """Stable per-project/per-Pacific-reset path shared by bounded pilot attempts."""
    reset_key = hashlib.sha256(reset_boundary_utc.encode("utf-8")).hexdigest()[:16]
    return BOUNDED_LEDGER_ROOT / project_fingerprint / f"{reset_key}.json"


def narrative_text(nar: dict) -> str:
    parts = [nar.get("summary", "")]
    for finding in nar.get("findings", []):
        parts += [finding.get("headline", ""), finding.get("text", "")]
    parts += nar.get("caveats", []) + nar.get("next_steps", [])
    return "\n".join(parts)


def covered_insights(text: str, insights) -> set[str]:
    """Numeric value coverage proxy; it does not verify metric/entity attribution."""
    nums = extract_numbers(text)
    hit = set()
    for ins in insights:
        if any(number_matches(v, dec, unit, ins.value)[0] and not number_matches(v, dec, unit, ins.value)[1]
               for _raw, v, dec, _has, unit in nums):
            hit.add(ins.id)
    return hit


def jaccard(a: set, b: set) -> float:
    return 1.0 if not a and not b else len(a & b) / len(a | b)


def create_experiment_dir(output_root: str | Path, experiment_id: str | None = None) -> Path:
    """Create a unique experiment directory; never reuse or overwrite an existing one."""
    root = Path(output_root)
    exp_id = experiment_id or (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    if not EXPERIMENT_ID_RE.fullmatch(exp_id) or exp_id in {".", ".."}:
        raise ValueError("experiment id must use 1-64 letters, digits, dots, underscores, or hyphens")
    target = root / exp_id
    target.mkdir(parents=True, exist_ok=False)
    return target


def _atomic_text(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8", newline="")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def save_attempt(output_dir: str | Path, row: dict) -> Path:
    """Atomically persist the full attempt log after each run, including failed attempts."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    target = out / "results.csv"
    record = {k: json.dumps(v, sort_keys=True) if isinstance(v, (list, dict)) else v for k, v in row.items()}
    current = pd.DataFrame([record])
    if target.exists():
        previous = pd.read_csv(target)
        if "attempt_id" in previous and record.get("attempt_id") in set(previous["attempt_id"].dropna()):
            raise ValueError(f"attempt id already saved: {record.get('attempt_id')}")
        current = pd.concat([previous, current], ignore_index=True, sort=False)
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        current.to_csv(tmp, index=False, lineterminator="\n")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return target


def update_attempt(output_dir: str | Path, row: dict) -> Path:
    """Replace one already-persisted attempt (for example running -> completed/failed)."""
    target = Path(output_dir) / "results.csv"
    if not target.is_file() or not row.get("attempt_id"):
        raise ValueError("cannot update an attempt that has not been saved")
    previous = pd.read_csv(target)
    matches = previous.index[previous["attempt_id"] == row["attempt_id"]].tolist()
    if len(matches) != 1:
        raise ValueError(f"expected one saved attempt {row['attempt_id']}, found {len(matches)}")
    record = {k: json.dumps(v, sort_keys=True) if isinstance(v, (list, dict)) else v for k, v in row.items()}
    records = previous.to_dict(orient="records")
    records[matches[0]].update(record)
    updated = pd.DataFrame(records)
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        updated.to_csv(tmp, index=False, lineterminator="\n")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return target


def persist_attempt(output_dir: str | Path, row: dict) -> Path:
    """Insert an attempt or update its existing running row."""
    target = Path(output_dir) / "results.csv"
    if target.exists():
        previous = pd.read_csv(target)
        if "attempt_id" in previous and row.get("attempt_id") in set(previous["attempt_id"].dropna()):
            return update_attempt(output_dir, row)
    return save_attempt(output_dir, row)


def git_revision() -> str | None:
    root = Path(__file__).resolve().parents[1]
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True,
                                check=True, text=True, timeout=2)
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def git_is_dirty() -> bool | None:
    root = Path(__file__).resolve().parents[1]
    try:
        result = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True,
                                check=True, text=True, timeout=2)
        return bool(result.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return None


def _frozen_metadata(dataset: str) -> dict:
    if dataset not in DATASETS:
        raise ValueError(f"unknown dataset: {dataset}")
    manifest = json.loads((FROZEN_ROOT / "manifest.json").read_text(encoding="utf-8"))
    return manifest["datasets"][dataset]


def _frozen_insights(dataset: str) -> list[Insight]:
    refs = json.loads((FROZEN_ROOT / "references.json").read_text(encoding="utf-8"))
    return [Insight(item["id"], item["description"], float(item["value"]))
            for item in refs["datasets"][dataset]["insights"]]


def _failure_category(exc: Exception) -> str:
    http_status = getattr(exc, "http_status", None)
    if http_status == 429:
        return "rate_limited"
    if http_status in {500, 502, 503, 504}:
        return "provider_unavailable"
    message = str(exc).lower()
    if any(token in message for token in ("daily quota", "perday", "per_day", "quota exhausted")):
        return "quota_exhausted"
    if "429" in message or "rate limit" in message:
        return "rate_limited"
    if "timeout" in message or "timed out" in message:
        return "timeout"
    return "run_error"


def run_metrics(run: dict) -> dict:
    """Flatten verifier counts without conflating ledger grounding and reference accuracy."""
    result: dict = {"numeric_ground_truth_accuracy": None}
    for prefix, verification in (("raw", run.get("raw_verification", {})),
                                 ("final", run.get("verification", {}))):
        for key in ("total", "grounded", "weak", "unsupported", "ignored", "score"):
            label = "grounding_score" if key == "score" else key
            result[f"numeric_{label}_{prefix}"] = verification.get(key)
        checks = verification.get("semantic_checks", [])
        for status in ("supported", "contradicted", "uncertain"):
            result[f"semantic_{status}_{prefix}"] = sum(c.get("status") == status for c in checks)
        result[f"semantic_checked_{prefix}"] = len(checks)
        determinate = result[f"semantic_supported_{prefix}"] + result[f"semantic_contradicted_{prefix}"]
        result[f"semantic_contradiction_rate_{prefix}"] = (
            result[f"semantic_contradicted_{prefix}"] / determinate if determinate else None
        )
        result[f"semantic_uncertainty_rate_{prefix}"] = (
            result[f"semantic_uncertain_{prefix}"] / len(checks) if checks else None
        )
        result[f"hallucination_rate_{prefix}"] = (
            verification.get("unsupported", 0) / verification["total"]
            if verification.get("total") else None
        )

    steps = run.get("steps", [])
    code_repairs = sum(max(int(s.get("attempts", 1)) - 1, 0) for s in steps)
    successful_code_repairs = sum(int(s.get("attempts", 1)) > 1 and bool(s.get("ok")) for s in steps)
    narrative_repairs = int(run.get("repairs", 0) or 0)
    raw_bad = (run.get("raw_verification", {}).get("unsupported", 0) or 0) > 0
    final_clean = (run.get("verification", {}).get("unsupported", 0) or 0) == 0
    successful_narrative_repairs = int(narrative_repairs > 0 and raw_bad and final_clean)
    repair_attempts = code_repairs + narrative_repairs
    repair_successes = successful_code_repairs + successful_narrative_repairs
    result.update({
        "code_repair_attempts": code_repairs,
        "narrative_repair_attempts": narrative_repairs,
        "repair_attempts": repair_attempts,
        "verified_repair_successes": repair_successes,
        "verified_repair_success_rate": repair_successes / repair_attempts if repair_attempts else None,
        "analysis_steps_planned": len(steps),
        "analysis_steps_succeeded": sum(bool(s.get("ok")) for s in steps),
        "step_success_rate": (sum(bool(s.get("ok")) for s in steps) / len(steps)) if steps else None,
    })
    return result


def estimate_experiment_budget(model_ids: dict[str, str], *, dataset_count: int, repeats: int,
                               repair_conditions: int, input_tokens: int, output_tokens: int,
                               contingency: float = 0.5) -> dict:
    """Price-only dry run using the repository's dated price table; this is not an enforced cap."""
    if min(dataset_count, repeats, repair_conditions) < 1 or min(input_tokens, output_tokens) < 0:
        raise ValueError("dataset_count, repeats, and repair_conditions must be positive; tokens cannot be negative")
    if contingency < 0:
        raise ValueError("contingency cannot be negative")
    runs = dataset_count * repeats * repair_conditions
    per_model = {}
    warnings = []
    for provider, model in model_ids.items():
        try:
            per_run = estimate_cost(model, input_tokens, output_tokens)
        except ConfigError as exc:
            raise ValueError(str(exc)) from exc
        per_model[provider] = {"model_id": model, "runs": runs, "estimated_per_run_usd": per_run,
                               "estimated_total_usd": round(per_run * runs, 6)}
        if model in MODEL_WARNINGS:
            warnings.append({"provider": provider, "model_id": model, "warning": MODEL_WARNINGS[model]})
    total = sum(item["estimated_total_usd"] for item in per_model.values())
    return {"assumptions": {"input_tokens_per_run": input_tokens, "output_tokens_per_run": output_tokens,
                            "contingency_fraction": contingency},
            "runs_per_model": runs, "per_model": per_model, "estimated_total_usd": round(total, 6),
            "budget_with_contingency_usd": round(total * (1 + contingency), 6),
            "enforced_cap": False, "warnings": warnings,
            "pricing_source": "local autoanalyst.llm.PRICES; verify before a paid run"}


def _base_row(dataset: str, provider: str, model_id: str, repair: bool, seed: int, repeat: int,
              base: Settings, experiment_id: str, source: Path, run_id: str) -> dict:
    meta = _frozen_metadata(dataset)
    row = {
        "experiment_id": experiment_id, "attempt_id": run_id, "run_id": run_id,
        "started_at": datetime.now(timezone.utc).isoformat(), "dataset": dataset,
        "dataset_sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "dataset_rows": meta["rows"],
        "dataset_seed": seed, "provider": provider, "model_id": model_id,
        "billing_mode": base.billing_mode,
        "result_class": "mock_integration" if provider.startswith("mock") else "real_model",
        "repair": repair, "repeat": repeat, "git_revision": git_revision(), "git_dirty": git_is_dirty(),
        "temperature": (None if provider == "gemini" and model_id == "gemini-3.6-flash" else 0.0),
        "cache_enabled": False, "max_steps": base.max_steps,
        "max_step_repairs": base.max_step_repairs, "max_narrative_repairs": base.max_narrative_repairs,
        "max_cost_usd_per_run": base.max_cost_usd,
    }
    row.update(run_metrics({}))
    row.update({"numbers_checked": None, "insight_coverage": None, "covered": [], "missed": [],
                "status": None, "needs_review": None, "latency_s": None, "input_tokens": None,
                "output_tokens": None, "measured_input_tokens": None, "measured_output_tokens": None,
                "usage_status": None, "usage_complete": None, "unknown_usage_calls": None,
                "provider_request_attempts": None, "cost_usd": None, "measured_cost_usd": None,
                "paid_tier_equivalent_cost_usd": None, "measured_paid_tier_equivalent_cost_usd": None,
                "billable_cost_usd": None, "billable_cost_status": None, "cost_estimate_status": None,
                "estimated_cost_usd": None, "confirmed_billable_cost_usd": None,
                "provider_invoice_cost_usd": None, "budget_estimated_spend_usd": None,
                "budget_remaining_usd": None, "budget_api_attempts": None,
                "budget_input_tokens_reserved": None, "budget_output_tokens_reserved": None,
                "failure_type": None,
                "failure_stage": None, "failure_category": None, "failure_http_status": None,
                "step_failure_diagnostics": "{}", "provider_retry_events": "[]", "stage_timings": "{}"})
    return row


def run_condition(dataset: str, provider: str, model: str | None, repair: bool, seed: int, repeat: int,
                  base: Settings, *, experiment_id: str = "offline", output_dir: str | Path | None = None,
                  on_update=None, capture_failed_analysis_code: bool = False) -> dict:
    provider_name = provider.split(":", 1)[0]
    if provider_name in PRICED_PROVIDERS and (
            output_dir is None or base.experiment_budget_path is None or base.experiment_budget_usd is None or
            base.experiment_max_api_attempts is None):
        raise ConfigError("real-model evaluation requires a persistent experiment budget and output directory")
    if seed != 0:
        raise ValueError("only the frozen seed-0 datasets are supported by this experiment harness")
    source = FROZEN_ROOT / f"{dataset}.csv"
    if not source.is_file():
        raise FileNotFoundError(f"frozen dataset is missing: {source}")
    settings = Settings(provider=provider, model=model or "").resolved_model
    identity = f"{experiment_id}|{dataset}|{provider}|{settings}|{repair}|{repeat}|{seed}"
    run_id = "eval-" + hashlib.sha256(identity.encode()).hexdigest()[:24]
    row = _base_row(dataset, provider, settings, repair, seed, repeat, base, experiment_id, source, run_id)
    row["status"] = "running"
    if on_update:
        on_update(row)
    insights = _frozen_insights(dataset)
    context = tempfile.TemporaryDirectory() if output_dir is None else nullcontext(str(Path(output_dir) / "runs" / run_id))
    started = time.perf_counter()
    with context as temp:
        run_root = Path(temp)
        configured = None
        try:
            if output_dir is not None:
                run_root.mkdir(parents=True, exist_ok=False)
            data_dir = run_root / "lake"
            configured = Settings(
                provider=provider, model=model or "", data_dir=data_dir, cache_dir=run_root / "cache",
                use_cache=False, sandbox_timeout_s=base.sandbox_timeout_s,
                sandbox_memory_mb=base.sandbox_memory_mb, max_steps=base.max_steps,
                max_step_repairs=base.max_step_repairs, max_narrative_repairs=base.max_narrative_repairs,
                gemini_bounded_transient_retries=base.gemini_bounded_transient_retries,
                review_threshold=base.review_threshold, max_cost_usd=base.max_cost_usd,
                experiment_budget_path=base.experiment_budget_path,
                experiment_budget_usd=base.experiment_budget_usd,
                experiment_max_api_attempts=base.experiment_max_api_attempts,
                experiment_max_input_tokens=base.experiment_max_input_tokens,
                experiment_input_token_floor=base.experiment_input_token_floor,
                billing_mode=base.billing_mode,
                gemini_free_tier_attestation=base.gemini_free_tier_attestation,
                gemini_bounded_pilot_attestation=base.gemini_bounded_pilot_attestation,
            )
            if capture_failed_analysis_code:
                run = run_pipeline(source, configured, repair=repair, run_id=run_id,
                                   capture_failed_analysis_code=True)
            else:
                run = run_pipeline(source, configured, repair=repair, run_id=run_id)
        except Exception as exc:
            elapsed = time.perf_counter() - started
            try:
                failed_run = load_run(configured, run_id) if configured is not None else None
            except Exception:
                failed_run = None
            failed_run = failed_run or {}
            failure = failed_run.get("failure", {})
            if not failure and configured is not None and configured.db_path.is_file():
                try:
                    db_run = store.get_run(configured.db_path, run_id)
                    db_meta = json.loads(db_run.get("meta_json") or "{}") if db_run else {}
                    failure = db_meta.get("failure", {})
                except (OSError, ValueError, TypeError):
                    failure = {}
            usage = failure.get("usage", {})
            if not isinstance(usage, dict):
                usage = {}
            usage_status = usage.get("usage_status")
            if usage_status is None:
                has_legacy_totals = usage.get("input_tokens") is not None and usage.get("output_tokens") is not None
                usage_status = "complete" if has_legacy_totals else "unknown" if configured is not None else "not_requested"
            usage_complete = usage.get("usage_complete", usage_status in {"complete", "not_requested"})
            no_request = usage_status == "not_requested"
            step_failure = failure.get("step_failure", {})
            diagnostic_keys = ("step_id", "error_category", "safe_exception_type", "sandbox_blocked",
                               "repair_attempted", "provider_repair_failed", "sandbox_phase",
                               "analysis_line", "analysis_code_sha256", "code_capture_status")
            diagnostics = ({key: step_failure[key] for key in diagnostic_keys if key in step_failure}
                           if isinstance(step_failure, dict) else {})
            row.update({
                "finished_at": datetime.now(timezone.utc).isoformat(), "status": "failed", "needs_review": None,
                "latency_s": round(elapsed, 3),
                "input_tokens": (usage.get("input_tokens", 0) if no_request else
                                 usage.get("input_tokens") if usage_complete else None),
                "output_tokens": (usage.get("output_tokens", 0) if no_request else
                                  usage.get("output_tokens") if usage_complete else None),
                "measured_input_tokens": (usage.get("measured_input_tokens", usage.get("input_tokens", 0))
                                           if no_request else usage.get("measured_input_tokens", usage.get("input_tokens"))),
                "measured_output_tokens": (usage.get("measured_output_tokens", usage.get("output_tokens", 0))
                                            if no_request else usage.get("measured_output_tokens", usage.get("output_tokens"))),
                "usage_status": usage_status, "usage_complete": usage_complete,
                "unknown_usage_calls": usage.get("unknown_usage_calls", 0 if no_request else None),
                "provider_request_attempts": usage.get("provider_request_attempts", 0 if no_request else usage.get("calls")),
                "cost_usd": (usage.get("cost_usd", 0.0) if no_request else
                             usage.get("cost_usd") if usage_complete else None),
                "estimated_cost_usd": (usage.get("estimated_cost_usd", usage.get("cost_usd", 0.0))
                                       if usage_complete else None),
                "measured_cost_usd": usage.get("measured_cost_usd", usage.get("cost_usd")),
                "paid_tier_equivalent_cost_usd": (usage.get("paid_tier_equivalent_cost_usd")
                                                   if usage_complete else None),
                "measured_paid_tier_equivalent_cost_usd": usage.get(
                    "measured_paid_tier_equivalent_cost_usd", usage.get("paid_tier_equivalent_cost_usd")),
                "billable_cost_usd": (usage.get("billable_cost_usd", 0.0) if no_request else
                                      usage.get("billable_cost_usd") if usage_complete else None),
                "billable_cost_status": usage.get(
                    "billable_cost_status", "unknown_usage" if not usage_complete else
                    "not_requested" if no_request else "not_provider_confirmed"),
                "cost_estimate_status": usage.get(
                    "cost_estimate_status", "unknown" if not usage_complete else
                    "not_requested" if no_request else "estimated_from_measured_usage"),
                "provider_invoice_cost_usd": None,
                "confirmed_billable_cost_usd": None,
                "stage_timings": json.dumps(failure.get("stage_timings", {}), sort_keys=True),
                "failure_type": type(exc).__name__,
                "failure_stage": failure.get("stage", "pipeline" if configured is not None else "setup"),
                "failure_http_status": failure.get("http_status", getattr(exc, "http_status", None)),
                "failure_category": _failure_category(exc),
                "step_failure_diagnostics": json.dumps(diagnostics, sort_keys=True),
                "provider_retry_events": json.dumps(usage.get("provider_retry_events", []), sort_keys=True),
            })
            if configured is not None and configured.experiment_budget_path:
                budget_state = ExperimentBudget(
                    configured.experiment_budget_path, budget_usd=configured.experiment_budget_usd,
                    max_api_attempts=configured.experiment_max_api_attempts,
                    max_input_tokens=configured.experiment_max_input_tokens,
                    min_request_interval_s=(15 if configured.billing_mode == "gemini_bounded_free" else 0),
                ).snapshot()
                row.update({"budget_estimated_spend_usd": budget_state["estimated_spend_usd"],
                            "budget_remaining_usd": budget_state["remaining_estimate_usd"],
                            "budget_api_attempts": budget_state["api_attempts"],
                            "budget_input_tokens_reserved": budget_state["input_tokens_reserved"],
                            "budget_output_tokens_reserved": budget_state["output_tokens_reserved"]})
            if on_update:
                on_update(row)
            return row

        wall = time.perf_counter() - started
        final = run["verification"]
        covered = covered_insights(narrative_text(run["narrative"]), insights)
        usage = run.get("usage", {})
        row.update(run_metrics(run))
        row.update({
            "finished_at": datetime.now(timezone.utc).isoformat(), "status": run["status"],
            "needs_review": bool(run.get("needs_review")), "review_reason_count": len(run.get("review_reasons", [])),
            "numbers_checked": final.get("total"),
            "insight_coverage": len(covered) / len(insights) if insights else None,
            "covered": sorted(covered), "missed": sorted({i.id for i in insights} - covered),
            "latency_s": round(wall, 3), "input_tokens": usage.get("input_tokens"),
            "output_tokens": usage.get("output_tokens"), "cost_usd": usage.get("cost_usd"),
            "measured_input_tokens": usage.get("measured_input_tokens", usage.get("input_tokens")),
            "measured_output_tokens": usage.get("measured_output_tokens", usage.get("output_tokens")),
            "usage_status": usage.get("usage_status", "complete"),
            "usage_complete": usage.get("usage_complete", True),
            "unknown_usage_calls": usage.get("unknown_usage_calls", 0),
            "provider_request_attempts": usage.get("provider_request_attempts", usage.get("calls")),
            "measured_cost_usd": usage.get("measured_cost_usd", usage.get("cost_usd")),
            "estimated_cost_usd": usage.get("estimated_cost_usd", usage.get("cost_usd")),
            "cost_estimate_status": usage.get("cost_estimate_status", "estimated_from_measured_usage"),
            "paid_tier_equivalent_cost_usd": usage.get("paid_tier_equivalent_cost_usd"),
            "measured_paid_tier_equivalent_cost_usd": usage.get(
                "measured_paid_tier_equivalent_cost_usd", usage.get("paid_tier_equivalent_cost_usd")),
            "billable_cost_usd": usage.get("billable_cost_usd"), "provider_invoice_cost_usd": None,
            "billable_cost_status": usage.get("billable_cost_status", "local_rate_estimate"),
            "confirmed_billable_cost_usd": usage.get("confirmed_billable_cost_usd"),
            "llm_calls": usage.get("calls"), "stage_timings": json.dumps(run.get("stage_timings", {}), sort_keys=True),
            "failure_type": None, "failure_stage": None, "failure_category": None,
            "repair_attempts_reported": run.get("repairs", 0),
            "provider_retry_events": json.dumps(usage.get("provider_retry_events", []), sort_keys=True),
        })
        if configured.experiment_budget_path:
            budget_state = ExperimentBudget(
                configured.experiment_budget_path, budget_usd=configured.experiment_budget_usd,
                max_api_attempts=configured.experiment_max_api_attempts,
                max_input_tokens=configured.experiment_max_input_tokens,
                min_request_interval_s=(15 if configured.billing_mode == "gemini_bounded_free" else 0),
            ).snapshot()
            row.update({"budget_estimated_spend_usd": budget_state["estimated_spend_usd"],
                        "budget_remaining_usd": budget_state["remaining_estimate_usd"],
                        "budget_api_attempts": budget_state["api_attempts"],
                        "budget_input_tokens_reserved": budget_state["input_tokens_reserved"],
                        "budget_output_tokens_reserved": budget_state["output_tokens_reserved"]})
        if on_update:
            on_update(row)
        return row


def summarise(df: pd.DataFrame) -> pd.DataFrame:
    keys = ["result_class", "provider", "model_id", "repair"]
    frame = df.copy()
    if "usage_status" not in frame:
        frame["usage_status"] = "complete"
    if "usage_complete" not in frame:
        frame["usage_complete"] = frame["usage_status"].isin({"complete", "not_requested"})
    for key in ("unknown_usage_calls", "measured_input_tokens", "measured_output_tokens",
                "paid_tier_equivalent_cost_usd", "billable_cost_usd", "provider_invoice_cost_usd",
                "confirmed_billable_cost_usd", "estimated_cost_usd", "budget_estimated_spend_usd",
                "budget_input_tokens_reserved", "budget_output_tokens_reserved"):
        if key not in frame:
            frame[key] = pd.NA
    if "cost_estimate_status" not in frame:
        frame["cost_estimate_status"] = "estimated_from_measured_usage"

    def safe_usage_mean(series: pd.Series):
        if not frame.loc[series.index, "usage_complete"].fillna(False).all():
            return float("nan")
        return series.mean()

    def status_summary(series: pd.Series) -> str:
        values = set(series.dropna())
        if not values:
            return "unknown"
        if "unknown" in values or "incomplete" in values:
            return "incomplete" if len(values) > 1 or "incomplete" in values else "unknown"
        if len(values) == 1:
            return str(next(iter(values)))
        return "not_requested" if values == {"not_requested"} else "complete"

    frame["review_frequency"] = [
        float(bool(value)) if status != "failed" and pd.notna(value) else float("nan")
        for status, value in zip(frame["status"], frame["needs_review"], strict=True)
    ]
    grouped = frame.groupby(keys, dropna=False)
    return grouped.agg(
        usage_status=("usage_status", status_summary),
        usage_complete=("usage_complete", "all"),
        unknown_usage_calls=("unknown_usage_calls", lambda s: s.sum(min_count=1)),
        runs=("attempt_id", "count"), failed_runs=("status", lambda s: (s == "failed").sum()),
        numbers_checked=("numbers_checked", "mean"), halluc_raw=("hallucination_rate_raw", "mean"),
        halluc_final=("hallucination_rate_final", "mean"), coverage=("insight_coverage", "mean"),
        step_success=("step_success_rate", "mean"), needs_review=("review_frequency", "mean"),
        latency_s=("latency_s", "mean"), cost_usd=("cost_usd", safe_usage_mean),
        estimated_cost_usd=("estimated_cost_usd", safe_usage_mean),
        paid_tier_equivalent_cost_usd=("paid_tier_equivalent_cost_usd", safe_usage_mean),
        billable_cost_usd=("billable_cost_usd", safe_usage_mean),
        confirmed_billable_cost_usd=("confirmed_billable_cost_usd", safe_usage_mean),
        provider_invoice_cost_usd=("provider_invoice_cost_usd", safe_usage_mean),
        budget_estimated_spend_usd=("budget_estimated_spend_usd", "max"),
        budget_input_tokens_reserved=("budget_input_tokens_reserved", "max"),
        budget_output_tokens_reserved=("budget_output_tokens_reserved", "max"),
        cost_estimate_status=("cost_estimate_status", status_summary),
        repairs=("repair_attempts", "mean"), input_tokens=("input_tokens", safe_usage_mean),
        output_tokens=("output_tokens", safe_usage_mean),
        measured_input_tokens=("measured_input_tokens", "mean"),
        measured_output_tokens=("measured_output_tokens", "mean"),
    ).reset_index()


def reproducibility(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    successful = df[df["status"].isin({"completed", "pending_review", "approved", "rejected"})]
    keys = ["dataset", "result_class", "provider", "model_id", "repair"]
    for values, group in successful.groupby(keys, dropna=False):
        pairs = list(itertools.combinations([set(c) for c in group["covered"]], 2))
        rows.append({**dict(zip(keys, values, strict=True)),
                     "reproducibility": sum(jaccard(a, b) for a, b in pairs) / len(pairs)
                     if pairs else float("nan")})
    return pd.DataFrame(rows)


def to_markdown(summary: pd.DataFrame, repro: pd.DataFrame, per_dataset: pd.DataFrame,
                manual: dict, latency: dict) -> str:
    def md(frame: pd.DataFrame) -> str:
        return frame.round(3).fillna("unknown").to_markdown(index=False) if not frame.empty else "No successful attempts yet."

    lines = ["# Evaluation results", "",
             "> Mock-provider rows are integration checks only and are grouped separately from real-model rows. "
             "They are not evidence of real-model accuracy.", "",
             "> `insight_coverage` is numeric value coverage and does not verify attribution. "
             "`numeric_ground_truth_accuracy` is left blank until claims are independently adjudicated.", "",
             "> Token totals and `cost_usd` are unknown when usage is incomplete; `measured_*` fields cover only "
             "responses with returned usage. `budget_*_tokens_reserved` and `budget_estimated_spend_usd` are "
             "conservative reservation/estimate fields, not consumption. Provider invoice cost is not retrieved.", "",
             "## Aggregate by model and repair setting", md(summary), "",
             "## Coverage by dataset", md(per_dataset), "",
             "## Reproducibility (covered-insight Jaccard)", md(repro), "",
             "## Time versus manual analysis", "",
             "Human time is not measured by the harness; enter only directly observed active minutes.", "",
             "| dataset | measured human minutes | mean pipeline latency (s) | speed-up |", "|---|---:|---:|---:|"]
    for dataset, minutes in manual.items():
        latency_s = latency.get(dataset)
        speed = f"{minutes * 60 / latency_s:.1f}x" if minutes is not None and latency_s else "n/a"
        latency_text = f"{latency_s:.3f}" if latency_s is not None else "n/a"
        lines.append(f"| {dataset} | {minutes if minutes is not None else 'n/a'} | {latency_text} | {speed} |")
    return "\n".join(lines) + "\n"


def _write_summary(out: Path, rows: list[dict], datasets: list[str], manual: dict) -> None:
    if not rows:
        return
    frame = pd.DataFrame(rows)
    successful = frame[frame["repair"] & (frame["status"] != "failed")]
    latency = successful.groupby("dataset")["latency_s"].mean().to_dict()
    per_dataset = frame.groupby(["dataset", "result_class", "provider", "model_id", "repair"], dropna=False)[
        "insight_coverage"].mean().reset_index()
    content = to_markdown(summarise(frame), reproducibility(frame), per_dataset,
                          {ds: manual.get(ds) for ds in datasets}, latency)
    _atomic_text(out / "results.md", content)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--datasets", default="sales,churn,healthcare")
    ap.add_argument("--providers", default="mock,mock-noisy")
    ap.add_argument("--models", default="", help="comma list aligned with --providers (blank = configured default)")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--no-ablation", action="store_true", help="only run with verify-and-repair enabled")
    ap.add_argument("--manual-minutes", default="", help="only directly measured values, e.g. sales=45")
    ap.add_argument("--out", default="eval/results", help="parent directory for immutable experiment folders")
    ap.add_argument("--experiment-id", default=None, help="unique folder name; an existing ID is rejected")
    ap.add_argument("--estimate-only", action="store_true", help="print a price forecast without constructing a model")
    ap.add_argument("--budget-usd", type=float, help="required cumulative estimate ceiling for real-model runs")
    ap.add_argument("--max-api-attempts", type=int, default=40,
                    help="maximum provider request attempts across all models and repair/retry calls")
    ap.add_argument("--retry-gemini-transient-once", action="store_true",
                    help="bounded Gemini Free Tier only: opt in to one retry for HTTP 503/504 (still within the four-attempt cap)")
    ap.add_argument("--capture-failed-analysis-code", action="store_true",
                    help="opt in to screened local capture of failed code from frozen sales only")
    ap.add_argument("--continue-budget-from", help="copy prior budget.json into this new experiment (settings must match)")
    ap.add_argument("--validate-pilot-manifest", action="store_true",
                    help="validate the prepared manifest offline and exit")
    ap.add_argument("--pilot-manifest", default="eval/pilots/week6-3a-sales.json")
    ap.add_argument("--gemini-free-tier-attestation",
                    help="recent operator-verified JSON evidence for a non-billing Gemini Free Tier project")
    ap.add_argument("--validate-gemini-free-tier-attestation", action="store_true",
                    help="validate Gemini Free Tier evidence offline and exit")
    ap.add_argument("--gemini-bounded-pilot-attestation",
                    help="separate operator-confirmed exclusive-project attestation for one bounded sales pilot")
    ap.add_argument("--validate-gemini-bounded-pilot-attestation", action="store_true",
                    help="validate bounded exclusive-project evidence offline and exit")
    ap.add_argument("--assumed-input-tokens", type=int, default=20_000)
    ap.add_argument("--assumed-output-tokens", type=int, default=8_000)
    args = ap.parse_args(argv)

    datasets = args.datasets.split(",")
    providers = args.providers.split(",")
    models = (args.models.split(",") + [""] * len(providers))[:len(providers)]
    unknown = set(datasets) - set(DATASETS)
    if unknown:
        raise SystemExit(f"unknown datasets: {unknown}")
    if args.repeats < 1:
        raise SystemExit("--repeats must be at least 1")
    if args.validate_gemini_free_tier_attestation:
        if not args.gemini_free_tier_attestation:
            raise SystemExit("--validate-gemini-free-tier-attestation requires --gemini-free-tier-attestation")
        proof = validate_gemini_free_tier_attestation(
            args.gemini_free_tier_attestation, model=args.models or "gemini-3.8-flash",
            max_api_attempts=args.max_api_attempts, input_token_floor=Settings().experiment_input_token_floor,
        )
        print(json.dumps({"valid": True, "attestation": proof}, indent=2))
        return 0
    if args.validate_gemini_bounded_pilot_attestation:
        if not args.gemini_bounded_pilot_attestation:
            raise SystemExit("--validate-gemini-bounded-pilot-attestation requires --gemini-bounded-pilot-attestation")
        proof = validate_gemini_bounded_pilot_attestation(
            args.gemini_bounded_pilot_attestation, model=args.models or "",
            max_api_attempts=args.max_api_attempts,
        )
        print(json.dumps({"valid": True, "attestation": proof}, indent=2))
        return 0
    if args.validate_pilot_manifest:
        print(json.dumps(validate_pilot_manifest(args.pilot_manifest), indent=2))
        return 0
    base = Settings.from_env()
    model_ids = {provider: Settings(provider=provider, model=model).resolved_model
                 for provider, model in zip(providers, models, strict=True)}
    repair_conditions = 1 if args.no_ablation else 2
    if args.estimate_only:
        forecast = estimate_experiment_budget(
            {p: m for p, m in model_ids.items() if not p.startswith("mock")},
            dataset_count=len(datasets), repeats=args.repeats, repair_conditions=repair_conditions,
            input_tokens=args.assumed_input_tokens, output_tokens=args.assumed_output_tokens,
        )
        print(json.dumps(forecast, indent=2))
        return 0

    real_providers = set(providers) & PRICED_PROVIDERS
    if real_providers and (args.budget_usd is None or not math.isfinite(args.budget_usd) or args.budget_usd <= 0):
        raise SystemExit("real-model evaluations require an explicit positive --budget-usd")
    if args.max_api_attempts < 1:
        raise SystemExit("--max-api-attempts must be positive")
    for provider in real_providers:
        model_id = model_ids[provider]
        if model_id in PILOT_BLOCKED_MODELS:
            raise SystemExit(f"deprecated model {model_id} is blocked; specify an explicitly verified model")
        if model_id in PRICE_VALID_THROUGH and date.today() > PRICE_VALID_THROUGH[model_id]:
            raise SystemExit(f"pricing expired for {model_id}; verify current official pricing before a paid run")
        try:
            estimate_cost(model_id, 0, 0)
        except ConfigError as exc:
            raise SystemExit(str(exc)) from exc
    free_attestation = None
    bounded_attestation = None
    bounded_ledger_path = None
    if args.gemini_free_tier_attestation and args.gemini_bounded_pilot_attestation:
        raise SystemExit("strict and bounded Gemini attestations are separate modes; select only one")
    if args.gemini_bounded_pilot_attestation:
        if (datasets != ["sales"] or providers != ["gemini"] or
                model_ids.get("gemini") != "gemini-3.6-flash" or args.repeats != 1 or
                not args.no_ablation or args.continue_budget_from is not None or
                args.max_api_attempts != BOUNDED_MAX_API_ATTEMPTS):
            raise SystemExit(
                "bounded Gemini pilot permits only frozen sales, Gemini 3.6 Flash, one repair-enabled run, "
                "and exactly four total API attempts"
            )
        if not args.experiment_id:
            raise SystemExit("bounded Gemini pilot requires a new explicit --experiment-id")
        if args.budget_usd is None or not math.isfinite(args.budget_usd) or args.budget_usd <= 0:
            raise SystemExit("bounded Gemini pilot requires a positive paid-tier-equivalent --budget-usd")
        bounded_attestation = validate_gemini_bounded_pilot_attestation(
            args.gemini_bounded_pilot_attestation, model=model_ids["gemini"],
            max_api_attempts=args.max_api_attempts,
        )
        frozen_sales = _frozen_metadata("sales")
        sales_path = FROZEN_ROOT / frozen_sales["file"]
        if hashlib.sha256(sales_path.read_bytes()).hexdigest() != frozen_sales["sha256"]:
            raise SystemExit("frozen sales dataset hash changed; refusing bounded Gemini pilot")
        bounded_ledger_path = bounded_quota_ledger_path(
            bounded_attestation["project_fingerprint"], bounded_attestation["reset_boundary_utc"],
        )
        base = replace(
            base, billing_mode="gemini_bounded_free",
            gemini_bounded_pilot_attestation=Path(args.gemini_bounded_pilot_attestation),
            experiment_max_input_tokens=bounded_attestation["local_input_token_ceiling"],
            gemini_bounded_transient_retries=(1 if args.retry_gemini_transient_once else 0),
        )
    elif args.retry_gemini_transient_once:
        raise SystemExit("--retry-gemini-transient-once requires bounded Gemini Free Tier mode")
    if args.capture_failed_analysis_code and datasets != ["sales"]:
        raise SystemExit("failed-code capture is restricted to the frozen sales dataset")
    if args.gemini_free_tier_attestation:
        if (datasets != ["sales"] or providers != ["gemini"] or
                model_ids.get("gemini") not in GEMINI_FREE_TIER_MODELS or args.repeats != 1 or
                not args.no_ablation or args.continue_budget_from is not None):
            raise SystemExit(
                "Gemini Free Tier mode permits only frozen sales, one allowlisted Gemini model, one repeat, "
                "repair enabled, and a fresh budget"
            )
        if not args.experiment_id:
            raise SystemExit("Gemini Free Tier mode requires a new explicit --experiment-id")
        if args.budget_usd is None or not math.isfinite(args.budget_usd) or args.budget_usd <= 0:
            raise SystemExit("Gemini Free Tier mode requires a positive paid-tier-equivalent --budget-usd")
        try:
            free_attestation = validate_gemini_free_tier_attestation(
                args.gemini_free_tier_attestation, model=model_ids["gemini"],
                max_api_attempts=args.max_api_attempts,
                input_token_floor=base.experiment_input_token_floor,
            )
        except ConfigError as exc:
            raise SystemExit(str(exc)) from exc
        frozen_sales = _frozen_metadata("sales")
        sales_path = FROZEN_ROOT / frozen_sales["file"]
        if hashlib.sha256(sales_path.read_bytes()).hexdigest() != frozen_sales["sha256"]:
            raise SystemExit("frozen sales dataset hash changed; refusing Gemini Free Tier run")
        base = replace(
            base, billing_mode="gemini_free",
            gemini_free_tier_attestation=Path(args.gemini_free_tier_attestation),
            experiment_max_input_tokens=args.max_api_attempts * base.experiment_input_token_floor,
        )
    if real_providers and git_is_dirty():
        raise SystemExit("real-model evaluation requires a clean Git worktree for a reproducible revision")

    manual = {key: float(value) for key, value in
              (part.split("=", 1) for part in args.manual_minutes.split(",") if "=" in part)}
    out = create_experiment_dir(args.out, args.experiment_id)
    created_at = datetime.now(timezone.utc).isoformat()
    freeze = json.loads((FROZEN_ROOT / "manifest.json").read_text(encoding="utf-8"))
    experiment = {
        "experiment_id": out.name, "created_at": created_at, "git_revision": git_revision(),
        "git_dirty": git_is_dirty(),
        "datasets": {name: freeze["datasets"][name] for name in datasets},
        "providers_and_models": model_ids, "repeats": args.repeats,
        "repair_conditions": [True] if args.no_ablation else [True, False],
        "settings": {"temperature": (None if "gemini-3.6-flash" in model_ids.values() else 0.0),
                     "temperature_by_provider": {
                         p: None if p == "gemini" and m == "gemini-3.6-flash" else 0.0
                         for p, m in model_ids.items()
                     },
                     "cache_enabled": False, "max_steps": base.max_steps,
                     "max_step_repairs": base.max_step_repairs,
                     "max_narrative_repairs": base.max_narrative_repairs,
                     "max_cost_usd_per_run": base.max_cost_usd,
                     "experiment_budget_usd": args.budget_usd if real_providers else None,
                     "max_api_attempts": args.max_api_attempts if real_providers else None,
                     "gemini_bounded_transient_retries": base.gemini_bounded_transient_retries,
                     "concurrency": 1},
        "billing_mode": base.billing_mode,
        "billing_note": ("billable cost is estimated at $0 only conditional on the attested non-billing project; "
                         "paid_tier_equivalent_cost_usd is the paid-rate comparison estimate")
                        if free_attestation or bounded_attestation else None,
        "bounded_pilot_assumptions": (bounded_attestation if bounded_attestation else None),
        "bounded_pilot_ledger": (str(bounded_ledger_path) if bounded_ledger_path else None),
        "manual_minutes": manual,
        "status": "running",
    }
    _atomic_text(out / "experiment.json", json.dumps(experiment, indent=2) + "\n")
    if real_providers:
        budget_path = bounded_ledger_path if bounded_attestation else out / "budget.json"
        base = replace(base, experiment_budget_path=budget_path, experiment_budget_usd=args.budget_usd,
                       experiment_max_api_attempts=args.max_api_attempts)
        if bounded_attestation:
            budget = ExperimentBudget(
                base.experiment_budget_path, budget_usd=base.experiment_budget_usd,
                max_api_attempts=base.experiment_max_api_attempts,
                max_input_tokens=base.experiment_max_input_tokens, min_request_interval_s=15,
            )
            budget.claim_pilot(out.name)
            experiment["bounded_pilot_id"] = out.name
            experiment["budget_state"] = str(bounded_ledger_path)
            _atomic_text(out / "experiment.json", json.dumps(experiment, indent=2) + "\n")
            _atomic_text(out / "budget.json", json.dumps(budget.snapshot(), indent=2) + "\n")
        else:
            budget = ExperimentBudget(base.experiment_budget_path if not args.continue_budget_from
                                      else args.continue_budget_from,
                                      budget_usd=base.experiment_budget_usd,
                                      max_api_attempts=base.experiment_max_api_attempts,
                                      max_input_tokens=base.experiment_max_input_tokens)
            if args.continue_budget_from:
                budget.copy_to(base.experiment_budget_path)
            experiment["budget_continued_from"] = args.continue_budget_from
        if free_attestation:
            experiment["gemini_free_tier_attestation"] = {
                "sha256": hashlib.sha256(Path(args.gemini_free_tier_attestation).read_bytes()).hexdigest(),
                **free_attestation,
            }
        if bounded_attestation:
            experiment["gemini_bounded_pilot_attestation"] = {
                "sha256": hashlib.sha256(Path(args.gemini_bounded_pilot_attestation).read_bytes()).hexdigest(),
                **bounded_attestation,
            }
    from .hallucination_eval import DATASET as labeled_cases_path
    from .hallucination_eval import evaluate as evaluate_labeled_cases

    labeled_cases = json.loads(labeled_cases_path.read_text(encoding="utf-8"))["cases"]
    benchmark = evaluate_labeled_cases(labeled_cases)
    _atomic_text(out / "verifier_benchmark.json", json.dumps(benchmark, indent=2) + "\n")
    rows: list[dict] = []
    revisions = git_revision()

    def persist_progress(row: dict) -> None:
        existing = next((idx for idx, item in enumerate(rows) if item["attempt_id"] == row["attempt_id"]), None)
        if existing is None:
            rows.append(row.copy())
        else:
            rows[existing] = row.copy()
        persist_attempt(out, row)
        _write_summary(out, rows, datasets, manual)
        if bounded_attestation and real_providers:
            _atomic_text(out / "budget.json", json.dumps(budget.snapshot(), indent=2) + "\n")

    stopped_on_failure = False
    for dataset, provider, model, repair, repeat in itertools.product(
            datasets, providers, models, [True] if args.no_ablation else [True, False], range(args.repeats)):
        condition_args = {"experiment_id": out.name, "output_dir": out, "on_update": persist_progress}
        if args.capture_failed_analysis_code:
            condition_args["capture_failed_analysis_code"] = True
        row = run_condition(dataset, provider, model or None, repair, 0, repeat, base, **condition_args)
        row["git_revision"] = revisions
        coverage = row.get("insight_coverage")
        coverage_text = f"{coverage:.2f}" if coverage is not None else "n/a"
        print(f"{dataset:10s} {provider:11s} repair={str(repair):5s} rep={repeat} "
              f"coverage={coverage_text} status={row['status']}")
        if row["status"] == "failed":
            stopped_on_failure = True
            break

    experiment["status"] = "stopped_on_failure" if stopped_on_failure else "completed"
    experiment["finished_at"] = datetime.now(timezone.utc).isoformat()
    if real_providers:
        experiment["budget_state"] = str(bounded_ledger_path) if bounded_attestation else "budget.json"
        if bounded_attestation:
            _atomic_text(out / "budget.json", json.dumps(budget.snapshot(), indent=2) + "\n")
    _atomic_text(out / "experiment.json", json.dumps(experiment, indent=2) + "\n")

    print(f"\nWrote {out / 'results.csv'} and {out / 'results.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
