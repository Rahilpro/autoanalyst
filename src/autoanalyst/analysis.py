
"""Plan (LLM) -> execute (sandbox) -> register results as facts."""

from __future__ import annotations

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
                  settings: Settings) -> list[StepOutcome]:
    outcomes: list[StepOutcome] = []
    for step in steps:
        code, attempts, res = step["code"], 0, None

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
            if res.ok or res.blocked or attempts > settings.max_step_repairs:
                break  # blocked code is never "repaired": that would invite probing the sandbox
            try:
                code = complete_json(llm, REPAIR_CODE_SYSTEM, repair_code_prompt(code, res.error, profile_view),
                                     stage="repair_code", validate=_validate_code)["code"]
            except LLMFormatError:
                break

        # UPDATED 3: Store total execution duration, not just final attempt.
        out = StepOutcome(step["id"], step["title"], step.get("rationale", ""), code, res.ok, res.error,
                          attempts, res.chart, [], total_duration_s)
        if res.ok:
            out.fact_ids = _register_facts(step["id"], step["title"], res.result, ledger)
        outcomes.append(out)
    return outcomes


__all__ = ["StepOutcome", "plan_steps", "execute_steps", "extract_json"]
