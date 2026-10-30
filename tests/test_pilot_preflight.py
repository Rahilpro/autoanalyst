import json
import threading

import pytest
from eval.run_eval import main, validate_pilot_manifest

from autoanalyst.config import Settings
from autoanalyst.llm import BaseLLM, BudgetExceededError, ExperimentBudget, LLMResponse, estimate_cost


def test_openai_pilot_model_has_a_verified_local_price():
    assert estimate_cost("gpt-5.6-terra", 20_000, 8_000) == pytest.approx(0.136)


def test_budget_reservations_count_failures_and_survive_reload(tmp_path):
    path = tmp_path / "budget.json"
    budget = ExperimentBudget(path, budget_usd=0.7, max_api_attempts=2)
    first = budget.reserve("gpt-5.6-terra", "plan", 20_000, 18_000)
    budget.fail(first)

    reopened = ExperimentBudget(path, budget_usd=0.7, max_api_attempts=2)
    second = reopened.reserve("gpt-5.6-terra", "narrate", 20_000, 18_000)
    reopened.settle(second, input_tokens=1_000, output_tokens=1_000)
    assert reopened.snapshot()["api_attempts"] == 2
    assert reopened.snapshot()["estimated_spend_usd"] == pytest.approx(0.27)
    with pytest.raises(BudgetExceededError, match="attempt limit"):
        reopened.reserve("gpt-5.6-terra", "repair", 20_000, 18_000)


def test_budget_rejects_insufficient_funds_unknown_model_and_changed_budget(tmp_path):
    path = tmp_path / "budget.json"
    budget = ExperimentBudget(path, budget_usd=0.25, max_api_attempts=10)
    with pytest.raises(BudgetExceededError, match="remaining experiment budget"):
        budget.reserve("gpt-5.6-terra", "plan", 20_000, 18_000)
    with pytest.raises(Exception, match="cost estimate"):
        budget.reserve("not-priced", "plan", 1, 1)
    with pytest.raises(ValueError, match="do not match"):
        ExperimentBudget(path, budget_usd=1.0, max_api_attempts=10)


def test_budget_rejects_nonfinite_limits_and_invalid_token_bounds(tmp_path):
    with pytest.raises(ValueError, match="finite"):
        ExperimentBudget(tmp_path / "infinite.json", budget_usd=float("inf"), max_api_attempts=1)
    budget = ExperimentBudget(tmp_path / "valid.json", budget_usd=1.0, max_api_attempts=1)
    with pytest.raises(ValueError, match="token bounds"):
        budget.reserve("gpt-5.6-terra", "plan", -1, 1)


def test_budget_serializes_concurrent_reservations(tmp_path):
    budget = ExperimentBudget(tmp_path / "budget.json", budget_usd=0.3, max_api_attempts=10)
    outcomes = []

    def reserve():
        try:
            budget.reserve("gpt-5.6-terra", "plan", 20_000, 18_000)
            outcomes.append("reserved")
        except BudgetExceededError:
            outcomes.append("blocked")

    threads = [threading.Thread(target=reserve) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["blocked", "reserved"]


def test_continuation_copies_persisted_budget_without_mutating_history(tmp_path):
    source = ExperimentBudget(tmp_path / "first" / "budget.json", budget_usd=1.0, max_api_attempts=10)
    source.reserve("gpt-5.6-terra", "plan", 1_000, 1_000)
    target_path = tmp_path / "next" / "budget.json"
    source.copy_to(target_path)

    continued = ExperimentBudget(target_path, budget_usd=1.0, max_api_attempts=10)
    assert continued.snapshot()["api_attempts"] == 1
    assert source.snapshot()["api_attempts"] == 1
    assert continued.snapshot()["estimated_spend_usd"] == pytest.approx(0.014)
    assert continued.snapshot()["attempts"][0]["status"] == "reserved"


def test_base_llm_counts_retries_as_separate_budgeted_api_attempts(tmp_path, monkeypatch):
    path = tmp_path / "budget.json"
    settings = Settings(provider="openai", model="gpt-5.6-terra", experiment_budget_path=path,
                        experiment_budget_usd=0.6, experiment_max_api_attempts=2)

    class RetryOnce(BaseLLM):
        name = "openai"

        def __init__(self):
            super().__init__("gpt-5.6-terra", settings, use_cache=False)
            self.calls = 0

        def _call(self, system, user, max_tokens, temperature):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("rate limit")
            return LLMResponse("ok", input_tokens=1_000, output_tokens=1_000)

    monkeypatch.setattr("autoanalyst.llm.time.sleep", lambda _seconds: None)
    llm = RetryOnce()
    llm.complete("system", "user", stage="plan", max_tokens=6_000)
    assert llm.calls == 2
    state = ExperimentBudget(path, budget_usd=0.6, max_api_attempts=2).snapshot()
    assert state["api_attempts"] == 2


def test_pilot_manifest_matches_frozen_input_prices_and_one_run_each():
    from datetime import date
    from pathlib import Path

    source = json.loads(Path("eval/pilots/week6-3a-sales.json").read_text(encoding="utf-8"))
    recorded_date = date.fromisoformat(source["models"][0]["pricing_verified_at"])
    pilot = validate_pilot_manifest("eval/pilots/week6-3a-sales.json", pricing_as_of=recorded_date)
    assert pilot["executed"] is False
    assert pilot["repeat_count_per_model"] == 1
    assert pilot["concurrency"] == 1
    assert {item["provider"] for item in pilot["models"]} == {"openai", "gemini"}
    assert all(item["pricing_verified_at"] == recorded_date.isoformat() for item in pilot["models"])


def test_pilot_manifest_rejects_changed_frozen_hash(tmp_path):
    from pathlib import Path

    source = Path("eval/pilots/week6-3a-sales.json")
    data = json.loads(source.read_text())
    data["dataset"]["sha256"] = "0" * 64
    bad = tmp_path / "pilot.json"
    bad.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="SHA-256"):
        validate_pilot_manifest(bad)


def test_pilot_manifest_rejects_stale_pricing_snapshot(tmp_path):
    from datetime import date, timedelta
    from pathlib import Path

    data = json.loads(Path("eval/pilots/week6-3a-sales.json").read_text())
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    data["models"][0]["pricing_verified_at"] = yesterday
    bad = tmp_path / "stale.json"
    bad.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="pricing verification date is not current"):
        validate_pilot_manifest(bad)


def test_historical_pricing_validation_does_not_relax_operational_freshness(tmp_path):
    from datetime import date, timedelta
    from pathlib import Path

    data = json.loads(Path("eval/pilots/week6-3a-sales.json").read_text())
    old_date = (date.today() - timedelta(days=1)).isoformat()
    for candidate in data["models"]:
        candidate["pricing_verified_at"] = old_date
    historical = tmp_path / "historical.json"
    historical.write_text(json.dumps(data))

    # Historical integrity can be checked against its documented snapshot date.
    assert validate_pilot_manifest(historical, pricing_as_of=date.fromisoformat(old_date))
    # The normal operational path still requires verification today.
    with pytest.raises(ValueError, match="pricing verification date is not current"):
        validate_pilot_manifest(historical)


def test_real_evaluation_requires_explicit_budget_and_blocks_deprecated_default(tmp_path):
    with pytest.raises(SystemExit, match="explicit positive --budget-usd"):
        main(["--datasets", "sales", "--providers", "openai", "--models", "gpt-5.6-terra",
              "--out", str(tmp_path)])
    with pytest.raises(SystemExit, match="deprecated model gpt-5-mini is blocked"):
        main(["--datasets", "sales", "--providers", "openai", "--budget-usd", "10",
              "--out", str(tmp_path)])
