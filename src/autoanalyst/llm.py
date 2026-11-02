
"""Provider-agnostic LLM layer: retries with backoff, disk cache, cost/latency tracking,
and strict JSON extraction. Real providers are imported lazily so they stay optional."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import Settings
from .logging_utils import get_logger, log

logger = get_logger()

# USD per 1M tokens (input, output). Approximate and user-editable: verify against provider pricing.
PRICES: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (3.0, 15.0),
    "claude-opus-5-5": (15.0, 75.0),
    "claude-haiku-4-5-20251001": (1.0, 5.0),
    "gpt-5-mini": (0.25, 2.0),
    "gpt-5.6-terra": (2.0, 12.0),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.5, 10.0),
    "gemini-3.8-flash": (0.75, 3.75),  # official introductory rates through 2026-12-31; checked 2026-10-28
    "gemini-3.6-flash": (0.75, 3.75),  # official standard rates through 2026-12-31; checked 2026-10-28
    "gemini-3.5-flash": (1.50, 9.0),
}
FREE_MODELS = {"mock-analyst-1", "mock-noisy-1"}
GEMINI_FREE_TIER_MODELS = {"gemini-3.8-flash", "gemini-3.6-flash"}
GEMINI_FREE_TIER_PRICES = {"gemini-3.8-flash": (0.0, 0.0), "gemini-3.6-flash": (0.0, 0.0)}
GEMINI_FREE_TIER_PROBE_MODELS = {"gemini-3.8-flash", "gemini-3.6-flash"}
PRICED_PROVIDERS = {"anthropic", "openai", "gemini"}
KEY_ENV = {"anthropic": ("ANTHROPIC_API_KEY",), "openai": ("OPENAI_API_KEY",),
           "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY")}
TIMEOUT_S = 120
GEMINI_PROBE_TIMEOUT_S = 20
GEMINI_BOUNDED_INPUT_OVERHEAD = 1_024


class ConfigError(Exception):
    """Missing API key, unknown provider, or similar setup problem (not the caller's data)."""


class BudgetExceededError(RuntimeError):
    """A per-run or experiment-wide LLM spending limit was reached."""


class LLMFormatError(RuntimeError):
    """The model could not produce valid JSON in the expected shape."""


@dataclass
class LLMResponse:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0
    model: str = ""
    cached: bool = False
    paid_tier_equivalent_cost_usd: float | None = None
    billable_cost_usd: float | None = None


def estimate_cost(model: str, tokens_in: int, tokens_out: int) -> float:
    if model in FREE_MODELS:
        return 0.0
    try:
        pin, pout = PRICES[model]
    except KeyError as exc:
        raise ConfigError(f"No cost estimate configured for model '{model}'") from exc
    return (tokens_in * pin + tokens_out * pout) / 1_000_000


def validate_gemini_free_tier_attestation(
    path: str | Path, *, model: str, max_api_attempts: int, input_token_floor: int,
    now: datetime | None = None,
) -> dict:
    """Validate operator-checked AI Studio tier/quota evidence; never contacts Google."""
    try:
        attestation = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Gemini free-tier attestation is unavailable or invalid: {type(exc).__name__}") from None
    if model not in GEMINI_FREE_TIER_PRICES:
        raise ConfigError(f"model '{model}' has no verified free-tier pricing; refusing free-tier mode")
    if (attestation.get("schema_version") != 1 or attestation.get("provider") != "gemini" or
            attestation.get("model_id") != model or attestation.get("usage_tier") != "free" or
            attestation.get("project_billing_enabled") is not False or
            attestation.get("model_available_in_free_tier") is not True or
            attestation.get("model_quota_confirmed") is not True or
            attestation.get("operator_confirmed") is not True or
            not isinstance(attestation.get("evidence_source"), str) or not attestation["evidence_source"].strip()):
        raise ConfigError("Gemini free-tier attestation must confirm this model, free project tier, disabled billing, and quota")
    try:
        checked = datetime.fromisoformat(attestation["checked_at_utc"].replace("Z", "+00:00"))
        pricing_date = date.fromisoformat(attestation["pricing_verified_at"])
        if checked.tzinfo is None:
            raise ValueError
        checked = checked.astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError):
        raise ConfigError("Gemini free-tier attestation needs UTC check and pricing dates") from None
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    age = now - checked
    if age < -timedelta(minutes=5) or age > timedelta(hours=24):
        raise ConfigError("Gemini free-tier attestation is stale or future-dated; recheck within 24 hours")
    if pricing_date != now.date():
        raise ConfigError("Gemini free-tier pricing snapshot is not current for today")
    expected_paid = {"input": PRICES[model][0], "output": PRICES[model][1]}
    if (attestation.get("free_rate_usd_per_million_tokens") != {"input": 0.0, "output": 0.0} or
            attestation.get("paid_equivalent_rate_usd_per_million_tokens") != expected_paid):
        raise ConfigError("Gemini free/paid-equivalent pricing snapshot differs from verified local rates")
    limits = attestation.get("quota_limits")
    if not isinstance(limits, dict):
        raise ConfigError("Gemini configured quota limits are missing")
    limit_keys = ("requests_per_minute", "input_tokens_per_minute", "requests_per_day")
    if any(isinstance(limits.get(key), bool) or not isinstance(limits.get(key), int) for key in limit_keys):
        raise ConfigError("Gemini configured quota limits must be integer counts")
    try:
        requests_per_minute = int(limits["requests_per_minute"])
        input_per_minute = int(limits["input_tokens_per_minute"])
        requests_per_day = int(limits["requests_per_day"])
    except (KeyError, TypeError, ValueError):
        raise ConfigError("Gemini configured quota limits are incomplete") from None
    if min(requests_per_minute, input_per_minute, requests_per_day) <= 0:
        raise ConfigError("Gemini configured quota limit is zero or unknown; refusing free-tier execution")
    if model == "gemini-3.6-flash" and limits.get("model_id") != model:
        raise ConfigError("Gemini 3.6 Flash quota evidence must identify the selected model")
    if max_api_attempts > requests_per_day or max_api_attempts > requests_per_minute:
        raise ConfigError("local request-attempt cap exceeds configured daily or per-minute request limit")
    if max_api_attempts * input_token_floor > input_per_minute:
        raise ConfigError("local input-token budget exceeds configured input TPM limit")

    usage = attestation.get("observed_usage")
    if not isinstance(usage, dict):
        raise ConfigError("Gemini observed usage must be recorded separately from configured limits")
    if usage.get("status") == "unavailable":
        if any(usage.get(key) is not None for key in
               ("requests_today", "input_tokens_current_minute", "observed_at_utc")):
            raise ConfigError("unavailable Gemini usage must use null values, not inferred counts or timestamps")
        raise ConfigError("Gemini usage telemetry unavailable; remaining quota cannot be established, refusing execution")
    if usage.get("status") != "available":
        raise ConfigError("Gemini observed usage status must be available or unavailable")
    usage_keys = ("requests_today", "input_tokens_current_minute")
    if any(isinstance(usage.get(key), bool) or not isinstance(usage.get(key), int) for key in usage_keys):
        raise ConfigError("available Gemini usage must contain integer observed counts")
    try:
        requests_today_used = int(usage["requests_today"])
        input_tokens_minute_used = int(usage["input_tokens_current_minute"])
        usage_checked = datetime.fromisoformat(usage["observed_at_utc"].replace("Z", "+00:00"))
        if usage_checked.tzinfo is None:
            raise ValueError
        usage_checked = usage_checked.astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ConfigError("available Gemini usage needs counts and a timezone-aware observation timestamp") from None
    usage_age = now - usage_checked
    if usage_age < -timedelta(minutes=5) or usage_age > timedelta(minutes=1):
        raise ConfigError("Gemini quota usage observation is stale or future-dated; recheck current usage")
    if min(requests_today_used, input_tokens_minute_used) < 0:
        raise ConfigError("Gemini observed usage counts cannot be negative")
    remaining_requests = requests_per_day - requests_today_used
    remaining_input_per_minute = input_per_minute - input_tokens_minute_used
    if remaining_requests < max_api_attempts:
        raise ConfigError("confirmed remaining daily request quota is insufficient for configured attempt cap")
    if remaining_input_per_minute < max_api_attempts * input_token_floor:
        raise ConfigError("confirmed remaining input TPM is insufficient for configured attempt cap")
    return {
        "provider": "gemini", "model_id": model, "usage_tier": "free",
        "project_billing_enabled": False, "checked_at_utc": checked.isoformat(),
        "pricing_verified_at": pricing_date.isoformat(),
        "free_rate_usd_per_million_tokens": {"input": 0.0, "output": 0.0},
        "paid_equivalent_rate_usd_per_million_tokens": expected_paid,
        "quota_limits": {"requests_per_minute": requests_per_minute,
                         "input_tokens_per_minute": input_per_minute,
                         "requests_per_day": requests_per_day,
                         **({"model_id": model} if model == "gemini-3.6-flash" else {})},
        "observed_usage": {"status": "available", "requests_today": requests_today_used,
                           "input_tokens_current_minute": input_tokens_minute_used,
                           "observed_at_utc": usage_checked.isoformat()},
        "remaining_quota": {"requests_today": remaining_requests,
                            "input_tokens_current_minute": remaining_input_per_minute},
        "local_input_token_budget": max_api_attempts * input_token_floor,
        "evidence_source": attestation["evidence_source"].strip(),
    }


def validate_gemini_bounded_pilot_attestation(
    path: str | Path, *, model: str, max_api_attempts: int,
    now: datetime | None = None,
) -> dict:
    """Validate operator assertions for a bounded run without inventing usage telemetry.

    This is intentionally separate from the strict telemetry-based validator. The
    operator asserts exclusive project use and no calls since the current Pacific
    daily reset; those assertions are assumptions, not provider-observed counters.
    """
    try:
        proof = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"bounded Gemini pilot attestation is unavailable or invalid: {type(exc).__name__}") from None
    if model != "gemini-3.6-flash":
        raise ConfigError("bounded Free Tier pilot mode only supports gemini-3.6-flash")
    if max_api_attempts != 4:
        raise ConfigError("bounded Free Tier pilot requires exactly four total API attempts")
    if (proof.get("schema_version") != 1 or proof.get("mode") != "exclusive_free_tier_pilot" or
            proof.get("provider") != "gemini" or proof.get("model_id") != model or
            proof.get("usage_tier") != "free"):
        raise ConfigError("bounded pilot attestation must identify Gemini 3.6 on the Free Tier")
    confirmations = (
        ("project_billing_enabled", False, "project billing must be disabled"),
        ("key_association_confirmed", True, "active key association must be confirmed"),
        ("model_available_in_free_tier", True, "model Free Tier availability must be confirmed"),
        ("model_quota_confirmed", True, "model-specific quota must be confirmed"),
        ("exclusive_use_confirmed", True, "exclusive project use must be confirmed"),
        ("no_api_usage_since_reset_confirmed", True, "no API usage since reset must be confirmed"),
        ("single_execution_host_confirmed", True, "single execution host must be confirmed"),
        ("operator_confirmed", True, "operator confirmation is required"),
    )
    for key, expected, message in confirmations:
        if proof.get(key) is not expected:
            raise ConfigError(message)
    if not isinstance(proof.get("project_id"), str) or len(proof["project_id"].strip()) < 6:
        raise ConfigError("bounded pilot needs the selected Google project ID to scope its persistent ledger")
    if (not isinstance(proof.get("evidence_source"), str) or not proof["evidence_source"].strip() or
            proof.get("usage_basis") != "operator_exclusive_project_since_daily_reset"):
        raise ConfigError("bounded pilot must identify its evidence source and operator-confirmation usage basis")
    if "observed_usage" in proof or any(key in proof for key in
                                         ("requests_today", "input_tokens_current_minute", "remaining_quota")):
        raise ConfigError("bounded mode must not contain inferred or telemetry usage counts")
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    try:
        checked = datetime.fromisoformat(proof["checked_at_utc"].replace("Z", "+00:00"))
        reset = datetime.fromisoformat(proof["reset_boundary_utc"].replace("Z", "+00:00"))
        pricing_date = date.fromisoformat(proof["pricing_verified_at"])
        if checked.tzinfo is None or reset.tzinfo is None:
            raise ValueError
        checked, reset = checked.astimezone(timezone.utc), reset.astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ConfigError("bounded pilot requires timezone-aware check/reset timestamps and a pricing date") from None
    if now - checked < timedelta(minutes=-5) or now - checked > timedelta(minutes=10):
        raise ConfigError("bounded pilot confirmation is stale or future-dated; reconfirm immediately before execution")
    if pricing_date != now.date():
        raise ConfigError("bounded pilot pricing snapshot is not verified for today")
    pacific = ZoneInfo("America/Los_Angeles")
    expected_reset = datetime.combine(now.astimezone(pacific).date(), datetime.min.time(), pacific).astimezone(timezone.utc)
    if reset != expected_reset:
        raise ConfigError("bounded pilot must use the current midnight Pacific quota-reset boundary")
    if checked < reset or now < reset:
        raise ConfigError("bounded pilot must be attested after today's Pacific quota reset")
    expected_paid = {"input": PRICES[model][0], "output": PRICES[model][1]}
    if (proof.get("free_rate_usd_per_million_tokens") != {"input": 0.0, "output": 0.0} or
            proof.get("paid_equivalent_rate_usd_per_million_tokens") != expected_paid):
        raise ConfigError("bounded pilot pricing differs from the verified local model price table")
    limits = proof.get("quota_limits")
    keys = ("requests_per_minute", "input_tokens_per_minute", "requests_per_day")
    if (not isinstance(limits, dict) or limits.get("model_id") != model or
            any(isinstance(limits.get(key), bool) or not isinstance(limits.get(key), int) for key in keys)):
        raise ConfigError("bounded pilot needs integer, model-specific AI Studio quota limits")
    rpm, tpm, rpd = (limits[key] for key in keys)
    if rpm < max_api_attempts or rpd < max_api_attempts:
        raise ConfigError("AI Studio RPM/RPD limits are below the four-attempt cap")
    input_budget = max_api_attempts * (Settings().experiment_input_token_floor + GEMINI_BOUNDED_INPUT_OVERHEAD)
    if tpm < input_budget:
        raise ConfigError(f"AI Studio input TPM is below the {input_budget:,}-token bounded input ceiling")
    return {
        "mode": "exclusive_free_tier_pilot",
        "model_id": model,
        "project_fingerprint": hashlib.sha256(proof["project_id"].strip().encode()).hexdigest()[:20],
        "usage_basis": "operator_exclusive_project_since_daily_reset",
        "provider_usage_telemetry": "unavailable; not represented as observed counts",
        "quota_limits": {"model_id": model, **{key: limits[key] for key in keys}},
        "reset_boundary_utc": reset.isoformat(),
        "checked_at_utc": checked.isoformat(),
        "pricing_verified_at": pricing_date.isoformat(),
        "local_max_api_attempts": max_api_attempts,
        "local_input_token_ceiling": input_budget,
        "input_token_safety_basis": "UTF-8 prompt byte bound plus 1,024-token per-request allowance",
        "min_seconds_between_request_starts": 15,
        "evidence_source": proof["evidence_source"].strip(),
    }


class ExperimentBudget:
    """Persistent serializable estimate ledger. Failed or interrupted calls retain their reservation."""

    def __init__(self, path: str | Path, *, budget_usd: float, max_api_attempts: int,
                 max_input_tokens: int | None = None, min_request_interval_s: float = 0):
        if (not math.isfinite(float(budget_usd)) or budget_usd <= 0 or max_api_attempts <= 0 or
                (max_input_tokens is not None and max_input_tokens <= 0) or
                not math.isfinite(float(min_request_interval_s)) or min_request_interval_s < 0):
            raise ValueError("experiment budget must be finite and positive; API attempt limit must be positive")
        self.path = Path(path)
        self.lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        self.budget_usd = float(budget_usd)
        self.max_api_attempts = int(max_api_attempts)
        self.max_input_tokens = int(max_input_tokens) if max_input_tokens is not None else None
        self.min_request_interval_s = float(min_request_interval_s)
        with self._locked():
            state = self._read_state()
            if state is None:
                self._write_state(self._empty_state())
            else:
                self._validate_state(state)

    def _empty_state(self) -> dict:
        return {"schema_version": 1, "budget_usd": self.budget_usd,
                "max_api_attempts": self.max_api_attempts, "max_input_tokens": self.max_input_tokens,
                "min_request_interval_s": self.min_request_interval_s,
                "attempts": []}

    @contextmanager
    def _locked(self):
        try:
            import fcntl
        except ImportError as exc:  # Fail closed where interprocess locking is unavailable.
            raise RuntimeError("experiment budget requires OS file locking") from exc
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def _read_state(self) -> dict | None:
        if not self.path.exists():
            return None
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _validate_state(self, state: dict) -> None:
        if (state.get("schema_version") != 1 or
                state.get("budget_usd") != self.budget_usd or
                state.get("max_api_attempts") != self.max_api_attempts or
                state.get("max_input_tokens") != self.max_input_tokens or
                state.get("min_request_interval_s", 0) != self.min_request_interval_s or
                not isinstance(state.get("attempts"), list)):
            raise ValueError("saved experiment budget settings do not match; refusing to reset budget state")

    def _write_state(self, state: dict) -> None:
        tmp = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex}.tmp")
        try:
            tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
        finally:
            tmp.unlink(missing_ok=True)

    def reserve(self, model: str, stage: str, input_token_bound: int, output_token_bound: int) -> str:
        if input_token_bound < 0 or output_token_bound < 0:
            raise ValueError("token bounds cannot be negative")
        estimate = estimate_cost(model, input_token_bound, output_token_bound)
        with self._locked():
            state = self._read_state()
            self._validate_state(state)
            spent = sum(float(item["estimated_cost_usd"]) for item in state["attempts"])
            input_reserved = sum(int(item["input_token_bound"]) for item in state["attempts"])
            if len(state["attempts"]) >= self.max_api_attempts:
                raise BudgetExceededError("experiment API attempt limit reached")
            if self.max_input_tokens is not None and input_reserved + input_token_bound > self.max_input_tokens:
                raise BudgetExceededError("remaining attested Gemini input-token quota is insufficient")
            if spent + estimate > self.budget_usd + 1e-12:
                raise BudgetExceededError("remaining experiment budget is insufficient for conservative request estimate")
            reservation_id = uuid.uuid4().hex
            state["attempts"].append({
                "reservation_id": reservation_id, "model_id": model, "stage": stage,
                "status": "reserved", "input_token_bound": input_token_bound,
                "output_token_bound": output_token_bound, "reserved_cost_usd": estimate,
                "estimated_cost_usd": estimate, "usage_tokens_in": None, "usage_tokens_out": None,
                "request_started_at": None,
                "estimate_basis": "conservative request reservation; not provider billing",
            })
            self._write_state(state)
        return reservation_id

    def claim_pilot(self, experiment_id: str) -> None:
        """Allow only one bounded evaluation to claim a project/reset-day ledger."""
        with self._locked():
            state = self._read_state()
            self._validate_state(state)
            if state.get("bounded_pilot_id"):
                raise BudgetExceededError("bounded project/reset-day ledger is already claimed; refusing another run")
            state["bounded_pilot_id"] = experiment_id
            self._write_state(state)

    @contextmanager
    def request_slot(self, reservation_id: str):
        """Persist and pace one request start while holding the shared ledger lock."""
        with self._locked():
            state = self._read_state()
            self._validate_state(state)
            row = self._reservation(state, reservation_id)
            if row.get("request_started_at") is not None:
                raise BudgetExceededError("request reservation was already started")
            prior = [item.get("request_started_at") for item in state["attempts"]
                     if item.get("request_started_at") is not None]
            if prior and self.min_request_interval_s:
                delay = self.min_request_interval_s - (time.time() - max(prior))
                if delay > 0:
                    time.sleep(delay)
            started = time.time()
            row["request_started_at"] = started
            row["status"] = "request_started"
            self._write_state(state)
            yield started

    def settle(self, reservation_id: str, input_tokens: int | None, output_tokens: int | None) -> None:
        with self._locked():
            state = self._read_state()
            self._validate_state(state)
            row = self._reservation(state, reservation_id)
            if input_tokens is None or output_tokens is None or input_tokens <= 0 or output_tokens <= 0:
                row["status"] = "completed_usage_unavailable"
                row["estimate_basis"] = "retained conservative reservation; provider usage unavailable"
            else:
                row["status"] = "completed_usage_estimate"
                row["usage_tokens_in"] = int(input_tokens)
                row["usage_tokens_out"] = int(output_tokens)
                row["estimated_cost_usd"] = estimate_cost(row["model_id"], int(input_tokens), int(output_tokens))
                row["estimate_basis"] = "provider token usage multiplied by local price table; not provider billing"
            self._write_state(state)

    def fail(self, reservation_id: str) -> None:
        with self._locked():
            state = self._read_state()
            self._validate_state(state)
            row = self._reservation(state, reservation_id)
            row["status"] = "failed_usage_unknown"
            row["estimate_basis"] = "full conservative reservation retained; failed call billing unknown"
            self._write_state(state)

    @staticmethod
    def _reservation(state: dict, reservation_id: str) -> dict:
        for row in state["attempts"]:
            if row["reservation_id"] == reservation_id:
                return row
        raise ValueError("budget reservation was not found")

    def snapshot(self) -> dict:
        with self._locked():
            state = self._read_state()
            self._validate_state(state)
        return {**state, "api_attempts": len(state["attempts"]),
                "input_tokens_reserved": sum(int(item["input_token_bound"]) for item in state["attempts"]),
                "output_tokens_reserved": sum(int(item["output_token_bound"]) for item in state["attempts"]),
                "estimated_spend_usd": round(sum(float(item["estimated_cost_usd"])
                                                   for item in state["attempts"]), 8),
                "remaining_estimate_usd": round(self.budget_usd - sum(float(item["estimated_cost_usd"])
                                                                        for item in state["attempts"]), 8),
                "billing_status": "estimate_only; reconcile against provider invoice"}

    def copy_to(self, target: str | Path) -> Path:
        """Copy a validated persistent ledger to a new experiment without altering its source."""
        target_path = Path(target)
        with self._locked():
            state = self._read_state()
            self._validate_state(state)
            if target_path.exists():
                raise FileExistsError(f"budget state already exists: {target_path}")
            target_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = target_path.with_name(f".{target_path.name}.{uuid.uuid4().hex}.tmp")
            try:
                tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
                os.replace(tmp, target_path)
            finally:
                tmp.unlink(missing_ok=True)
        return target_path


TRANSIENT_CODES = {408, 409, 429, 500, 502, 503, 504, 529}
TRANSIENT_WORDS = ("unavailable", "overloaded", "high demand", "rate limit", "resource exhausted", "timed out",
                   "timeout", "temporarily", "try again", "connection")


# NEW: Detect provider-advertised retry waits.
DELAY_JSON = re.compile(r"retryDelay['\"]?\s*:\s*['\"](\d+(?:\.\d+)?)s", re.I)
DELAY_TEXT = re.compile(r"retry in\s+(?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?", re.I)
LONG_WAIT_S = 120


# NEW: Parse retry delays from provider errors.
def retry_after_seconds(exc: Exception) -> float | None:
    """Extract a retry delay in seconds if the provider supplied one."""
    message = str(exc)
    match = DELAY_JSON.search(message)
    if match:
        return float(match.group(1))

    match = DELAY_TEXT.search(message)
    if match and any(value is not None for value in match.groups()):
        hours, minutes, seconds = (
            float(value) if value else 0.0 for value in match.groups()
        )
        return hours * 3600 + minutes * 60 + seconds
    return None


# UPDATED: Avoid retrying daily quota exhaustion.
def is_transient(exc: Exception) -> bool:
    """Retry short temporary failures, not daily quota exhaustion or long waits."""
    message = f"{type(exc).__name__} {exc}".lower()
    delay = retry_after_seconds(exc)
    if (any(token in message for token in ("perday", "per_day", "daily quota", "quota exceeded",
                                           "quota_exceeded", "requests per day", "tokens per day")) or
            (delay is not None and delay > LONG_WAIT_S)):
        return False

    for attr in ("status_code", "code", "http_status"):
        code = getattr(exc, attr, None)
        if isinstance(code, int):
            return code in TRANSIENT_CODES
    return any(word in message for word in TRANSIENT_WORDS)


# NEW: Improve error messages.
def explain(exc: Exception) -> str:
    """Show an actionable message when a provider says to wait hours."""
    delay = retry_after_seconds(exc)
    if delay is not None and delay > LONG_WAIT_S:
        return (
            f"quota exhausted; provider requested a wait of about {delay / 3600:.1f} hours. "
            "Use another available model or the offline mock provider."
        )
    if "perday" in str(exc).lower() or "per_day" in str(exc).lower():
        return "daily quota exhausted; wait for the provider quota to reset."
    return str(exc)


class BaseLLM:
    """Template: caching + retry + usage accounting around a provider `_call`."""

    name = "base"

    def __init__(self, model: str, settings: Settings | None = None, use_cache: bool | None = None):
        self.model = model
        self.settings = settings or Settings()
        self.use_cache = self.settings.use_cache if use_cache is None else use_cache
        self.usage: list[dict] = []
        self.provider_request_attempts = 0
        self.unknown_usage_calls = 0
        self.provider_retry_events: list[dict] = []
        self.free_tier_attestation = None
        self.bounded_free_tier_attestation = None
        if self.settings.billing_mode == "gemini_free":
            if self.name != "gemini":
                raise ConfigError("gemini_free billing mode is valid only for Gemini")
            if not all((self.settings.gemini_free_tier_attestation,
                        self.settings.experiment_budget_path, self.settings.experiment_budget_usd,
                        self.settings.experiment_max_api_attempts, self.settings.experiment_max_input_tokens)):
                raise ConfigError("Gemini free-tier mode requires attestation and persistent attempt/token budget")
            self.free_tier_attestation = validate_gemini_free_tier_attestation(
                self.settings.gemini_free_tier_attestation, model=self.model,
                max_api_attempts=self.settings.experiment_max_api_attempts,
                input_token_floor=self.settings.experiment_input_token_floor,
            )
            if (self.settings.experiment_max_input_tokens !=
                    self.free_tier_attestation["local_input_token_budget"]):
                raise ConfigError("configured Gemini input-token cap does not match the conservative local budget")
        elif self.settings.billing_mode == "gemini_bounded_free":
            if self.name != "gemini":
                raise ConfigError("gemini_bounded_free billing mode is valid only for Gemini")
            if not all((self.settings.gemini_bounded_pilot_attestation,
                        self.settings.experiment_budget_path, self.settings.experiment_budget_usd,
                        self.settings.experiment_max_api_attempts, self.settings.experiment_max_input_tokens)):
                raise ConfigError("bounded Gemini mode requires its separate attestation and persistent budgets")
            self.bounded_free_tier_attestation = validate_gemini_bounded_pilot_attestation(
                self.settings.gemini_bounded_pilot_attestation, model=self.model,
                max_api_attempts=self.settings.experiment_max_api_attempts,
            )
            if (self.settings.experiment_max_input_tokens !=
                    self.bounded_free_tier_attestation["local_input_token_ceiling"]):
                raise ConfigError("bounded Gemini input cap differs from the validated TPM ceiling")
        elif self.settings.billing_mode != "standard":
            raise ConfigError(f"unknown billing mode '{self.settings.billing_mode}'")
        if self.settings.gemini_bounded_transient_retries not in (0, 1):
            raise ConfigError("bounded Gemini transient retries must be 0 or 1")
        if self.settings.gemini_bounded_transient_retries and self.settings.billing_mode != "gemini_bounded_free":
            raise ConfigError("Gemini bounded transient retries are available only in bounded Free Tier mode")
        budget_values = (self.settings.experiment_budget_path, self.settings.experiment_budget_usd,
                         self.settings.experiment_max_api_attempts)
        if any(value is not None for value in budget_values) and not all(value is not None for value in budget_values):
            raise ConfigError("experiment budget path, USD limit, and API attempt limit must be configured together")
        self.experiment_budget = (
            ExperimentBudget(self.settings.experiment_budget_path,
                             budget_usd=self.settings.experiment_budget_usd,
                             max_api_attempts=self.settings.experiment_max_api_attempts,
                             max_input_tokens=self.settings.experiment_max_input_tokens,
                             min_request_interval_s=(15 if self.settings.billing_mode == "gemini_bounded_free" else 0))
            if self.name in PRICED_PROVIDERS and all(value is not None for value in budget_values) else None
        )

    # -- provider hook ----------------------------------------------------------------------
    def _call(self, system: str, user: str, max_tokens: int, temperature: float) -> LLMResponse:
        raise NotImplementedError

    # -- public API -------------------------------------------------------------------------
    def complete(
        self, system: str, user: str, *, stage: str = "llm", max_tokens: int = 4000, temperature: float = 0.0
    ) -> LLMResponse:
        if self.name in PRICED_PROVIDERS and self.model not in PRICES:
            raise ConfigError(f"No cost estimate configured for model '{self.model}'")
        key = hashlib.sha256(
            json.dumps([self.name, self.model, system, user, max_tokens, temperature]).encode()
        ).hexdigest()
        cache_file = self.settings.cache_dir / f"{key}.json"
        if self.use_cache and cache_file.exists():
            data = json.loads(cache_file.read_text())
            resp = LLMResponse(**{**data, "cached": True, "cost_usd": 0.0, "billable_cost_usd": 0.0,
                                  "latency_s": 0.0})
            self._record(stage, resp)
            return resp

        spent = sum(u["paid_tier_equivalent_cost_usd"] for u in self.usage)
        if spent >= self.settings.max_cost_usd:
            raise BudgetExceededError(
                f"LLM spend ${spent:.4f} reached the per-run cap ${self.settings.max_cost_usd:.2f} (AA_MAX_COST_USD)")
        last_exc: Exception | None = None
        bounded_pilot = self.settings.billing_mode == "gemini_bounded_free"
        max_attempts = (1 + self.settings.gemini_bounded_transient_retries) if bounded_pilot else 5
        last_safe_error: RuntimeError | None = None
        retry_delay_started: float | None = None
        for attempt in range(max_attempts):
            reservation_id = None
            request_started = False
            retry_event_index = None
            if self.experiment_budget is not None:
                input_bound = max(self.settings.experiment_input_token_floor,
                                  len(system.encode("utf-8")) + len(user.encode("utf-8")))
                if bounded_pilot:
                    input_bound += GEMINI_BOUNDED_INPUT_OVERHEAD
                # Both existing adapters reserve up to three times the logical output limit.
                try:
                    reservation_id = self.experiment_budget.reserve(self.model, stage, input_bound, max_tokens * 3)
                except BudgetExceededError:
                    if bounded_pilot and attempt > 0:
                        delay = max(0.0, time.time() -
                                    (retry_delay_started if retry_delay_started is not None else time.time()))
                        self.provider_retry_events.append({
                            "retry_number": attempt, "stage": stage,
                            "http_status": getattr(last_safe_error, "http_status", None),
                            "elapsed_delay_s": round(delay, 3),
                            "reservation_outcome": "budget_or_attempt_cap_blocked",
                        })
                        if last_safe_error is not None:
                            last_safe_error.provider_retry_events = list(self.provider_retry_events)
                            raise last_safe_error from None
                    raise
            try:
                t0 = time.perf_counter()
                if bounded_pilot and reservation_id is not None:
                    with self.experiment_budget.request_slot(reservation_id) as request_started_at:
                        if attempt > 0:
                            delay = max(0.0, request_started_at -
                                        (retry_delay_started if retry_delay_started is not None else request_started_at))
                            self.provider_retry_events.append({
                                "retry_number": attempt, "stage": stage, "http_status": None,
                                "trigger_http_status": getattr(last_safe_error, "http_status", None),
                                "elapsed_delay_s": round(delay, 3), "reservation_outcome": "reserved_and_started",
                            })
                            retry_event_index = len(self.provider_retry_events) - 1
                        request_started = True
                        self.provider_request_attempts += 1
                        resp = self._call(system, user, max_tokens, temperature)
                else:
                    request_started = True
                    self.provider_request_attempts += 1
                    resp = self._call(system, user, max_tokens, temperature)
            except Exception as exc:
                if request_started:
                    self.unknown_usage_calls += 1
                if reservation_id is not None:
                    self.experiment_budget.fail(reservation_id)
                last_exc = exc
                if bounded_pilot:
                    status_code = next((getattr(exc, attr, None) for attr in
                                        ("status_code", "http_status", "code")
                                        if isinstance(getattr(exc, attr, None), int)), None)
                    failure = f"HTTP {status_code}" if status_code is not None else type(exc).__name__
                    log(logger, "bounded_gemini_attempt_stopped", stage=stage, error=type(exc).__name__,
                        http_status=status_code)
                    safe_error = RuntimeError(f"bounded Gemini pilot stopped after {failure}")
                    if status_code is not None:
                        safe_error.http_status = status_code
                    safe_error.provider_request_failed = True
                    self.provider_retry_events.append({
                        "retry_number": attempt, "stage": stage, "http_status": status_code,
                        "elapsed_delay_s": 0.0, "reservation_outcome": "reserved_and_failed",
                    })
                    last_safe_error = safe_error
                    retryable_status = status_code in {503, 504}
                    if retryable_status and attempt < max_attempts - 1:
                        retry_delay_started = time.time()
                        # The application backoff is at least the ledger's 15-second pacing interval.
                        time.sleep(max(15.0, self.experiment_budget.min_request_interval_s))
                        continue
                    safe_error.provider_retry_events = list(self.provider_retry_events)
                    raise safe_error from None
                transient = is_transient(exc)
                log(logger, "llm_retry", stage=stage, attempt=attempt + 1, error=type(exc).__name__,
                    transient=transient)
                if not transient:  # bad key, unknown model, invalid request: retrying cannot help
                    # UPDATED: Use the human-readable explanation.
                    raise RuntimeError(f"LLM call failed (not retryable): {explain(exc)}") from exc
                if attempt < max_attempts - 1:
                    time.sleep(min(3 * 3**attempt, 45))  # 3s, 9s, 27s, 45s
            else:
                resp.latency_s = time.perf_counter() - t0
                resp.model = self.model
                if resp.input_tokens is None or resp.output_tokens is None:
                    resp.cost_usd = None
                    resp.paid_tier_equivalent_cost_usd = None
                    resp.billable_cost_usd = None
                else:
                    try:
                        resp.cost_usd = estimate_cost(self.model, resp.input_tokens, resp.output_tokens)
                    except ConfigError:
                        if self.name in PRICED_PROVIDERS:
                            raise
                        resp.cost_usd = 0.0  # test/custom adapters do not represent billable providers
                    resp.paid_tier_equivalent_cost_usd = resp.cost_usd
                    if self.settings.billing_mode in {"gemini_free", "gemini_bounded_free"}:
                        resp.cost_usd = 0.0
                        resp.billable_cost_usd = 0.0
                    elif self.name == "mock":
                        resp.billable_cost_usd = 0.0
                if reservation_id is not None:
                    self.experiment_budget.settle(reservation_id, resp.input_tokens, resp.output_tokens)
                if retry_event_index is not None:
                    self.provider_retry_events[retry_event_index]["reservation_outcome"] = (
                        "completed_usage_measured" if resp.input_tokens is not None and resp.output_tokens is not None
                        else "completed_usage_unknown"
                    )
                break
        else:
            raise RuntimeError(f"LLM call failed after {max_attempts} attempts: {last_exc}") from last_exc

        if self.use_cache:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps({**resp.__dict__, "cached": False}))
        self._record(stage, resp)
        return resp

    def _record(self, stage: str, r: LLMResponse) -> None:
        if r.input_tokens is None or r.output_tokens is None:
            self.unknown_usage_calls += 1
        self.usage.append(
            {
                "stage": stage,
                "model": r.model or self.model,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "cost_usd": r.cost_usd,
                "paid_tier_equivalent_cost_usd": (r.paid_tier_equivalent_cost_usd
                                                   if r.paid_tier_equivalent_cost_usd is not None else r.cost_usd),
                "billable_cost_usd": r.billable_cost_usd,
                "latency_s": r.latency_s,
                "cached": r.cached,
            }
        )
        log(logger, "llm_call", stage=stage, model=self.model, tokens_in=r.input_tokens,
            tokens_out=r.output_tokens, cost_usd=round(r.cost_usd, 6) if r.cost_usd is not None else None,
            paid_tier_equivalent_cost_usd=(round(self.usage[-1]["paid_tier_equivalent_cost_usd"], 6)
                                           if self.usage[-1]["paid_tier_equivalent_cost_usd"] is not None else None),
            billable_cost_usd=r.billable_cost_usd, cached=r.cached)

    def totals(self) -> dict:
        measured = [u for u in self.usage if u["input_tokens"] is not None and u["output_tokens"] is not None]
        unknown_calls = self.unknown_usage_calls
        complete = unknown_calls == 0
        status = ("not_requested" if self.provider_request_attempts == 0 and not self.usage else
                  "complete" if complete else "incomplete" if measured else "unknown")
        measured_input = sum(u["input_tokens"] for u in measured)
        measured_output = sum(u["output_tokens"] for u in measured)

        def measured_sum(key: str) -> float | None:
            values = [u[key] for u in measured if u.get(key) is not None]
            return round(sum(values), 8) if len(values) == len(measured) else None

        return {
            "calls": len(self.usage),
            "provider_request_attempts": self.provider_request_attempts,
            "unknown_usage_calls": unknown_calls,
            "usage_status": status,
            "usage_complete": complete,
            "input_tokens": (sum(u["input_tokens"] for u in self.usage) if complete else None),
            "output_tokens": (sum(u["output_tokens"] for u in self.usage) if complete else None),
            "measured_input_tokens": measured_input,
            "measured_output_tokens": measured_output,
            "cost_usd": measured_sum("cost_usd") if complete else None,
            "measured_cost_usd": measured_sum("cost_usd"),
            "paid_tier_equivalent_cost_usd": measured_sum("paid_tier_equivalent_cost_usd") if complete else None,
            "measured_paid_tier_equivalent_cost_usd": measured_sum("paid_tier_equivalent_cost_usd"),
            "billable_cost_usd": (measured_sum("billable_cost_usd") if complete else None),
            "billable_cost_status": ("unknown_usage" if not complete else
                                     "not_requested" if status == "not_requested" else
                                     "free_tier_rate" if self.settings.billing_mode in
                                     {"gemini_free", "gemini_bounded_free"} else
                                     "mock_zero_rate" if self.name == "mock" else
                                     "not_provider_confirmed"),
            "cost_estimate_status": ("unknown" if not complete else
                                     "not_requested" if status == "not_requested" else
                                     "estimated_from_measured_usage"),
            "estimated_cost_usd": measured_sum("cost_usd") if complete else None,
            "confirmed_billable_cost_usd": None,
            "provider_invoice_cost_usd": None,
            "latency_s": round(sum(u["latency_s"] for u in self.usage), 3),
            "provider_retry_events": list(self.provider_retry_events),
        }


class AnthropicLLM(BaseLLM):
    name = "anthropic"

    def _call(self, system, user, max_tokens, temperature):
        import anthropic  # lazy import; key read from ANTHROPIC_API_KEY

        client = anthropic.Anthropic(timeout=TIMEOUT_S)
        msg = client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            temperature=temperature,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        return LLMResponse(text, msg.usage.input_tokens, msg.usage.output_tokens)


class OpenAILLM(BaseLLM):
    name = "openai"

    @property
    def _reasoning(self) -> bool:
        return self.model.startswith(("gpt-5", "o1", "o3", "o4"))

    def _call(self, system, user, max_tokens, temperature):
        from openai import OpenAI  # lazy import; key read from OPENAI_API_KEY

        kwargs: dict = {}
        if self._reasoning:
            # Reasoning models reject custom temperature, and their hidden reasoning tokens count against
            # the completion budget, so give them headroom and keep the effort low (analysis, not proofs).
            kwargs["reasoning_effort"] = "low"
            kwargs["max_completion_tokens"] = max_tokens * 3
        else:
            kwargs["temperature"] = temperature
            kwargs["max_completion_tokens"] = max_tokens
        out = OpenAI(timeout=TIMEOUT_S, max_retries=0).chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            **kwargs,
        )
        text = out.choices[0].message.content or ""
        if not text:
            raise RuntimeError(f"empty completion (finish_reason={out.choices[0].finish_reason})")
        return LLMResponse(text, out.usage.prompt_tokens, out.usage.completion_tokens)


class GeminiLLM(BaseLLM):
    name = "gemini"

    def _call(self, system, user, max_tokens, temperature):
        from google import genai  # lazy import; key read from GEMINI_API_KEY or GOOGLE_API_KEY
        from google.genai import types

        retry_options = types.HttpRetryOptions(attempts=1)
        client_options = {"http_options": types.HttpOptions(timeout=TIMEOUT_S * 1000,
                                                              retry_options=retry_options)}
        if self.settings.billing_mode == "gemini_bounded_free":
            keys = [os.environ.get(name) for name in KEY_ENV["gemini"] if os.environ.get(name)]
            if not keys or len(set(keys)) != 1:
                raise ConfigError("bounded Gemini mode requires one unambiguous active Developer API key")
            client_options.update(api_key=keys[0], vertexai=False)
        client = genai.Client(**client_options)
        generation_config = {
            "system_instruction": system,
            "max_output_tokens": max_tokens * 3,  # thinking tokens count against this budget
            "response_mime_type": "application/json",
            "automatic_continuation": False,
        }
        if self.model != "gemini-3.6-flash":
            generation_config["temperature"] = temperature
        resp = client.models.generate_content(
            model=self.model,
            contents=user,
            config=types.GenerateContentConfig(**generation_config),
        )
        text = resp.text or ""
        if not text:
            raise RuntimeError("empty Gemini response (blocked or out of output budget)")
        um = resp.usage_metadata
        tokens_out = (getattr(um, "candidates_token_count", 0) or 0) + (getattr(um, "thoughts_token_count", 0) or 0)
        return LLMResponse(text, getattr(um, "prompt_token_count", 0) or 0, tokens_out)


def gemini_free_tier_connectivity_probe(
    *, confirm_project_free_tier: bool, confirm_key_association: bool,
    confirm_model_free_tier: bool = False, model: str = "gemini-3.8-flash",
) -> dict:
    """Make one tiny, no-retry Gemini request after explicit operator Free Tier confirmation."""
    if model not in GEMINI_FREE_TIER_PROBE_MODELS:
        raise ConfigError(f"model '{model}' is not an explicitly allowed Free Tier probe model")
    if not (confirm_project_free_tier and confirm_key_association):
        raise ConfigError(
            "confirm the non-billing Free Tier project and that the active API key belongs to that project"
        )
    if model == "gemini-3.6-flash" and not confirm_model_free_tier:
        raise ConfigError("confirm Gemini 3.6 Flash is listed as Free Tier for this project")
    _require_key("gemini")
    keys = [os.environ[name] for name in KEY_ENV["gemini"] if os.environ.get(name)]
    if len(set(keys)) > 1:
        raise ConfigError("multiple different Gemini API keys are configured; refusing ambiguous project selection")

    request_started = None
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(
            api_key=keys[0],
            vertexai=False,
            http_options=types.HttpOptions(
                timeout=GEMINI_PROBE_TIMEOUT_S * 1000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        request_started = time.perf_counter()
        # Keep a small but usable output budget and reduce reasoning overhead.
        # The SDK otherwise follows continuation tokens automatically.
        generation_config = {
            "max_output_tokens": 128,
            "automatic_continuation": False,
            "thinking_config": types.ThinkingConfig(
                thinking_level="minimal" if model == "gemini-3.6-flash" else "low"
            ),
        }
        if model == "gemini-3.8-flash":
            generation_config["temperature"] = 0.0
        response = client.models.generate_content(
            model=model,
            contents="Reply with the single word READY.",
            config=types.GenerateContentConfig(**generation_config),
        )
        latency = time.perf_counter() - request_started
        usage = getattr(response, "usage_metadata", None)
        input_tokens = getattr(usage, "prompt_token_count", None) if usage else None
        candidate_tokens = getattr(usage, "candidates_token_count", None) if usage else None
        thoughts_tokens = getattr(usage, "thoughts_token_count", None) if usage else None
        output_tokens = (candidate_tokens or 0) + (thoughts_tokens or 0) if (
            candidate_tokens is not None or thoughts_tokens is not None
        ) else None
        returned_model = (getattr(response, "model_version", None) or
                          getattr(response, "model", None))
        candidates = getattr(response, "candidates", None) or []
        candidate_count = len(candidates)

        def enum_label(value):
            if value is None:
                return None
            label = getattr(value, "name", None) or (value if isinstance(value, str) else None)
            if not isinstance(label, str):
                return "OTHER"
            label = label.rsplit(".", 1)[-1].upper()
            return label if label.replace("_", "").isalnum() else "OTHER"

        finish_reason = enum_label(getattr(candidates[0], "finish_reason", None)) if candidates else None
        prompt_feedback = getattr(response, "prompt_feedback", None)
        prompt_block_reason = enum_label(getattr(prompt_feedback, "block_reason", None)) if prompt_feedback else None
        response_text = getattr(response, "text", None)
        diagnostics = {
            "candidate_count": candidate_count,
            "finish_reason": finish_reason,
            "prompt_block_reason": prompt_block_reason,
            "thoughts_tokens": thoughts_tokens,
            "max_output_tokens": generation_config["max_output_tokens"],
            "thinking_level": "minimal" if model == "gemini-3.6-flash" else "low",
        }
        if not response_text:
            if prompt_block_reason:
                failure_kind = "prompt_blocked"
            elif candidate_count == 0:
                failure_kind = "empty_candidates"
            elif finish_reason == "MAX_TOKENS":
                failure_kind = "max_tokens"
            elif finish_reason in {"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT"}:
                failure_kind = "safety_blocked"
            else:
                failure_kind = "empty_response"
            return {"status": "failed", "failure_kind": failure_kind, "requested_model": model,
                    "returned_model": returned_model, "input_tokens": input_tokens,
                    "output_tokens": output_tokens, "latency_seconds": round(latency, 3),
                    "http_status": None, **diagnostics}
        return {"status": "success", "failure_kind": None, "requested_model": model,
                "returned_model": returned_model, "input_tokens": input_tokens,
                "output_tokens": output_tokens, "latency_seconds": round(latency, 3),
                "http_status": None, **diagnostics}
    except Exception as exc:
        message = str(exc).lower()
        status_code = next((getattr(exc, attr, None) for attr in ("status_code", "http_status", "code")
                            if isinstance(getattr(exc, attr, None), int)), None)
        if status_code is None:
            response = getattr(exc, "response", None)
            response_status = getattr(response, "status_code", None)
            if isinstance(response_status, int):
                status_code = response_status
        error_name = type(exc).__name__.lower()
        if status_code in (408, 504) or isinstance(exc, TimeoutError) or "timeout" in error_name:
            failure_kind = "request_timeout"
        elif (isinstance(exc, ConnectionError) or
              any(word in error_name for word in ("connecterror", "connectionerror", "networkerror"))):
            failure_kind = "network_failure"
        elif status_code == 400:
            failure_kind = "invalid_request"
        elif status_code in (401, 403):
            failure_kind = "authentication_or_permission"
        elif status_code == 404:
            failure_kind = "model_not_found"
        elif status_code == 429 or any(word in message for word in
                                       ("resource_exhausted", "quota exceeded", "quota_exceeded")):
            failure_kind = "quota_or_rate_limit"
        elif status_code in (500, 503):
            failure_kind = "provider_unavailable"
        elif isinstance(exc, ImportError):
            failure_kind = "sdk_unavailable"
        else:
            failure_kind = "unexpected_error"
        latency = time.perf_counter() - request_started if request_started is not None else None
        return {"status": "failed", "failure_kind": failure_kind, "requested_model": model,
                "returned_model": None,
                "input_tokens": None, "output_tokens": None,
                "latency_seconds": round(latency, 3) if latency is not None else None,
                "http_status": status_code, "candidate_count": None,
                "finish_reason": None, "prompt_block_reason": None,
                "thoughts_tokens": None, "max_output_tokens": 128,
                "thinking_level": "minimal" if model == "gemini-3.6-flash" else "low"}


def _require_key(provider: str) -> None:
    names = KEY_ENV[provider]
    if not any(os.environ.get(n) for n in names):
        raise ConfigError(
            f"No API key for provider '{provider}'. Set {' or '.join(names)} in your environment or in a .env file "
            "(see .env.example). Use --provider mock to run offline.")


def make_llm(settings: Settings, use_cache: bool | None = None) -> BaseLLM:
    provider = settings.provider.split(":")[0]
    model = settings.resolved_model
    if provider in ("mock", "mock-noisy"):
        from .mock_llm import MockLLM

        return MockLLM(model, settings, use_cache=False, noise=0.6 if provider == "mock-noisy" else 0.0)
    classes = {"anthropic": AnthropicLLM, "openai": OpenAILLM, "gemini": GeminiLLM}
    if provider not in classes:
        raise ConfigError(f"Unknown provider '{settings.provider}'. Choose mock, mock-noisy, anthropic, openai or gemini.")
    _require_key(provider)
    return classes[provider](model, settings, use_cache)


# -- JSON helpers ---------------------------------------------------------------------------
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def extract_json(text: str) -> dict:
    """Pull the first JSON object out of a reply, tolerating markdown fences and chatter."""
    cleaned = _FENCE.sub("", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found")
    try:
        obj = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise ValueError("top-level JSON must be an object")
    return obj


def complete_json(llm: BaseLLM, system: str, user: str, *, stage: str, validate=None, retries: int = 1,
                  max_tokens: int = 4000) -> dict:
    if llm.settings.billing_mode == "gemini_bounded_free":
        retries = 0
    prompt, last = user, None
    for _ in range(retries + 1):
        resp = llm.complete(system, prompt, stage=stage, max_tokens=max_tokens)
        try:
            obj = extract_json(resp.text)
            if validate:
                validate(obj)
            return obj
        except ValueError as exc:
            last = exc
            prompt = f"{user}\n\nYour previous reply was rejected: {exc}. Reply with ONLY valid JSON in the required schema."
    raise LLMFormatError(f"stage '{stage}': {last}")
