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
    gemini_free_tier_connectivity_probe,
    validate_gemini_free_tier_attestation,
)


def attestation(model_id="gemini-3.8-flash", **updates):
    now = datetime.now(timezone.utc)
    # Synthetic test fixture only; never use these quotas as account evidence.
    value = {
        "schema_version": 1,
        "provider": "gemini",
        "model_id": model_id,
        "usage_tier": "free",
        "project_billing_enabled": False,
        "model_available_in_free_tier": True,
        "model_quota_confirmed": True,
        "quota_limits": {
            "requests_per_minute": 5,
            "input_tokens_per_minute": 250_000,
            "requests_per_day": 20,
            **({"model_id": model_id} if model_id == "gemini-3.6-flash" else {}),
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


def test_gemini_36_attestation_is_model_specific_and_does_not_reuse_38_evidence(tmp_path):
    proof = tmp_path / "gemini36.json"
    proof.write_text(json.dumps(attestation(model_id="gemini-3.8-flash")))
    with pytest.raises(ConfigError, match="confirm this model"):
        validate_gemini_free_tier_attestation(
            proof, model="gemini-3.6-flash", max_api_attempts=4, input_token_floor=20_000,
        )

    proof.write_text(json.dumps(attestation(model_id="gemini-3.6-flash")))
    checked = validate_gemini_free_tier_attestation(
        proof, model="gemini-3.6-flash", max_api_attempts=4, input_token_floor=20_000,
    )
    assert checked["model_id"] == "gemini-3.6-flash"
    assert checked["quota_limits"]["model_id"] == "gemini-3.6-flash"

    wrong_quota = attestation(model_id="gemini-3.6-flash")
    wrong_quota["quota_limits"]["model_id"] = "gemini-3.8-flash"
    proof.write_text(json.dumps(wrong_quota))
    with pytest.raises(ConfigError, match="quota evidence must identify the selected model"):
        validate_gemini_free_tier_attestation(
            proof, model="gemini-3.6-flash", max_api_attempts=4, input_token_floor=20_000,
        )


def test_gemini_36_unknown_current_usage_remains_fail_closed(tmp_path):
    proof = tmp_path / "gemini36-unknown.json"
    proof.write_text(json.dumps(attestation(
        model_id="gemini-3.6-flash",
        observed_usage={"status": "unavailable", "requests_today": None,
                        "input_tokens_current_minute": None, "observed_at_utc": None},
    )))
    with pytest.raises(ConfigError, match="usage telemetry unavailable"):
        validate_gemini_free_tier_attestation(
            proof, model="gemini-3.6-flash", max_api_attempts=4, input_token_floor=20_000,
        )


def test_gemini_36_free_tier_client_keeps_paid_estimate_and_budget_guards(tmp_path):
    proof = tmp_path / "gemini36.json"
    proof.write_text(json.dumps(attestation(model_id="gemini-3.6-flash")))
    settings = Settings(provider="gemini", model="gemini-3.6-flash", billing_mode="gemini_free",
                        gemini_free_tier_attestation=proof, experiment_input_token_floor=20_000,
                        experiment_budget_path=tmp_path / "budget.json", experiment_budget_usd=1,
                        experiment_max_api_attempts=4, experiment_max_input_tokens=80_000)

    class FakeGemini(BaseLLM):
        name = "gemini"

        def _call(self, system, user, max_tokens, temperature):
            return LLMResponse("ok", input_tokens=100, output_tokens=50)

    response = FakeGemini("gemini-3.6-flash", settings, use_cache=False).complete("sys", "user")
    assert response.billable_cost_usd == 0
    assert response.cost_usd == 0
    assert response.paid_tier_equivalent_cost_usd == pytest.approx(0.0002625)
    from autoanalyst.llm import ExperimentBudget

    snapshot = ExperimentBudget(settings.experiment_budget_path, budget_usd=1, max_api_attempts=4,
                                max_input_tokens=80_000).snapshot()
    assert snapshot["api_attempts"] == 1


def test_free_eval_schedules_only_attested_gemini_36_sales_model_offline(tmp_path, monkeypatch, capsys):
    from datetime import datetime, timezone

    import eval.run_eval as harness
    import pandas as pd

    proof = tmp_path / "gemini36-attestation.json"
    proof.write_text(json.dumps(attestation(model_id="gemini-3.6-flash")))
    captured = []

    def fake_condition(dataset, provider, model, repair, seed, repeat, base, *,
                       experiment_id, output_dir, on_update):
        captured.append((dataset, provider, model, repair, seed, repeat, base.billing_mode))
        row = harness._base_row(
            dataset, provider, model, repair, seed, repeat, base, experiment_id,
            harness.FROZEN_ROOT / f"{dataset}.csv", f"fake-{experiment_id}",
        )
        row.update(status="completed", finished_at=datetime.now(timezone.utc).isoformat(),
                   needs_review=False, latency_s=0.1)
        on_update(row)
        return row

    monkeypatch.setattr(harness, "run_condition", fake_condition)
    monkeypatch.setattr(harness, "git_is_dirty", lambda: False)
    out = tmp_path / "experiments"
    experiment_id = "offline-gemini36-free-sales"
    result = main([
        "--datasets", "sales", "--providers", "gemini", "--models", "gemini-3.6-flash",
        "--repeats", "1", "--no-ablation", "--out", str(out),
        "--experiment-id", experiment_id, "--budget-usd", "10", "--max-api-attempts", "4",
        "--gemini-free-tier-attestation", str(proof),
    ])
    assert result == 0
    assert captured == [("sales", "gemini", "gemini-3.6-flash", True, 0, 0, "gemini_free")]
    experiment = json.loads((out / experiment_id / "experiment.json").read_text())
    rows = pd.read_csv(out / experiment_id / "results.csv")
    assert experiment["providers_and_models"] == {"gemini": "gemini-3.6-flash"}
    assert experiment["settings"]["concurrency"] == 1
    assert rows["model_id"].tolist() == ["gemini-3.6-flash"]
    assert pd.isna(rows.iloc[0]["temperature"])
    capsys.readouterr()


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
    assert totals["usage_status"] == "incomplete" and totals["usage_complete"] is False
    assert totals["provider_request_attempts"] == 2 and totals["unknown_usage_calls"] == 1
    assert totals["paid_tier_equivalent_cost_usd"] is None and totals["billable_cost_usd"] is None
    assert totals["input_tokens"] is None
    assert totals["measured_paid_tier_equivalent_cost_usd"] == pytest.approx(0.0002625)
    assert totals["measured_input_tokens"] == 100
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


def test_gemini_free_probe_makes_exactly_one_small_sanitized_request(monkeypatch):
    import types

    from google import genai

    seen = {"calls": 0}

    class Models:
        def generate_content(self, **kwargs):
            seen["calls"] += 1
            seen.update(request=kwargs)
            usage = types.SimpleNamespace(prompt_token_count=7, candidates_token_count=2,
                                          thoughts_token_count=1)
            return types.SimpleNamespace(text="private response text", usage_metadata=usage,
                                         model_version="gemini-3.8-flash")

    def fake_client(**kwargs):
        seen["client"] = kwargs
        return types.SimpleNamespace(models=Models())

    monkeypatch.setattr(genai, "Client", fake_client)
    monkeypatch.setenv("GEMINI_API_KEY", "test-secret")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    result = gemini_free_tier_connectivity_probe(
        confirm_project_free_tier=True, confirm_key_association=True, confirm_model_free_tier=True,
    )
    assert seen["calls"] == 1
    assert seen["request"]["model"] == "gemini-3.8-flash"
    assert len(seen["request"]["contents"]) < 100
    assert seen["client"]["api_key"] == "test-secret"
    assert seen["client"]["vertexai"] is False
    assert seen["client"]["http_options"].retry_options.attempts == 1
    assert seen["client"]["http_options"].timeout == 20_000
    assert result["status"] == "success" and result["failure_kind"] is None
    assert result["returned_model"] == "gemini-3.8-flash"
    assert result["input_tokens"] == 7 and result["output_tokens"] == 3
    assert isinstance(result["latency_seconds"], float) and result["latency_seconds"] >= 0
    assert "private response text" not in str(result)


@pytest.mark.parametrize(("response", "expected_kind", "finish", "block"), [
    ("no_candidates", "empty_candidates", None, None),
    ("empty_text", "empty_response", "STOP", None),
    ("max_tokens", "max_tokens", "MAX_TOKENS", None),
    ("safety", "safety_blocked", "SAFETY", None),
    ("prompt_block", "prompt_blocked", None, "SAFETY"),
])
def test_gemini_free_probe_classifies_empty_responses_without_retry(
    monkeypatch, response, expected_kind, finish, block,
):
    import types

    from google import genai

    seen = {"calls": 0}

    class Models:
        def generate_content(self, **kwargs):
            seen["calls"] += 1
            seen["request"] = kwargs
            usage = types.SimpleNamespace(prompt_token_count=8, candidates_token_count=0,
                                          thoughts_token_count=9)
            candidate = types.SimpleNamespace(finish_reason=finish) if response != "no_candidates" else None
            feedback = types.SimpleNamespace(block_reason=block) if block else None
            return types.SimpleNamespace(
                text="" if response != "no_candidates" else None,
                candidates=[] if response == "no_candidates" else [candidate],
                prompt_feedback=feedback, usage_metadata=usage,
                model_version="gemini-3.6-flash",
            )

    monkeypatch.setattr(genai, "Client", lambda **_kwargs: types.SimpleNamespace(models=Models()))
    monkeypatch.setenv("GEMINI_API_KEY", "sensitive-test-key")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    result = gemini_free_tier_connectivity_probe(
        confirm_project_free_tier=True, confirm_key_association=True,
        confirm_model_free_tier=True, model="gemini-3.6-flash",
    )
    assert seen["calls"] == 1
    assert result["status"] == "failed"
    assert result["failure_kind"] == expected_kind
    assert result["candidate_count"] == (0 if response == "no_candidates" else 1)
    assert result["finish_reason"] == finish
    assert result["prompt_block_reason"] == block
    assert result["thoughts_tokens"] == 9
    assert result["output_tokens"] == 9
    assert result["max_output_tokens"] == 128
    assert "sensitive-test-key" not in str(result)
    assert "READY" not in str(result)


def test_gemini_free_probe_disables_sdk_continuation_and_records_missing_usage(monkeypatch):
    import types

    from google import genai

    seen = {"calls": 0}

    class Models:
        def generate_content(self, **kwargs):
            seen["calls"] += 1
            seen["config"] = kwargs["config"].model_dump(exclude_none=True)
            return types.SimpleNamespace(
                text=None, candidates=[], prompt_feedback=None, usage_metadata=None,
                model_version="gemini-3.6-flash",
            )

    monkeypatch.setattr(genai, "Client", lambda **_kwargs: types.SimpleNamespace(models=Models()))
    monkeypatch.setenv("GEMINI_API_KEY", "sensitive-test-key")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    result = gemini_free_tier_connectivity_probe(
        confirm_project_free_tier=True, confirm_key_association=True,
        confirm_model_free_tier=True, model="gemini-3.6-flash",
    )
    assert seen["calls"] == 1
    assert seen["config"]["automatic_continuation"] is False
    assert seen["config"]["max_output_tokens"] == 128
    assert seen["config"]["thinking_config"]["thinking_level"] == "MINIMAL"
    assert result["input_tokens"] is None
    assert result["output_tokens"] is None
    assert result["thoughts_tokens"] is None


@pytest.mark.parametrize(("code", "message", "error_type", "failure_kind"), [
    (400, "bad request payload", "ProviderError", "invalid_request"),
    (401, "unauthorized", "ProviderError", "authentication_or_permission"),
    (403, "permission denied", "ProviderError", "authentication_or_permission"),
    (404, "model not found", "ProviderError", "model_not_found"),
    (429, "RESOURCE_EXHAUSTED quota exceeded", "ProviderError", "quota_or_rate_limit"),
    (500, "internal error", "ProviderError", "provider_unavailable"),
    (503, "temporarily unavailable", "ProviderError", "provider_unavailable"),
    (504, "gateway timeout", "ProviderError", "request_timeout"),
    (None, "connection failed", "ConnectionError", "network_failure"),
    (None, "request timed out", "TimeoutError", "request_timeout"),
])
def test_gemini_free_probe_stops_after_one_sanitized_provider_failure(
    monkeypatch, code, message, error_type, failure_kind,
):
    import types

    from google import genai

    seen = {"calls": 0}

    error_class = type(error_type, (Exception,), {})
    if code is not None:
        error_class.status_code = code

    class Models:
        def generate_content(self, **_kwargs):
            seen["calls"] += 1
            raise error_class(message)

    monkeypatch.setattr(genai, "Client", lambda **_kwargs: types.SimpleNamespace(models=Models()))
    monkeypatch.setenv("GEMINI_API_KEY", "test-secret")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    result = gemini_free_tier_connectivity_probe(
        confirm_project_free_tier=True, confirm_key_association=True, confirm_model_free_tier=True,
    )
    assert seen["calls"] == 1
    assert result["status"] == "failed"
    assert result["failure_kind"] == failure_kind
    assert result["http_status"] == code
    assert message not in str(result) and "test-secret" not in str(result)


def test_gemini_free_probe_requires_both_operator_confirmations_without_request(monkeypatch):
    from google import genai

    seen = {"calls": 0}
    monkeypatch.setattr(genai, "Client", lambda **_kwargs: seen.update(client_created=True))
    monkeypatch.setenv("GEMINI_API_KEY", "test-secret")
    with pytest.raises(ConfigError, match="confirm the non-billing Free Tier project"):
        gemini_free_tier_connectivity_probe(
            confirm_project_free_tier=False, confirm_key_association=True, confirm_model_free_tier=True,
        )
    assert seen["calls"] == 0 and "client_created" not in seen


def test_gemini_free_probe_rejects_ambiguous_keys_without_request(monkeypatch):
    from google import genai

    seen = {"client_created": False}
    monkeypatch.setattr(genai, "Client", lambda **_kwargs: seen.update(client_created=True))
    monkeypatch.setenv("GEMINI_API_KEY", "first-secret")
    monkeypatch.setenv("GOOGLE_API_KEY", "different-secret")
    with pytest.raises(ConfigError, match="ambiguous project selection"):
        gemini_free_tier_connectivity_probe(
            confirm_project_free_tier=True, confirm_key_association=True, confirm_model_free_tier=True,
        )
    assert seen["client_created"] is False


def test_gemini_free_probe_cli_requires_and_echoes_only_sanitized_result(monkeypatch, capsys):
    from autoanalyst.cli import main

    seen = {}

    def fake_probe(**kwargs):
        if not (kwargs["confirm_project_free_tier"] and kwargs["confirm_key_association"]):
            raise ConfigError("confirm the non-billing Free Tier project and API key association")
        if kwargs["model"] == "gemini-3.6-flash" and not kwargs["confirm_model_free_tier"]:
            raise ConfigError("confirm Gemini 3.6 Flash is listed as Free Tier for this project")
        seen.update(kwargs)
        return {"status": "failed", "failure_kind": "quota_exhausted", "returned_model": None,
                "input_tokens": None, "output_tokens": None, "latency_seconds": 0.01}

    monkeypatch.setattr("autoanalyst.cli.gemini_free_tier_connectivity_probe", fake_probe)
    assert main(["gemini-free-probe"]) == 1
    assert "confirm the non-billing Free Tier project" in capsys.readouterr().err
    assert seen == {}
    assert main(["gemini-free-probe", "--confirm-free-tier-project",
                 "--confirm-key-project-association"]) == 1
    assert seen == {"confirm_project_free_tier": True, "confirm_key_association": True,
                    "confirm_model_free_tier": False, "model": "gemini-3.8-flash"}
    assert "quota_exhausted" in capsys.readouterr().out
    assert main(["gemini-free-probe", "--model", "gemini-3.6-flash",
                 "--confirm-free-tier-project", "--confirm-key-project-association"]) == 1
    assert "confirm Gemini 3.6 Flash is listed" in capsys.readouterr().err
    assert main(["gemini-free-probe", "--model", "gemini-3.6-flash",
                 "--confirm-free-tier-project", "--confirm-key-project-association",
                 "--confirm-model-free-tier"]) == 1
    assert seen["model"] == "gemini-3.6-flash"
    capsys.readouterr()


def test_gemini_36_free_probe_sends_exact_model_without_changing_38_default(monkeypatch):
    import types

    from google import genai

    seen = {"calls": 0}

    class Models:
        def generate_content(self, **kwargs):
            seen["calls"] += 1
            seen["request"] = kwargs
            usage = types.SimpleNamespace(prompt_token_count=8, candidates_token_count=2,
                                          thoughts_token_count=0)
            return types.SimpleNamespace(text="READY", usage_metadata=usage,
                                         model_version="gemini-3.6-flash")

    monkeypatch.setattr(genai, "Client", lambda **_kwargs: types.SimpleNamespace(models=Models()))
    monkeypatch.setenv("GEMINI_API_KEY", "test-secret")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    result = gemini_free_tier_connectivity_probe(
        confirm_project_free_tier=True, confirm_key_association=True,
        confirm_model_free_tier=True, model="gemini-3.6-flash",
    )
    config = seen["request"]["config"].model_dump(exclude_none=True)
    assert seen["calls"] == 1
    assert seen["request"]["model"] == "gemini-3.6-flash"
    assert "temperature" not in config
    assert result["requested_model"] == "gemini-3.6-flash"
    assert result["returned_model"] == "gemini-3.6-flash"
    assert result["status"] == "success"


def test_gemini_free_probe_rejects_unapproved_model_without_request(monkeypatch):
    from google import genai

    seen = {"client_created": False}
    monkeypatch.setattr(genai, "Client", lambda **_kwargs: seen.update(client_created=True))
    monkeypatch.setenv("GEMINI_API_KEY", "test-secret")
    with pytest.raises(ConfigError, match="not an explicitly allowed Free Tier probe model"):
        gemini_free_tier_connectivity_probe(
            confirm_project_free_tier=True, confirm_key_association=True,
            confirm_model_free_tier=True, model="gemini-3.7-flash",
        )
    assert seen["client_created"] is False


def test_gemini_36_probe_requires_model_specific_free_tier_confirmation(monkeypatch):
    from google import genai

    seen = {"client_created": False}
    monkeypatch.setattr(genai, "Client", lambda **_kwargs: seen.update(client_created=True))
    monkeypatch.setenv("GEMINI_API_KEY", "test-secret")
    with pytest.raises(ConfigError, match="confirm Gemini 3.6 Flash is listed"):
        gemini_free_tier_connectivity_probe(
            confirm_project_free_tier=True, confirm_key_association=True,
            model="gemini-3.6-flash",
        )
    assert seen["client_created"] is False
