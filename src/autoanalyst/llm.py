
"""Provider-agnostic LLM layer: retries with backoff, disk cache, cost/latency tracking,
and strict JSON extraction. Real providers are imported lazily so they stay optional."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass

from .config import Settings
from .logging_utils import get_logger, log

logger = get_logger()

# USD per 1M tokens (input, output). Approximate and user-editable: verify against provider pricing.
PRICES: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (3.0, 15.0),
    "claude-opus-5-5": (15.0, 75.0),
    "claude-haiku-4-5-20251001": (1.0, 5.0),
    "gpt-5-mini": (0.25, 2.0),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.5, 10.0),
    "gemini-3.8-flash": (0.75, 3.75),  # intro pricing through 2026-12-31 per third-party summaries
    "gemini-3.6-flash": (0.75, 3.75),
    "gemini-3.5-flash": (1.50, 9.0),
}
FREE_MODELS = {"mock-analyst-1", "mock-noisy-1"}
PRICED_PROVIDERS = {"anthropic", "openai", "gemini"}
KEY_ENV = {"anthropic": ("ANTHROPIC_API_KEY",), "openai": ("OPENAI_API_KEY",),
           "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY")}
TIMEOUT_S = 120


class ConfigError(Exception):
    """Missing API key, unknown provider, or similar setup problem (not the caller's data)."""


class BudgetExceededError(RuntimeError):
    """The per-run LLM spending cap was reached."""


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


def estimate_cost(model: str, tokens_in: int, tokens_out: int) -> float:
    if model in FREE_MODELS:
        return 0.0
    try:
        pin, pout = PRICES[model]
    except KeyError as exc:
        raise ConfigError(f"No cost estimate configured for model '{model}'") from exc
    return (tokens_in * pin + tokens_out * pout) / 1_000_000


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
    if (
        "perday" in message
        or "per_day" in message
        or (delay is not None and delay > LONG_WAIT_S)
    ):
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
            resp = LLMResponse(**{**data, "cached": True, "cost_usd": 0.0, "latency_s": 0.0})
            self._record(stage, resp)
            return resp

        spent = sum(u["cost_usd"] for u in self.usage)
        if spent >= self.settings.max_cost_usd:
            raise BudgetExceededError(
                f"LLM spend ${spent:.4f} reached the per-run cap ${self.settings.max_cost_usd:.2f} (AA_MAX_COST_USD)")
        last_exc: Exception | None = None
        max_attempts = 5
        for attempt in range(max_attempts):
            try:
                t0 = time.perf_counter()
                resp = self._call(system, user, max_tokens, temperature)
                resp.latency_s = time.perf_counter() - t0
                resp.model = self.model
                try:
                    resp.cost_usd = estimate_cost(self.model, resp.input_tokens, resp.output_tokens)
                except ConfigError:
                    if self.name in PRICED_PROVIDERS:
                        raise
                    resp.cost_usd = 0.0  # test/custom adapters do not represent billable providers
                break
            except Exception as exc:
                last_exc = exc
                transient = is_transient(exc)
                log(logger, "llm_retry", stage=stage, attempt=attempt + 1, error=type(exc).__name__,
                    transient=transient)
                if not transient:  # bad key, unknown model, invalid request: retrying cannot help
                    # UPDATED: Use the human-readable explanation.
                    raise RuntimeError(f"LLM call failed (not retryable): {explain(exc)}") from exc
                if attempt < max_attempts - 1:
                    time.sleep(min(3 * 3**attempt, 45))  # 3s, 9s, 27s, 45s
        else:
            raise RuntimeError(f"LLM call failed after {max_attempts} attempts: {last_exc}") from last_exc

        if self.use_cache:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps({**resp.__dict__, "cached": False}))
        self._record(stage, resp)
        return resp

    def _record(self, stage: str, r: LLMResponse) -> None:
        self.usage.append(
            {
                "stage": stage,
                "model": r.model or self.model,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "cost_usd": r.cost_usd,
                "latency_s": r.latency_s,
                "cached": r.cached,
            }
        )
        log(logger, "llm_call", stage=stage, model=self.model, tokens_in=r.input_tokens,
            tokens_out=r.output_tokens, cost_usd=round(r.cost_usd, 6), cached=r.cached)

    def totals(self) -> dict:
        return {
            "calls": len(self.usage),
            "input_tokens": sum(u["input_tokens"] for u in self.usage),
            "output_tokens": sum(u["output_tokens"] for u in self.usage),
            "cost_usd": round(sum(u["cost_usd"] for u in self.usage), 6),
            "latency_s": round(sum(u["latency_s"] for u in self.usage), 3),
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
        out = OpenAI(timeout=TIMEOUT_S).chat.completions.create(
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

        client = genai.Client(http_options=types.HttpOptions(timeout=TIMEOUT_S * 1000))
        resp = client.models.generate_content(
            model=self.model,
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=temperature,
                max_output_tokens=max_tokens * 3,  # thinking tokens count against this budget
                response_mime_type="application/json",
            ),
        )
        text = resp.text or ""
        if not text:
            raise RuntimeError("empty Gemini response (blocked or out of output budget)")
        um = resp.usage_metadata
        tokens_out = (getattr(um, "candidates_token_count", 0) or 0) + (getattr(um, "thoughts_token_count", 0) or 0)
        return LLMResponse(text, getattr(um, "prompt_token_count", 0) or 0, tokens_out)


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
