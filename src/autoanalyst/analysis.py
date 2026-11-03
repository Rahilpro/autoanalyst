
"""Plan (LLM) -> execute (sandbox) -> register results as facts."""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import Settings
from .facts import FactLedger
from .llm import BaseLLM, LLMFormatError, complete_json, extract_json
from .logging_utils import get_logger, log
from .prompts import PLAN_SYSTEM, REPAIR_CODE_SYSTEM, plan_prompt, repair_code_prompt
from .sandbox import run_code

logger = get_logger()


@dataclass
class StepOutcome:
    id: str
    title: str
    rationale: str
    code: str
    ok: bool
    error: str = ""
    attempts: int = 1
    chart: dict | None = None
    fact_ids: list[str] = field(default_factory=list)
    duration_s: float = 0.0
    diagnostics: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def _validate_plan(obj: dict) -> None:
    steps = obj.get("steps")
    if not isinstance(steps, list):
        raise ValueError("'steps' must be a list")

    for i, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise ValueError(f"step {i} must be an object")

        for key in ("title", "code"):
            value = step.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(
                    f"step {i} needs non-empty string '{key}'"
                )

        if "rationale" in step and not isinstance(
            step["rationale"], str
        ):
            raise ValueError(
                f"step {i} needs string 'rationale'"
            )


def _validate_code(obj: dict) -> None:
    code = obj.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ValueError("'code' must be a non-empty string")


def _step_failure_diagnostics(step_id: str, result, *, repair_attempted: bool = False,
                              provider_repair_failed: bool = False) -> dict:
    error_line = (result.error or "").splitlines()[0].strip()
    error_type = error_line.split(":", 1)[0].strip()
    match = re.fullmatch(r"(?:[A-Za-z_][A-Za-z0-9_]*\.)*([A-Z][A-Za-z0-9_]{0,63})", error_type)
    safe_type = result.meta.get("safe_exception_type") if isinstance(result.meta, dict) else None
    if not isinstance(safe_type, str) or not re.fullmatch(r"[A-Z][A-Za-z0-9_]{0,63}", safe_type):
        safe_type = match.group(1) if match else None
    lowered = error_line.lower()
    if result.blocked:
        category = "sandbox_blocked"
    elif "timeout" in lowered or "timed out" in lowered:
        category = "sandbox_timeout"
    elif "syntaxerror" in lowered or "invalid syntax" in lowered:
        category = "invalid_generated_code"
    else:
        category = "sandbox_execution_failure"
    diagnostics = {
        "step_id": step_id,
        "error_category": category,
        "safe_exception_type": safe_type,
        "sandbox_blocked": bool(result.blocked),
        "repair_attempted": bool(repair_attempted),
        "provider_repair_failed": bool(provider_repair_failed),
    }
    meta = result.meta if isinstance(result.meta, dict) else {}
    phase = meta.get("sandbox_phase")
    if phase in {"analysis_code", "result_normalization", "chart_normalization"}:
        diagnostics["sandbox_phase"] = phase
    line = meta.get("analysis_line")
    if isinstance(line, int) and not isinstance(line, bool) and 1 <= line <= 10_000:
        diagnostics["analysis_line"] = line
    return diagnostics


def _safe_step_error_summary(diagnostics: dict) -> str:
    if diagnostics.get("sandbox_blocked"):
        return "blocked by static check"
    if diagnostics.get("error_category") == "sandbox_timeout":
        return "sandbox execution timed out"
    if diagnostics.get("error_category") == "invalid_generated_code":
        return "generated code has invalid syntax"
    safe_type = diagnostics.get("safe_exception_type")
    return f"{safe_type}: sandbox execution failed" if safe_type else "sandbox execution failed"


def plan_steps(llm: BaseLLM, profile_view: dict, issues: list[dict], goal: str, settings: Settings) -> list[dict]:
    try:
        obj = complete_json(llm, PLAN_SYSTEM, plan_prompt(profile_view, issues, goal, settings.max_steps),
                            stage="plan", validate=_validate_plan, max_tokens=6000)
    except LLMFormatError as exc:
        log(logger, "plan_failed", error=str(exc))
        return []
    steps = obj["steps"][: settings.max_steps]
    for i, s in enumerate(steps, 1):
        s["id"] = f"S{i}"
        s.setdefault("rationale", "")
    return steps


def _register_facts(step_id: str, title: str, result: dict, ledger: FactLedger) -> list[str]:
    ids = []
    for key, val in result.items():
        if isinstance(val, dict):
            for sub, v in val.items():
                ids.append(ledger.add(step_id, f"{title} | {key} [{sub}]", v,
                                      metric=str(key), entity=str(sub)))
        elif isinstance(val, list):
            for i, v in enumerate(val, 1):
                ids.append(ledger.add(step_id, f"{title} | {key} [item {i}]", v))
        else:
            ids.append(ledger.add(step_id, f"{title} | {key}", val))
    return ids


def execute_steps(steps: list[dict], dataset_path: Path, ledger: FactLedger, llm: BaseLLM, profile_view: dict,
                  settings: Settings, *, capture_failed_analysis_code: bool = False,
                  capture_source_path: Path | None = None) -> list[StepOutcome]:
    outcomes: list[StepOutcome] = []
    for step in steps:
        code, attempts, res = step["code"], 0, None
        diagnostics = {}

        # UPDATED 1: Track duration across all execution attempts.
        total_duration_s = 0.0

        while True:
            attempts += 1
            res = run_code(code, dataset_path, timeout_s=settings.sandbox_timeout_s,
                           memory_mb=settings.sandbox_memory_mb)

            # UPDATED 2: Include each attempt's execution time.
            total_duration_s += res.duration_s

            log(logger, "step_run", step=step["id"], ok=res.ok, attempts=attempts, blocked=res.blocked,
                duration_s=round(res.duration_s, 2))
            if res.ok:
                break
            diagnostics = _step_failure_diagnostics(
                step["id"], res,
                repair_attempted=diagnostics.get("repair_attempted", False),
                provider_repair_failed=diagnostics.get("provider_repair_failed", False),
            )
            diagnostics["analysis_code_sha256"] = hashlib.sha256(code.encode("utf-8")).hexdigest()
            if capture_failed_analysis_code:
                from .sandbox_diagnostics import capture_failed_code

                try:
                    captured = capture_failed_code(code, capture_source_path or dataset_path,
                                                   diagnostics=diagnostics)
                    diagnostics["code_capture_status"] = "captured" if captured else "refused"
                except Exception:
                    diagnostics["code_capture_status"] = "failed"
            if res.blocked or attempts > settings.max_step_repairs:
                break  # blocked code is never "repaired": that would invite probing the sandbox
            try:
                diagnostics["repair_attempted"] = True
                safe_error = _safe_step_error_summary(diagnostics)
                code = complete_json(llm, REPAIR_CODE_SYSTEM, repair_code_prompt(code, safe_error, profile_view),
                                     stage="repair_code", validate=_validate_code)["code"]
            except LLMFormatError:
                diagnostics["provider_repair_failed"] = True
                break
            except Exception as exc:
                diagnostics["provider_repair_failed"] = bool(
                    getattr(exc, "provider_request_failed", False) or getattr(exc, "http_status", None) is not None
                )
                exc.step_failure = diagnostics.copy()
                raise

        # UPDATED 3: Store total execution duration, not just final attempt.
        safe_error = _safe_step_error_summary(diagnostics) if not res.ok else ""
        out = StepOutcome(step["id"], step["title"], step.get("rationale", ""), code, res.ok, safe_error,
                          attempts, res.chart, [], total_duration_s, diagnostics)
        if res.ok:
            out.fact_ids = _register_facts(step["id"], step["title"], res.result, ledger)
        outcomes.append(out)
    return outcomes


__all__ = ["StepOutcome", "plan_steps", "execute_steps", "extract_json"]
