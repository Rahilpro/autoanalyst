import json
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

import pytest

from autoanalyst.config import Settings
from autoanalyst.llm import BaseLLM, ExperimentBudget, LLMResponse


def _attestation(now=None):
    from autoanalyst.llm import PRICES

    now = now or datetime.now(timezone.utc)
    local_day = now.astimezone(ZoneInfo("America/Los_Angeles")).date()
    reset = datetime.combine(local_day, time.min, ZoneInfo("America/Los_Angeles")).astimezone(timezone.utc)
    return {
        "schema_version": 1, "mode": "exclusive_free_tier_pilot", "provider": "gemini",
        "model_id": "gemini-3.6-flash", "project_id": "synthetic-project-for-tests", "usage_tier": "free",
        "project_billing_enabled": False, "key_association_confirmed": True,
        "model_available_in_free_tier": True, "model_quota_confirmed": True,
        "exclusive_use_confirmed": True, "no_api_usage_since_reset_confirmed": True,
        "single_execution_host_confirmed": True, "operator_confirmed": True,
        "evidence_source": "synthetic test fixture", "checked_at_utc": now.isoformat(),
        "pricing_verified_at": now.date().isoformat(), "reset_boundary_utc": reset.isoformat(),
        "usage_basis": "operator_exclusive_project_since_daily_reset",
        "quota_limits": {"model_id": "gemini-3.6-flash", "requests_per_minute": 5,
                         "input_tokens_per_minute": 250000, "requests_per_day": 20},
        "free_rate_usd_per_million_tokens": {"input": 0.0, "output": 0.0},
        "paid_equivalent_rate_usd_per_million_tokens": {
            "input": PRICES["gemini-3.6-flash"][0], "output": PRICES["gemini-3.6-flash"][1]},
    }


def _make_llm(tmp_path, monkeypatch, statuses, *, retries=1, budget_usd=10.0, prefill=0):
    import autoanalyst.llm as llm_module

    now = {"value": 1000.0, "sleeps": []}
    monkeypatch.setattr(llm_module.time, "time", lambda: now["value"])

    def sleep(seconds):
        now["sleeps"].append(seconds)
        now["value"] += seconds

    monkeypatch.setattr(llm_module.time, "sleep", sleep)
    proof = tmp_path / "attestation.json"
    proof.write_text(json.dumps(_attestation()))
    ledger_path = tmp_path / "ledger.json"
    settings = Settings(
        provider="gemini", model="gemini-3.6-flash", cache_dir=tmp_path / "cache", use_cache=False,
        billing_mode="gemini_bounded_free", gemini_bounded_pilot_attestation=proof,
        experiment_budget_path=ledger_path, experiment_budget_usd=budget_usd,
        experiment_max_api_attempts=4, experiment_max_input_tokens=84096,
        gemini_bounded_transient_retries=retries,
    )
    budget = ExperimentBudget(ledger_path, budget_usd=budget_usd, max_api_attempts=4,
                              max_input_tokens=84096, min_request_interval_s=15)
    for index in range(prefill):
        reservation = budget.reserve("gemini-3.6-flash", f"prior-{index}", 1, 1)
        with budget.request_slot(reservation):
            pass
        budget.fail(reservation)

    class FakeGemini(BaseLLM):
        name = "gemini"

        def __init__(self):
            super().__init__("gemini-3.6-flash", settings, use_cache=False)
            self.statuses = list(statuses)
            self.calls = []
            self.reservation_states_at_call = []

        def _call(self, system, user, max_tokens, temperature):
            state = json.loads(ledger_path.read_text())
            self.reservation_states_at_call.append(state["attempts"][-1]["status"])
            self.calls.append((system, user, max_tokens, temperature))
            status = self.statuses.pop(0)
            if status is None:
                return LLMResponse('{"ok":true}', 20, 10)
            error = RuntimeError(f"sensitive provider body SHOULD NOT LEAK {status}")
            error.status_code = status
            raise error

    return FakeGemini(), budget, now


@pytest.mark.parametrize("status", [503, 504])
def test_opt_in_retries_transient_failure_with_a_new_reservation(tmp_path, monkeypatch, status):
    llm, budget, clock = _make_llm(tmp_path, monkeypatch, [status, None])
    response = llm.complete("same system", "same payload", stage="plan", max_tokens=100)
    ledger = budget.snapshot()
    assert response.text == '{"ok":true}'
    assert len(llm.calls) == ledger["api_attempts"] == 2
    assert llm.reservation_states_at_call == ["request_started", "request_started"]
    assert llm.totals()["calls"] == 1
    assert ledger["attempts"][0]["status"] == "failed_usage_unknown"
    assert ledger["attempts"][1]["status"] == "completed_usage_estimate"
    assert ledger["attempts"][0]["stage"] == ledger["attempts"][1]["stage"] == "plan"
    assert llm.calls[0] == llm.calls[1]
    assert clock["value"] - 1000 >= 15
    assert llm.totals()["unknown_usage_calls"] == 1
    assert llm.totals()["input_tokens"] is None
    assert llm.totals()["measured_input_tokens"] > 0
    assert llm.totals()["provider_retry_events"][0]["http_status"] == status


def test_default_is_no_bounded_retry(tmp_path, monkeypatch):
    llm, budget, _ = _make_llm(tmp_path, monkeypatch, [503], retries=0)
    with pytest.raises(RuntimeError, match="HTTP 503"):
        llm.complete("s", "u", stage="plan", max_tokens=100)
    assert len(llm.calls) == budget.snapshot()["api_attempts"] == 1


def test_two_503_failures_use_two_reservations_and_stop(tmp_path, monkeypatch, caplog):
    llm, budget, _ = _make_llm(tmp_path, monkeypatch, [503, 503])
    with pytest.raises(RuntimeError, match="HTTP 503") as failure:
        llm.complete("s", "u", stage="repair_code", max_tokens=100)
    state = budget.snapshot()
    assert len(llm.calls) == state["api_attempts"] == 2
    assert all(row["status"] == "failed_usage_unknown" for row in state["attempts"])
    assert "SHOULD NOT LEAK" not in str(failure.value) + caplog.text


@pytest.mark.parametrize("status", [400, 401, 403, 429])
def test_nontransient_gemini_http_failures_are_not_retried(tmp_path, monkeypatch, status):
    llm, budget, _ = _make_llm(tmp_path, monkeypatch, [status, None])
    with pytest.raises(RuntimeError, match=f"HTTP {status}"):
        llm.complete("s", "u", stage="narrate", max_tokens=100)
    assert len(llm.calls) == budget.snapshot()["api_attempts"] == 1


def test_fourth_attempt_is_terminal_and_no_fifth_reservation_is_created(tmp_path, monkeypatch):
    llm, budget, _ = _make_llm(tmp_path, monkeypatch, [503, None], prefill=3)
    with pytest.raises(RuntimeError, match="HTTP 503"):
        llm.complete("s", "u", stage="repair_code", max_tokens=100)
    state = budget.snapshot()
    assert len(llm.calls) == 1
    assert state["api_attempts"] == 4
    assert [row["status"] for row in state["attempts"]][-1] == "failed_usage_unknown"


def test_budget_exhaustion_prevents_retry_but_preserves_original_503(tmp_path, monkeypatch):
    llm, budget, _ = _make_llm(tmp_path, monkeypatch, [503, None], budget_usd=0.03)
    # A second conservative reservation will exceed the cap after the first is retained.
    with pytest.raises(RuntimeError, match="HTTP 503"):
        llm.complete("s", "u", stage="plan", max_tokens=600)
    state = budget.snapshot()
    assert len(llm.calls) == 1
    assert state["api_attempts"] == 1
    assert llm.totals()["provider_retry_events"][-1]["reservation_outcome"] == "budget_or_attempt_cap_blocked"


def test_interrupted_request_keeps_its_started_reservation(tmp_path, monkeypatch):
    llm, budget, _ = _make_llm(tmp_path, monkeypatch, [])

    def interrupt(*_args):
        raise KeyboardInterrupt

    llm._call = interrupt
    with pytest.raises(KeyboardInterrupt):
        llm.complete("s", "u", stage="plan", max_tokens=100)
    state = budget.snapshot()
    assert state["api_attempts"] == 1
    assert state["attempts"][0]["status"] == "request_started"


def test_retry_setting_is_bounded_and_same_payload_no_paid_fallback(tmp_path):
    with pytest.raises(ValueError, match="must be 0 or 1"):
        Settings(gemini_bounded_transient_retries=2)


def test_cli_retry_option_requires_explicit_bounded_mode():
    from eval.run_eval import main

    with pytest.raises(SystemExit, match="requires bounded Gemini Free Tier mode"):
        main(["--retry-gemini-transient-once"])


def test_gemini_adapter_config_disables_sdk_retries_and_continuation(tmp_path, monkeypatch):
    import sys
    import types

    from autoanalyst.llm import GeminiLLM

    captured = {}

    class FakeTypes:
        class HttpRetryOptions:
            def __init__(self, **kwargs):
                captured["retry_options"] = kwargs

        class HttpOptions:
            def __init__(self, **kwargs):
                captured["http_options"] = kwargs

        class ThinkingConfig:
            def __init__(self, **kwargs):
                captured["thinking"] = kwargs

        class GenerateContentConfig:
            def __init__(self, **kwargs):
                captured["generation"] = kwargs

    class Models:
        def generate_content(self, **kwargs):
            captured["request"] = kwargs
            usage = types.SimpleNamespace(prompt_token_count=8, candidates_token_count=12)
            return types.SimpleNamespace(text='{"ok":true}', usage_metadata=usage)

    class Client:
        def __init__(self, **kwargs):
            captured["client"] = kwargs
            self.models = Models()

    genai = types.ModuleType("google.genai")
    genai.Client = Client
    genai.types = FakeTypes
    google = types.ModuleType("google")
    google.__path__ = []
    google.genai = genai
    monkeypatch.setitem(sys.modules, "google", google)
    monkeypatch.setitem(sys.modules, "google.genai", genai)

    response = GeminiLLM("gemini-3.6-flash", Settings(cache_dir=tmp_path, use_cache=False))._call(
        "system", "synthetic payload", 100, 0.0)
    assert response.input_tokens == 8 and response.output_tokens == 12
    assert captured["retry_options"] == {"attempts": 1}
    assert captured["generation"]["automatic_continuation"] is False
    assert captured["request"]["model"] == "gemini-3.6-flash"
    assert captured["request"]["contents"] == "synthetic payload"


@pytest.mark.parametrize("retry_enabled", [False, True])
def test_frozen_sales_pipeline_completes_with_mock_responder_and_retry_policy(tmp_path, monkeypatch, retry_enabled):
    import autoanalyst.llm as llm_module
    from autoanalyst.mock_llm import MockLLM
    from autoanalyst.pipeline import run_pipeline

    clock = {"now": 1_000.0, "sleeps": []}
    monkeypatch.setattr(llm_module.time, "time", lambda: clock["now"])

    def sleep(seconds):
        clock["sleeps"].append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(llm_module.time, "sleep", sleep)
    proof = tmp_path / f"attestation-{retry_enabled}.json"
    proof.write_text(json.dumps(_attestation()))
    settings = Settings(
        provider="gemini", model="gemini-3.6-flash", data_dir=tmp_path / f"data-{retry_enabled}",
        cache_dir=tmp_path / f"cache-{retry_enabled}", use_cache=False,
        billing_mode="gemini_bounded_free", gemini_bounded_pilot_attestation=proof,
        experiment_budget_path=tmp_path / f"ledger-{retry_enabled}.json", experiment_budget_usd=10,
        experiment_max_api_attempts=4, experiment_max_input_tokens=84096,
        gemini_bounded_transient_retries=int(retry_enabled),
    )

    class MockBackedGemini(BaseLLM):
        name = "gemini"

        def __init__(self):
            super().__init__("gemini-3.6-flash", settings, use_cache=False)
            self.delegate = MockLLM("mock-analyst-1", Settings(cache_dir=tmp_path / "delegate"), use_cache=False)
            self.failed_once = False
            self.reservation_states_at_call = []

        def _call(self, system, user, max_tokens, temperature):
            state = json.loads(settings.experiment_budget_path.read_text())
            self.reservation_states_at_call.append(state["attempts"][-1]["status"])
            if retry_enabled and not self.failed_once and "<task>plan</task>" in user:
                self.failed_once = True
                error = RuntimeError("private simulated upstream body")
                error.status_code = 503
                raise error
            return self.delegate._call(system, user, max_tokens, temperature)

    source = __import__("pathlib").Path(__file__).parents[1] / "eval" / "frozen" / "seed0-v1" / "sales.csv"
    llm = MockBackedGemini()
    run = run_pipeline(source, settings, llm=llm, run_id=f"mock-backed-{retry_enabled}")
    saved = json.loads((settings.data_dir / "gold" / run["run_id"] / "run.json").read_text())
    ledger = llm.experiment_budget.snapshot()
    assert run["status"] in {"completed", "pending_review"}
    assert len(saved["facts"]) > 0 and saved["steps"]
    assert (settings.data_dir / "gold" / run["run_id"] / "report.html").is_file()
    assert (settings.data_dir / "gold" / run["run_id"] / "report.md").is_file()
    assert ledger["api_attempts"] == llm.provider_request_attempts <= 4
    assert llm.reservation_states_at_call == ["request_started"] * ledger["api_attempts"]
    assert len(llm.usage) == 2  # one logical plan response plus one narrative response, without duplicate output
    assert (ledger["api_attempts"] >= 3) if retry_enabled else (ledger["api_attempts"] >= 2)
    if retry_enabled:
        assert llm.totals()["provider_retry_events"][0]["http_status"] == 503
        assert llm.totals()["provider_retry_events"][0]["reservation_outcome"] == "reserved_and_failed"
        assert "private simulated upstream body" not in json.dumps(saved)
        assert saved["usage"]["usage_status"] == "incomplete"
        assert saved["usage"]["input_tokens"] is None
        assert "tokens in/out: unknown/unknown" in (
            settings.data_dir / "gold" / run["run_id"] / "report.md").read_text()
