import json
from datetime import datetime, timedelta, timezone

import pytest
from eval.run_eval import main

from autoanalyst.config import Settings
from autoanalyst.llm import (
    BaseLLM,
    ConfigError,
    LLMResponse,
    estimate_cost,
    validate_gemini_free_tier_attestation,
)


def attestation(**updates):
    now = datetime.now(timezone.utc)
    value = {
        "schema_version": 1,
        "provider": "gemini",
        "model_id": "gemini-3.8-flash",
        "usage_tier": "free",
        "project_billing_enabled": False,
        "model_available_in_free_tier": True,
        "model_quota_confirmed": True,
        "quota_limits": {
            "requests_per_minute": 5,
            "input_tokens_per_minute": 250_000,
            "requests_per_day": 20,
        },
        "observed_usage": {
            "status": "available",
            "requests_today": 0,
            "input_tokens_current_minute": 0,
            "observed_at_utc": now.isoformat(),
        },
        "checked_at_utc": now.isoformat(),
        "pricing_verified_at": now.date().isoformat(),
        "free_rate_usd_per_million_tokens": {"input": 0.0, "output": 0.0},
        "paid_equivalent_rate_usd_per_million_tokens": {"input": 0.75, "output": 3.75},
        "operator_confirmed": True,
        "evidence_source": "Google AI Studio project billing and rate limits",
    }
    value.update(updates)
    return value


def test_free_tier_attestation_fails_closed_for_missing_or_paid_project(tmp_path):
    missing = tmp_path / "missing.json"
    with pytest.raises((ConfigError, ValueError), match="attestation"):
        validate_gemini_free_tier_attestation(missing, model="gemini-3.8-flash",
                                               max_api_attempts=10, input_token_floor=20_000)

    proof = tmp_path / "paid.json"
    proof.write_text(json.dumps(attestation(project_billing_enabled=True)))
    with pytest.raises((ConfigError, ValueError), match="billing|free"):
        validate_gemini_free_tier_attestation(proof, model="gemini-3.8-flash",
                                               max_api_attempts=10, input_token_floor=20_000)


@pytest.mark.parametrize("changes", [
    {"usage_tier": "tier_1"},
    {"model_id": "unknown-model"},
    {"model_available_in_free_tier": False},
    {"model_quota_confirmed": False},
    {"free_rate_usd_per_million_tokens": {"input": 1.0, "output": 1.0}},
    {"quota_limits": {"requests_per_minute": 5, "input_tokens_per_minute": 250_000,
                       "requests_per_day": 2}},
    {"observed_usage": {"status": "available", "requests_today": 20,
                         "input_tokens_current_minute": 0, "observed_at_utc": "2026-10-28T12:00:00+00:00"}},
    {"observed_usage": {"status": "available", "requests_today": True,
                         "input_tokens_current_minute": 0, "observed_at_utc": "2026-10-28T12:00:00+00:00"}},
])
def test_free_tier_attestation_rejects_unverified_or_insufficient_quota(tmp_path, changes):
    proof = tmp_path / "attestation.json"
    proof.write_text(json.dumps(attestation(**changes)))
    with pytest.raises((ConfigError, ValueError)):
        validate_gemini_free_tier_attestation(proof, model="gemini-3.8-flash",
                                               max_api_attempts=10, input_token_floor=20_000)


def test_free_tier_attestation_must_be_recent(tmp_path):
    old = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    proof = tmp_path / "old.json"
    proof.write_text(json.dumps(attestation(checked_at_utc=old)))
    with pytest.raises((ConfigError, ValueError), match="stale|24 hours|recent"):
        validate_gemini_free_tier_attestation(proof, model="gemini-3.8-flash",
                                               max_api_attempts=10, input_token_floor=20_000)


def test_free_gemini_cost_is_zero_only_with_verified_attestation_and_keeps_paid_equivalent(tmp_path):
    proof = tmp_path / "attestation.json"
    proof.write_text(json.dumps(attestation()))
    settings = Settings(provider="gemini", model="gemini-3.8-flash", billing_mode="gemini_free",
                        gemini_free_tier_attestation=proof, experiment_input_token_floor=20_000,
                        experiment_budget_path=tmp_path / "budget.json", experiment_budget_usd=10,
                        experiment_max_api_attempts=4,
                        experiment_max_input_tokens=80_000)

    class FakeGemini(BaseLLM):
        name = "gemini"

        def _call(self, system, user, max_tokens, temperature):
            return LLMResponse("ok", input_tokens=100, output_tokens=50)

    response = FakeGemini("gemini-3.8-flash", settings, use_cache=False).complete("sys", "user")
    assert response.cost_usd == 0
    assert response.billable_cost_usd == 0
    assert response.paid_tier_equivalent_cost_usd == pytest.approx(0.0002625)
    assert estimate_cost("gemini-3.8-flash", 100, 50) == response.paid_tier_equivalent_cost_usd


def test_free_tier_does_not_make_unknown_prices_free():
    with pytest.raises(ConfigError, match="No cost estimate"):
        estimate_cost("unknown-model", 100, 50)


def test_free_tier_mode_cannot_construct_gemini_client_without_attestation():
    class Gemini(BaseLLM):
        name = "gemini"

    with pytest.raises(ConfigError, match="attestation"):
        Gemini("gemini-3.8-flash", Settings(provider="gemini", model="gemini-3.8-flash",
                                              billing_mode="gemini_free"))


def test_gemini_quota_exhaustion_is_not_retried_as_transient():
    from autoanalyst.llm import is_transient

    class QuotaError(Exception):
        status_code = 429

    assert is_transient(QuotaError("RESOURCE_EXHAUSTED: quota exceeded for requests per day")) is False
    assert is_transient(QuotaError("rate limit exceeded for requests per minute")) is True


def test_free_tier_attempt_reservations_preserve_tokens_and_paid_equivalent(tmp_path, monkeypatch):
    proof = tmp_path / "attestation.json"
    proof.write_text(json.dumps(attestation()))
    budget_path = tmp_path / "budget.json"
    settings = Settings(provider="gemini", model="gemini-3.8-flash", billing_mode="gemini_free",
                        gemini_free_tier_attestation=proof, experiment_input_token_floor=20_000,
                        experiment_budget_path=budget_path, experiment_budget_usd=10,
                        experiment_max_api_attempts=4, experiment_max_input_tokens=80_000)

    class FakeGemini(BaseLLM):
        name = "gemini"

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.calls = 0

        def _call(self, system, user, max_tokens, temperature):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("rate limit exceeded for requests per minute")
            return LLMResponse("ok", input_tokens=100, output_tokens=50)

    monkeypatch.setattr("autoanalyst.llm.time.sleep", lambda _seconds: None)
    llm = FakeGemini("gemini-3.8-flash", settings, use_cache=False)
    response = llm.complete("sys", "user")
    totals = llm.totals()
    assert llm.calls == 2
    assert response.billable_cost_usd == 0
    assert totals["paid_tier_equivalent_cost_usd"] == pytest.approx(0.0002625)
    assert totals["billable_cost_usd"] == 0
    assert totals["input_tokens"] == 100
    from autoanalyst.llm import ExperimentBudget

    budget = ExperimentBudget(budget_path, budget_usd=10, max_api_attempts=4,
                              max_input_tokens=80_000).snapshot()
    assert budget["api_attempts"] == 2
    assert budget["input_tokens_reserved"] >= 40_000


def test_cli_free_mode_requires_sales_gemini_single_repeat_repair_and_attestation(tmp_path):
    proof = tmp_path / "attestation.json"
    proof.write_text(json.dumps(attestation()))
    common = ["--providers", "gemini", "--models", "gemini-3.8-flash", "--repeats", "1",
              "--no-ablation", "--budget-usd", "10", "--max-api-attempts", "4",
              "--gemini-free-tier-attestation", str(proof), "--out", str(tmp_path),
              "--experiment-id", "free-gemini-test"]
    with pytest.raises(SystemExit, match="Gemini Free Tier mode permits only frozen sales"):
        main(["--datasets", "churn", *common])


def test_cli_free_mode_requires_explicit_attestation_before_creating_output(tmp_path):
    proof = tmp_path / "missing-attestation.json"
    output = tmp_path / "new-experiments"
    with pytest.raises(SystemExit, match="free-tier attestation"):
        main(["--datasets", "sales", "--providers", "gemini", "--models", "gemini-3.8-flash",
              "--repeats", "1", "--no-ablation", "--budget-usd", "10",
              "--gemini-free-tier-attestation", str(proof), "--out", str(output),
              "--experiment-id", "blocked-free-run"])
    assert not output.exists()


def test_offline_free_tier_preflight_validates_proof_without_creating_run(tmp_path, capsys):
    proof = tmp_path / "attestation.json"
    proof.write_text(json.dumps(attestation()))
    output = tmp_path / "not-created"
    assert main(["--validate-gemini-free-tier-attestation", "--gemini-free-tier-attestation", str(proof),
                 "--models", "gemini-3.8-flash", "--max-api-attempts", "4", "--out", str(output)]) == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True
    assert not output.exists()


def test_experiment_budget_enforces_attested_input_token_quota(tmp_path):
    from autoanalyst.llm import BudgetExceededError, ExperimentBudget

    budget = ExperimentBudget(tmp_path / "budget.json", budget_usd=10, max_api_attempts=3,
                              max_input_tokens=30_000)
    budget.reserve("gemini-3.8-flash", "plan", 20_000, 18_000)
    with pytest.raises(BudgetExceededError, match="input-token quota"):
        budget.reserve("gemini-3.8-flash", "repair", 20_000, 18_000)


def test_unavailable_usage_is_explicit_and_blocks_free_tier_execution(tmp_path):
    proof = tmp_path / "unknown-usage.json"
    proof.write_text(json.dumps(attestation(observed_usage={
        "status": "unavailable", "requests_today": None,
        "input_tokens_current_minute": None, "observed_at_utc": None,
    })))
    with pytest.raises(ConfigError, match="usage telemetry unavailable"):
        validate_gemini_free_tier_attestation(proof, model="gemini-3.8-flash",
                                               max_api_attempts=1, input_token_floor=20_000)


def test_configured_daily_requests_and_per_minute_input_limits_are_distinct(tmp_path):
    proof = tmp_path / "limits.json"
    proof.write_text(json.dumps(attestation()))
    validated = validate_gemini_free_tier_attestation(
        proof, model="gemini-3.8-flash", max_api_attempts=4, input_token_floor=20_000,
    )
    assert validated["quota_limits"] == {
        "requests_per_minute": 5, "input_tokens_per_minute": 250_000, "requests_per_day": 20,
    }
    assert validated["remaining_quota"]["requests_today"] == 20
    assert "input_tokens_today" not in validated["remaining_quota"]

    proof.write_text(json.dumps(attestation(observed_usage={
        "status": "available", "requests_today": 17, "input_tokens_current_minute": 0,
        "observed_at_utc": datetime.now(timezone.utc).isoformat(),
    })))
    with pytest.raises(ConfigError, match="remaining daily request quota"):
        validate_gemini_free_tier_attestation(
            proof, model="gemini-3.8-flash", max_api_attempts=4, input_token_floor=20_000,
        )

    proof.write_text(json.dumps(attestation()))
    with pytest.raises(ConfigError, match="per-minute request limit"):
        validate_gemini_free_tier_attestation(
            proof, model="gemini-3.8-flash", max_api_attempts=6, input_token_floor=20_000,
        )

    proof.write_text(json.dumps(attestation(observed_usage={
        "status": "available", "requests_today": 0, "input_tokens_current_minute": 200_001,
        "observed_at_utc": datetime.now(timezone.utc).isoformat(),
    })))
    with pytest.raises(ConfigError, match="remaining input TPM"):
        validate_gemini_free_tier_attestation(
            proof, model="gemini-3.8-flash", max_api_attempts=3, input_token_floor=20_000,
        )


def test_input_tpm_limit_is_not_mistaken_for_daily_token_quota(tmp_path):
    proof = tmp_path / "tpm.json"
    proof.write_text(json.dumps(attestation(quota_limits={
        "requests_per_minute": 5, "input_tokens_per_minute": 19_999, "requests_per_day": 20,
    })))
    with pytest.raises(ConfigError, match="input TPM limit"):
        validate_gemini_free_tier_attestation(
            proof, model="gemini-3.8-flash", max_api_attempts=1, input_token_floor=20_000,
        )
