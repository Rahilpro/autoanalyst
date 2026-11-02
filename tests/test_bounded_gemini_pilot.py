import json
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

import pytest
from eval.run_eval import bounded_quota_ledger_path, main

from autoanalyst.config import Settings
from autoanalyst.llm import (
    BaseLLM,
    BudgetExceededError,
    ConfigError,
    ExperimentBudget,
    LLMFormatError,
    LLMResponse,
    complete_json,
    validate_gemini_bounded_pilot_attestation,
)


def bounded_attestation(now=None, **updates):
    from autoanalyst.llm import PRICES

    now = now or datetime.now(timezone.utc)
    local_day = now.astimezone(ZoneInfo("America/Los_Angeles")).date()
    reset = datetime.combine(local_day, time.min, ZoneInfo("America/Los_Angeles")).astimezone(timezone.utc)
    value = {
        "schema_version": 1,
        "mode": "exclusive_free_tier_pilot",
        "provider": "gemini",
        "model_id": "gemini-3.6-flash",
        "project_id": "synthetic-project-for-tests",
        "usage_tier": "free",
        "project_billing_enabled": False,
        "key_association_confirmed": True,
        "model_available_in_free_tier": True,
        "model_quota_confirmed": True,
        "exclusive_use_confirmed": True,
        "no_api_usage_since_reset_confirmed": True,
        "single_execution_host_confirmed": True,
        "operator_confirmed": True,
        "evidence_source": "synthetic test fixture",
        "checked_at_utc": now.isoformat(),
        "pricing_verified_at": now.date().isoformat(),
        "reset_boundary_utc": reset.isoformat(),
        "usage_basis": "operator_exclusive_project_since_daily_reset",
        "quota_limits": {
            "model_id": "gemini-3.6-flash",
            "requests_per_minute": 5,
            "input_tokens_per_minute": 250_000,
            "requests_per_day": 20,
        },
        "free_rate_usd_per_million_tokens": {"input": 0.0, "output": 0.0},
        "paid_equivalent_rate_usd_per_million_tokens": {
            "input": PRICES["gemini-3.6-flash"][0],
            "output": PRICES["gemini-3.6-flash"][1],
        },
    }
    value.update(updates)
    return value


def test_bounded_attestation_is_separate_from_usage_telemetry(tmp_path):
    path = tmp_path / "bounded.json"
    path.write_text(json.dumps(bounded_attestation()))
    validated = validate_gemini_bounded_pilot_attestation(
        path, model="gemini-3.6-flash", max_api_attempts=4,
    )
    assert validated["usage_basis"] == "operator_exclusive_project_since_daily_reset"
    assert "observed_usage" not in validated
    assert "remaining_quota" not in validated


def test_http_503_retains_unknown_usage_and_only_budget_reservations(tmp_path):
    attestation_path = tmp_path / "attestation.json"
    attestation_path.write_text(json.dumps(bounded_attestation()))
    settings = Settings(
        provider="gemini", model="gemini-3.6-flash", data_dir=tmp_path / "lake",
        cache_dir=tmp_path / "cache", use_cache=False, billing_mode="gemini_bounded_free",
        gemini_bounded_pilot_attestation=attestation_path,
        experiment_budget_path=tmp_path / "shared-budget.json", experiment_budget_usd=10,
        experiment_max_api_attempts=4, experiment_max_input_tokens=84_096,
    )

    class ProviderUnavailable(BaseLLM):
        name = "gemini"

        def _call(self, *_args):
            error = RuntimeError("HTTP 503")
            error.http_status = 503
            raise error

    llm = ProviderUnavailable("gemini-3.6-flash", settings)
    with pytest.raises(RuntimeError, match="HTTP 503"):
        llm.complete("system", "user", stage="plan", max_tokens=6000)

    totals = llm.totals()
    ledger = llm.experiment_budget.snapshot()
    assert totals["usage_status"] == "unknown" and totals["usage_complete"] is False
    assert totals["provider_request_attempts"] == 1 and totals["unknown_usage_calls"] == 1
    assert totals["input_tokens"] is None and totals["output_tokens"] is None
    assert totals["cost_usd"] is None and totals["paid_tier_equivalent_cost_usd"] is None
    assert totals["billable_cost_usd"] is None
    assert ledger["attempts"][0]["status"] == "failed_usage_unknown"
    assert ledger["attempts"][0]["input_token_bound"] > 0
    assert ledger["attempts"][0]["estimated_cost_usd"] > 0


@pytest.mark.parametrize(("field", "value", "message"), [
    ("project_billing_enabled", True, "billing must be disabled"),
    ("exclusive_use_confirmed", False, "exclusive project use"),
    ("no_api_usage_since_reset_confirmed", False, "usage since reset"),
    ("single_execution_host_confirmed", False, "single execution host"),
    ("model_quota_confirmed", False, "model-specific quota"),
])
def test_bounded_attestation_fails_closed_on_unconfirmed_conditions(tmp_path, field, value, message):
    path = tmp_path / "bounded.json"
    path.write_text(json.dumps(bounded_attestation(**{field: value})))
    with pytest.raises(ConfigError, match=message):
        validate_gemini_bounded_pilot_attestation(
            path, model="gemini-3.6-flash", max_api_attempts=4,
        )


def test_bounded_mode_rejects_usage_telemetry_fields_and_wrong_model(tmp_path):
    path = tmp_path / "bounded.json"
    path.write_text(json.dumps(bounded_attestation(observed_usage={"requests_today": 0})))
    with pytest.raises(ConfigError, match="must not contain inferred or telemetry usage counts"):
        validate_gemini_bounded_pilot_attestation(
            path, model="gemini-3.6-flash", max_api_attempts=4,
        )
    path.write_text(json.dumps(bounded_attestation()))
    with pytest.raises(ConfigError, match="only supports gemini-3.6-flash"):
        validate_gemini_bounded_pilot_attestation(path, model="gemini-3.8-flash", max_api_attempts=4)


def test_bounded_mode_rejects_more_than_four_attempts_or_insufficient_tpm(tmp_path):
    path = tmp_path / "bounded.json"
    path.write_text(json.dumps(bounded_attestation()))
    with pytest.raises(ConfigError, match="exactly four total API attempts"):
        validate_gemini_bounded_pilot_attestation(
            path, model="gemini-3.6-flash", max_api_attempts=5,
        )
    limits = bounded_attestation()["quota_limits"]
    limits["input_tokens_per_minute"] = 79_999
    path.write_text(json.dumps(bounded_attestation(quota_limits=limits)))
    with pytest.raises(ConfigError, match="84,096-token bounded input ceiling"):
        validate_gemini_bounded_pilot_attestation(
            path, model="gemini-3.6-flash", max_api_attempts=4,
        )


def test_bounded_attestation_requires_current_reset_window_and_fresh_confirmation(tmp_path):
    from datetime import timedelta

    now = datetime.now(timezone.utc)
    path = tmp_path / "bounded.json"
    stale = bounded_attestation(now - timedelta(minutes=11))
    path.write_text(json.dumps(stale))
    with pytest.raises(ConfigError, match="confirmation is stale"):
        validate_gemini_bounded_pilot_attestation(path, model="gemini-3.6-flash", max_api_attempts=4)

    wrong_reset = bounded_attestation()
    wrong_reset["reset_boundary_utc"] = "2026-10-29T07:00:00+00:00"
    path.write_text(json.dumps(wrong_reset))
    with pytest.raises(ConfigError, match="current midnight Pacific"):
        validate_gemini_bounded_pilot_attestation(path, model="gemini-3.6-flash", max_api_attempts=4)


def test_bounded_request_ledger_paces_starts_and_persists_failed_reservations(tmp_path, monkeypatch):
    import autoanalyst.llm as llm_module

    clock = {"now": 100.0, "slept": []}
    monkeypatch.setattr(llm_module.time, "time", lambda: clock["now"])

    def sleep(seconds):
        clock["slept"].append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(llm_module.time, "sleep", sleep)
    path = tmp_path / "shared-budget.json"
    budget = ExperimentBudget(
        path, budget_usd=10, max_api_attempts=4, max_input_tokens=80_000,
        min_request_interval_s=15,
    )
    first = budget.reserve("gemini-3.6-flash", "plan", 20_000, 2_000)
    with budget.request_slot(first):
        pass
    budget.fail(first)  # A failed call remains charged to the persistent attempt cap.
    clock["now"] += 5
    second = budget.reserve("gemini-3.6-flash", "analysis", 20_000, 2_000)
    with budget.request_slot(second):
        pass
    assert clock["slept"] == [10]
    state = ExperimentBudget(
        path, budget_usd=10, max_api_attempts=4, max_input_tokens=80_000,
        min_request_interval_s=15,
    ).snapshot()
    assert state["api_attempts"] == 2
    assert state["attempts"][0]["status"] == "failed_usage_unknown"
    assert state["attempts"][1]["request_started_at"] == 115.0


def test_bounded_request_ledger_enforces_attempt_and_input_caps(tmp_path):
    budget = ExperimentBudget(
        tmp_path / "budget.json", budget_usd=10, max_api_attempts=4,
        max_input_tokens=40_000, min_request_interval_s=15,
    )
    budget.reserve("gemini-3.6-flash", "plan", 20_000, 1_000)
    budget.reserve("gemini-3.6-flash", "narrate", 20_000, 1_000)
    with pytest.raises(BudgetExceededError, match="input-token quota"):
        budget.reserve("gemini-3.6-flash", "repair", 20_000, 1_000)

    cap = ExperimentBudget(
        tmp_path / "attempt-cap.json", budget_usd=10, max_api_attempts=2,
        max_input_tokens=80_000, min_request_interval_s=15,
    )
    cap.reserve("gemini-3.6-flash", "one", 20_000, 1_000)
    cap.reserve("gemini-3.6-flash", "two", 20_000, 1_000)
    with pytest.raises(BudgetExceededError, match="attempt limit"):
        cap.reserve("gemini-3.6-flash", "three", 20_000, 1_000)


def test_bounded_project_reset_ledger_is_stable_and_claim_survives_restart(tmp_path):
    path = bounded_quota_ledger_path("a" * 20, "2026-10-30T07:00:00+00:00")
    assert path == bounded_quota_ledger_path("a" * 20, "2026-10-30T07:00:00+00:00")
    assert path != bounded_quota_ledger_path("b" * 20, "2026-10-30T07:00:00+00:00")
    assert path != bounded_quota_ledger_path("a" * 20, "2026-10-31T07:00:00+00:00")
    path = tmp_path / "shared.json"
    budget = ExperimentBudget(path, budget_usd=10, max_api_attempts=4,
                              max_input_tokens=84_096, min_request_interval_s=15)
    budget.claim_pilot("attempt-one")
    restarted = ExperimentBudget(path, budget_usd=10, max_api_attempts=4,
                                 max_input_tokens=84_096, min_request_interval_s=15)
    with pytest.raises(BudgetExceededError, match="already claimed"):
        restarted.claim_pilot("attempt-two")


def test_interrupted_request_remains_counted_and_cannot_be_replayed(tmp_path):
    path = tmp_path / "interrupted.json"
    budget = ExperimentBudget(
        path, budget_usd=10, max_api_attempts=4, max_input_tokens=84_096,
        min_request_interval_s=15,
    )
    reservation = budget.reserve("gemini-3.6-flash", "plan", 21_024, 2_000)
    with budget.request_slot(reservation):
        pass  # Simulate process loss before settle()/fail().

    resumed = ExperimentBudget(
        path, budget_usd=10, max_api_attempts=4, max_input_tokens=84_096,
        min_request_interval_s=15,
    )
    snapshot = resumed.snapshot()
    assert snapshot["api_attempts"] == 1
    assert snapshot["attempts"][0]["status"] == "request_started"
    with pytest.raises(BudgetExceededError, match="already started"):
        with resumed.request_slot(reservation):
            pass


def test_bounded_llm_stops_after_one_429_without_retry_or_secret_disclosure(tmp_path, caplog):
    proof = tmp_path / "bounded.json"
    proof.write_text(json.dumps(bounded_attestation()))
    settings = Settings(
        provider="gemini", model="gemini-3.6-flash", cache_dir=tmp_path, use_cache=False,
        billing_mode="gemini_bounded_free", gemini_bounded_pilot_attestation=proof,
        experiment_budget_path=tmp_path / "shared-budget.json", experiment_budget_usd=10,
        experiment_max_api_attempts=4, experiment_max_input_tokens=84_096,
    )

    class RateLimited(BaseLLM):
        name = "gemini"

        def __init__(self):
            super().__init__("gemini-3.6-flash", settings, use_cache=False)
            self.calls = 0

        def _call(self, *_args):
            self.calls += 1
            error = RuntimeError("secret-bearing provider diagnostic")
            error.status_code = 429
            raise error

    llm = RateLimited()
    with pytest.raises(RuntimeError, match="HTTP 429") as failure:
        llm.complete("system", "synthetic", stage="plan", max_tokens=100)
    state = ExperimentBudget(
        settings.experiment_budget_path, budget_usd=10, max_api_attempts=4,
        max_input_tokens=84_096, min_request_interval_s=15,
    ).snapshot()
    assert llm.calls == 1
    assert state["api_attempts"] == 1
    assert state["attempts"][0]["status"] == "failed_usage_unknown"
    assert "secret-bearing provider diagnostic" not in caplog.text
    assert "secret-bearing provider diagnostic" not in str(failure.value)


def test_bounded_llm_preserves_http_503_without_retry_or_raw_error(tmp_path, caplog):
    proof = tmp_path / "bounded.json"
    proof.write_text(json.dumps(bounded_attestation()))
    settings = Settings(
        provider="gemini", model="gemini-3.6-flash", cache_dir=tmp_path, use_cache=False,
        billing_mode="gemini_bounded_free", gemini_bounded_pilot_attestation=proof,
        experiment_budget_path=tmp_path / "shared-budget.json", experiment_budget_usd=10,
        experiment_max_api_attempts=4, experiment_max_input_tokens=84_096,
    )

    class Unavailable(BaseLLM):
        name = "gemini"

        def __init__(self):
            super().__init__("gemini-3.6-flash", settings, use_cache=False)
            self.calls = 0

        def _call(self, *_args):
            self.calls += 1
            error = RuntimeError("raw upstream payload secret-value")
            error.status_code = 503
            raise error

    llm = Unavailable()
    with pytest.raises(RuntimeError, match="HTTP 503") as failure:
        llm.complete("system", "synthetic", stage="repair_code", max_tokens=100)
    state = ExperimentBudget(
        settings.experiment_budget_path, budget_usd=10, max_api_attempts=4,
        max_input_tokens=84_096, min_request_interval_s=15,
    ).snapshot()
    assert llm.calls == 1
    assert getattr(failure.value, "http_status", None) == 503
    assert state["api_attempts"] == 1
    assert state["attempts"][0]["stage"] == "repair_code"
    assert state["attempts"][0]["status"] == "failed_usage_unknown"
    assert "raw upstream payload" not in caplog.text
    assert "raw upstream payload" not in str(failure.value)


def test_bounded_json_response_does_not_trigger_hidden_format_retry():
    from types import SimpleNamespace

    calls = []
    llm = SimpleNamespace(
        settings=Settings(billing_mode="gemini_bounded_free"),
        complete=lambda *_args, **_kwargs: (calls.append(1) or LLMResponse("not-json")),
    )
    with pytest.raises(LLMFormatError):
        complete_json(llm, "system", "user", stage="plan", retries=4)
    assert len(calls) == 1


def test_bounded_narration_propagates_failure_instead_of_fallback(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from autoanalyst.narrator import narrate

    class Ledger:
        def to_prompt(self):
            return "synthetic facts"

    settings = Settings(billing_mode="gemini_bounded_free")
    monkeypatch.setattr("autoanalyst.narrator.complete_json",
                        lambda *_args, **_kwargs: (_ for _ in ()).throw(LLMFormatError("bad JSON")))
    with pytest.raises(LLMFormatError):
        narrate(SimpleNamespace(), Ledger(), [], "goal", settings)


def test_bounded_attestation_cli_is_offline_and_redacts_operator_details(tmp_path, capsys):
    proof = tmp_path / "bounded.json"
    proof.write_text(json.dumps(bounded_attestation()))
    assert main([
        "--validate-gemini-bounded-pilot-attestation",
        "--gemini-bounded-pilot-attestation", str(proof),
        "--models", "gemini-3.6-flash", "--max-api-attempts", "4",
    ]) == 0
    output = capsys.readouterr().out
    assert '"valid": true' in output
    assert "synthetic-project-for-tests" not in output
    assert "requests_today" not in output


def test_bounded_pilot_rejects_provider_fallback_before_creating_output(tmp_path, monkeypatch):
    monkeypatch.setattr("eval.run_eval.Settings.from_env", lambda: Settings())
    proof = tmp_path / "bounded.json"
    proof.write_text(json.dumps(bounded_attestation()))
    out = tmp_path / "results"
    with pytest.raises(SystemExit, match="only frozen sales, Gemini 3.6 Flash"):
        main([
            "--datasets", "sales", "--providers", "openai", "--models", "gpt-5.6-terra",
            "--repeats", "1", "--no-ablation", "--out", str(out),
            "--experiment-id", "bounded-no-fallback", "--budget-usd", "10",
            "--max-api-attempts", "4", "--gemini-bounded-pilot-attestation", str(proof),
        ])
    assert not out.exists()
