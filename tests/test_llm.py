import sys
import types

import pytest

from autoanalyst.config import Settings
from autoanalyst.llm import (
    AnthropicLLM,
    BaseLLM,
    ConfigError,
    LLMFormatError,
    LLMResponse,
    complete_json,
    estimate_cost,
    extract_json,
)


class Flaky(BaseLLM):
    name = "flaky"

    def __init__(self, settings, fail_times=0, text='{"ok": 1}'):
        super().__init__("claude-sonnet-5-5", settings)
        self.fail_times, self.calls, self.text = fail_times, 0, text

    def _call(self, system, user, max_tokens, temperature):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise ConnectionError("boom")
        return LLMResponse(self.text, 1000, 500)


def test_extract_json_tolerates_fences_and_chatter():
    assert extract_json('Sure!\n```json\n{"a": 1}\n```\nHope that helps') == {"a": 1}
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_retry_then_success_and_cost_tracking(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    llm = Flaky(Settings(cache_dir=tmp_path, use_cache=False), fail_times=2)
    r = llm.complete("s", "u", stage="t")
    assert llm.calls == 3 and r.cost_usd > 0
    assert r.cost_usd == pytest.approx(estimate_cost("claude-sonnet-5-5", 1000, 500))
    totals = llm.totals()
    assert totals["calls"] == 1 and totals["input_tokens"] is None
    assert totals["measured_input_tokens"] == 1000
    assert totals["provider_request_attempts"] == 3 and totals["unknown_usage_calls"] == 2
    assert totals["usage_status"] == "incomplete"


def test_successful_measured_usage_totals_are_complete(tmp_path):
    llm = Flaky(Settings(cache_dir=tmp_path, use_cache=False))
    llm.complete("s", "u", stage="t")
    totals = llm.totals()
    assert totals["usage_status"] == "complete" and totals["usage_complete"] is True
    assert totals["provider_request_attempts"] == 1 and totals["unknown_usage_calls"] == 0
    assert (totals["input_tokens"], totals["output_tokens"]) == (1000, 500)
    assert totals["measured_input_tokens"] == 1000
    assert totals["paid_tier_equivalent_cost_usd"] == pytest.approx(estimate_cost(llm.model, 1000, 500))


def test_mixed_measured_and_failed_attempt_usage_totals_are_incomplete(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    llm = Flaky(Settings(cache_dir=tmp_path, use_cache=False), fail_times=1)
    llm.complete("s", "u", stage="t")
    totals = llm.totals()
    assert totals["usage_status"] == "incomplete" and totals["usage_complete"] is False
    assert totals["provider_request_attempts"] == 2 and totals["unknown_usage_calls"] == 1
    assert (totals["input_tokens"], totals["output_tokens"]) == (None, None)
    assert (totals["measured_input_tokens"], totals["measured_output_tokens"]) == (1000, 500)
    assert totals["cost_usd"] is None and totals["paid_tier_equivalent_cost_usd"] is None


def test_unknown_model_pricing_is_rejected_before_provider_call(tmp_path):
    class Unpriced(BaseLLM):
        name = "openai"

        def __init__(self):
            super().__init__("unlisted-model", Settings(cache_dir=tmp_path, use_cache=False))
            self.calls = 0

        def _call(self, system, user, max_tokens, temperature):
            self.calls += 1
            return LLMResponse("{}", 1, 1)

    llm = Unpriced()
    with pytest.raises(ConfigError, match="cost estimate"):
        llm.complete("system", "user")
    assert llm.calls == 0
    totals = llm.totals()
    assert totals["usage_status"] == "not_requested"
    assert totals["provider_request_attempts"] == 0 and totals["usage_complete"] is True
    assert totals["input_tokens"] == totals["output_tokens"] == 0


def test_gives_up_after_three_failures(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    with pytest.raises(RuntimeError):
        Flaky(Settings(cache_dir=tmp_path, use_cache=False), fail_times=9).complete("s", "u")


def test_cache_hit_costs_nothing(tmp_path):
    llm = Flaky(Settings(cache_dir=tmp_path, use_cache=True))
    llm.complete("s", "u")
    again = llm.complete("s", "u")
    assert llm.calls == 1 and again.cached and again.cost_usd == 0


def test_complete_json_retries_with_feedback(tmp_path):
    llm = Flaky(Settings(cache_dir=tmp_path, use_cache=False), text="not json")
    with pytest.raises(LLMFormatError):
        complete_json(llm, "s", "u", stage="t")
    assert llm.calls == 2


def test_anthropic_adapter_request_and_usage_parsing(tmp_path, monkeypatch):
    seen = {}

    class FakeMessages:
        def create(self, **kw):
            seen.update(kw)
            block = types.SimpleNamespace(type="text", text='{"hello": "world"}')
            return types.SimpleNamespace(content=[block], usage=types.SimpleNamespace(input_tokens=12, output_tokens=7))

    fake = types.ModuleType("anthropic")
    fake.Anthropic = lambda **kw: types.SimpleNamespace(messages=FakeMessages())
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    llm = AnthropicLLM("claude-sonnet-5-5", Settings(cache_dir=tmp_path, use_cache=False))
    r = llm.complete("SYS", "USER", stage="t", max_tokens=123)
    assert r.text == '{"hello": "world"}' and (r.input_tokens, r.output_tokens) == (12, 7)
    assert seen["system"] == "SYS" and seen["messages"][0]["content"] == "USER" and seen["max_tokens"] == 123


def test_transient_errors_are_retried_but_permanent_ones_fail_fast(tmp_path, monkeypatch):
    from autoanalyst.llm import is_transient

    class Err(Exception):
        def __init__(self, msg, code=None):
            super().__init__(msg)
            self.code = code

    assert is_transient(Err("503 UNAVAILABLE high demand", 503)) and is_transient(Err("x", 429))
    assert not is_transient(Err("model not found", 404)) and not is_transient(Err("bad key", 401))

    monkeypatch.setattr("time.sleep", lambda s: None)

    class Always(BaseLLM):
        name = "always"

        def __init__(self, settings, exc):
            super().__init__("claude-sonnet-5-5", settings)
            self.exc, self.calls = exc, 0

        def _call(self, system, user, max_tokens, temperature):
            self.calls += 1
            raise self.exc

    cfg = Settings(cache_dir=tmp_path, use_cache=False)
    busy = Always(cfg, Err("503 UNAVAILABLE", 503))
    with pytest.raises(RuntimeError, match="5 attempts"):
        busy.complete("s", "u")
    assert busy.calls == 5
    wrong = Always(cfg, Err("404 model not found", 404))
    with pytest.raises(RuntimeError, match="not retryable"):
        wrong.complete("s", "u")
    assert wrong.calls == 1

def test_daily_quota_exhaustion_fails_immediately(tmp_path, monkeypatch):
    from autoanalyst.llm import is_transient, retry_after_seconds

    class QuotaError(Exception):
        code = 429

    exc = QuotaError(
        "429 RESOURCE_EXHAUSTED "
        "'GenerateRequestsPerDayPerProjectPerModel-FreeTier' "
        "Please retry in 10h27m54.79s. "
        "{'retryDelay': '37674s'}"
    )

    assert retry_after_seconds(exc) == 37674.0
    assert not is_transient(exc)

    # Short limits remain retryable
    assert is_transient(QuotaError("429 rate limit. Please retry in 12s"))
    assert is_transient(QuotaError("429 rate limit. Please retry in 2m"))

    # Long waits fail immediately
    assert not is_transient(QuotaError("429 rate limit. Please retry in 3m"))

    class AlwaysQuota(BaseLLM):
        name = "testquota"

        def __init__(self, settings):
            super().__init__("gemini-3.6-flash", settings)
            self.calls = 0

        def _call(self, *args, **kwargs):
            self.calls += 1
            raise exc

    monkeypatch.setattr("time.sleep", lambda s: None)

    llm = AlwaysQuota(
        Settings(cache_dir=tmp_path, use_cache=False)
    )

    with pytest.raises(RuntimeError, match="quota exhausted.*10.5 hours"):
        llm.complete("s", "u")

    assert llm.calls == 1

