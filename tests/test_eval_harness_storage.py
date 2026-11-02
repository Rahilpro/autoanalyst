import hashlib
import json

import pandas as pd
import pytest
from eval.datasets import make_dataset
from eval.run_eval import (
    _write_summary,
    create_experiment_dir,
    estimate_experiment_budget,
    main,
    persist_attempt,
    run_condition,
    run_metrics,
    save_attempt,
    summarise,
)

from autoanalyst import store
from autoanalyst.config import Settings
from autoanalyst.llm import ExperimentBudget
from autoanalyst.pipeline import read_table
from autoanalyst.profiling import clean_dataframe

FROZEN = __import__("pathlib").Path(__file__).parents[1] / "eval" / "frozen" / "seed0-v1"


def test_frozen_inputs_are_hash_addressed_and_references_are_stable():
    manifest = json.loads((FROZEN / "manifest.json").read_text())
    references = json.loads((FROZEN / "references.json").read_text())
    assert manifest["missing_value_policy"] == "blank CSV fields are missing; nonblank category labels are preserved"
    for name in ("sales", "churn", "healthcare"):
        path = FROZEN / f"{name}.csv"
        data = path.read_bytes()
        assert hashlib.sha256(data).hexdigest() == manifest["datasets"][name]["sha256"]
        generated, insights = make_dataset(name, seed=0)
        assert data == generated.to_csv(index=False, lineterminator="\n").encode()
        assert manifest["datasets"][name]["rows"] == len(generated)
        assert len(references["datasets"][name]["insights"]) == len(insights)
    churn = pd.read_csv(FROZEN / "churn.csv", keep_default_na=False, na_values=[""])
    assert (churn["internet_service"] == "None").sum() == 512
    assert references["datasets"]["sales"]["insights"][1]["value"] == 8.13
    cleaned, _ = clean_dataframe(read_table(FROZEN / "churn.csv"))
    assert (cleaned["internet_service"] == "None").sum() == 512
    assert cleaned["internet_service"].isna().sum() == 0
    assert cleaned["total_charges"].isna().sum() == 40


def test_experiment_directory_is_unique_and_preserves_historical_files(tmp_path):
    (tmp_path / "results.csv").write_text("historical")
    out = create_experiment_dir(tmp_path, "exp-001")
    assert out == tmp_path / "exp-001"
    assert (tmp_path / "results.csv").read_text() == "historical"
    with pytest.raises(FileExistsError):
        create_experiment_dir(tmp_path, "exp-001")


def test_attempt_rows_are_saved_incrementally_including_failures(tmp_path):
    out = create_experiment_dir(tmp_path, "exp-002")
    save_attempt(out, {"attempt_id": "a", "status": "completed", "model_id": "mock-analyst-1"})
    save_attempt(out, {"attempt_id": "b", "status": "failed", "failure_type": "RuntimeError"})
    saved = pd.read_csv(out / "results.csv")
    assert saved["attempt_id"].tolist() == ["a", "b"]
    assert saved["status"].tolist() == ["completed", "failed"]


def test_running_attempt_is_updated_after_failure_without_losing_prior_attempt(tmp_path, monkeypatch):
    out = create_experiment_dir(tmp_path, "exp-running")
    persist_attempt(out, {"attempt_id": "prior", "status": "completed"})
    base = Settings(provider="mock", data_dir=tmp_path / "lake", cache_dir=tmp_path / "cache", use_cache=False,
                    experiment_budget_path=out / "budget.json", experiment_budget_usd=1.0,
                    experiment_max_api_attempts=10)

    def fail_pipeline(*args, **kwargs):
        assert "running" in pd.read_csv(out / "results.csv")["status"].tolist()
        raise RuntimeError("quota exhausted; token=secret")

    monkeypatch.setattr("eval.run_eval.run_pipeline", fail_pipeline)

    def record(row):
        persist_attempt(out, row)

    row = run_condition("sales", "openai", "gpt-5-mini", True, 0, 1, base,
                        experiment_id="exp-running", output_dir=out, on_update=record)
    saved = pd.read_csv(out / "results.csv")
    assert saved["attempt_id"].tolist() == ["prior", row["attempt_id"]]
    assert saved["status"].tolist() == ["completed", "failed"]
    assert row["failure_category"] == "quota_exhausted"
    assert "secret" not in (out / "results.csv").read_text()


def test_bounded_failure_persists_503_row_and_reopens_shared_ledger(tmp_path, monkeypatch):
    out = create_experiment_dir(tmp_path, "bounded-s4-503")
    shared_ledger = tmp_path / "project-day-ledger.json"
    budget = ExperimentBudget(
        shared_ledger, budget_usd=10, max_api_attempts=4,
        max_input_tokens=84_096, min_request_interval_s=15,
    )
    plan_id = budget.reserve("gemini-3.6-flash", "plan", 21_024, 18_000)
    budget.settle(plan_id, 1_331, 3_895)
    repair_id = budget.reserve("gemini-3.6-flash", "repair_code", 21_024, 12_000)
    budget.fail(repair_id)

    base = Settings(
        provider="gemini", model="gemini-3.6-flash", cache_dir=tmp_path / "cache",
        data_dir=tmp_path / "unused-lake", use_cache=False, billing_mode="gemini_bounded_free",
        gemini_bounded_pilot_attestation=tmp_path / "attestation.json",
        experiment_budget_path=shared_ledger, experiment_budget_usd=10,
        experiment_max_api_attempts=4, experiment_max_input_tokens=84_096,
    )
    provider_failure = RuntimeError("bounded Gemini pilot stopped after HTTP 503; raw body SECRET_SENTINEL")
    provider_failure.http_status = 503
    provider_failure.provider_request_failed = True

    def fail_pipeline(_source, configured, *, repair, run_id):
        assert repair is True
        store.save_run(configured.db_path, {
            "run_id": run_id, "dataset": "sales.csv", "provider": "gemini",
            "model": "gemini-3.6-flash", "status": "failed",
            "meta": {"failure": {
                "error_type": "RuntimeError", "stage": "execute", "http_status": 503,
                "usage": {"calls": 1, "provider_request_attempts": 2, "usage_status": "incomplete",
                          "usage_complete": False, "unknown_usage_calls": 1,
                          "input_tokens": None, "output_tokens": None,
                          "measured_input_tokens": 1_331, "measured_output_tokens": 3_895,
                          "cost_usd": None, "paid_tier_equivalent_cost_usd": None,
                          "billable_cost_usd": None},
                "stage_timings": {"plan": 0.2, "execute": 3.0},
                "step_failure": {"step_id": "S4", "error_category": "sandbox_execution_failure",
                                 "safe_exception_type": "KeyError", "sandbox_blocked": False,
                                 "repair_attempted": True, "provider_repair_failed": True},
            }},
        })
        raise provider_failure

    monkeypatch.setattr("eval.run_eval.run_pipeline", fail_pipeline)

    def persist(row):
        persist_attempt(out, row)

    row = run_condition(
        "sales", "gemini", "gemini-3.6-flash", True, 0, 0, base,
        experiment_id=out.name, output_dir=out, on_update=persist,
    )

    saved = pd.read_csv(out / "results.csv").iloc[0]
    snapshot = ExperimentBudget(
        shared_ledger, budget_usd=10, max_api_attempts=4,
        max_input_tokens=84_096, min_request_interval_s=15,
    ).snapshot()
    assert row["status"] == saved["status"] == "failed"
    assert row["failure_stage"] == "execute"
    assert row["failure_http_status"] == 503
    assert row["failure_category"] == "provider_unavailable"
    assert json.loads(row["step_failure_diagnostics"])["step_id"] == "S4"
    assert row["usage_status"] == "incomplete" and row["usage_complete"] is False
    assert row["unknown_usage_calls"] == 1
    assert pd.isna(row["input_tokens"]) and pd.isna(row["output_tokens"])
    assert pd.isna(row["cost_usd"]) and pd.isna(row["paid_tier_equivalent_cost_usd"])
    assert row["measured_input_tokens"] == 1_331 and row["measured_output_tokens"] == 3_895
    assert row["budget_api_attempts"] == snapshot["api_attempts"] == 2
    assert row["budget_input_tokens_reserved"] == snapshot["input_tokens_reserved"] == 42_048
    assert row["budget_output_tokens_reserved"] == snapshot["output_tokens_reserved"] == 30_000
    assert row["budget_estimated_spend_usd"] == pytest.approx(snapshot["estimated_spend_usd"])
    stored_run = store.get_run(out / "runs" / row["run_id"] / "lake" / "autoanalyst.db", row["run_id"])
    assert stored_run["tokens_in"] is None and stored_run["tokens_out"] is None
    assert [attempt["status"] for attempt in snapshot["attempts"]] == [
        "completed_usage_estimate", "failed_usage_unknown",
    ]
    assert "SECRET_SENTINEL" not in (out / "results.csv").read_text()
    _write_summary(out, [row], ["sales"], {})
    markdown = (out / "results.md").read_text()
    assert "incomplete" in markdown and "unknown" in markdown
    assert "0.076" in markdown  # conservative reservation is separate from measured cost


def test_mock_pipeline_failure_is_terminal_and_saved_in_experiment(tmp_path, monkeypatch):
    monkeypatch.setattr(Settings, "from_env", classmethod(
        lambda _cls: Settings(provider="mock", data_dir=tmp_path / "lake", cache_dir=tmp_path / "cache",
                              use_cache=False),
    ))

    def fail_pipeline(*_args, **_kwargs):
        raise RuntimeError("synthetic offline failure")

    monkeypatch.setattr("eval.run_eval.run_pipeline", fail_pipeline)
    experiment_id = "offline-mock-failure"
    assert main([
        "--datasets", "sales", "--providers", "mock", "--models", "mock-analyst-1",
        "--repeats", "1", "--no-ablation", "--out", str(tmp_path),
        "--experiment-id", experiment_id,
    ]) == 0
    out = tmp_path / experiment_id
    experiment = json.loads((out / "experiment.json").read_text())
    row = pd.read_csv(out / "results.csv").iloc[0]
    assert experiment["status"] == "stopped_on_failure"
    assert row["status"] == "failed"
    assert row["failure_type"] == "RuntimeError"
    assert "synthetic offline failure" not in (out / "results.csv").read_text()


def test_run_artifact_setup_failure_is_persisted_as_failed(tmp_path):
    out = create_experiment_dir(tmp_path, "exp-setup-failure")
    (out / "runs").write_text("blocks artifact directory")
    base = Settings(provider="mock", data_dir=tmp_path / "lake", cache_dir=tmp_path / "cache", use_cache=False)

    def record(row):
        persist_attempt(out, row)

    row = run_condition("sales", "mock", None, True, 0, 0, base,
                        experiment_id="exp-setup-failure", output_dir=out, on_update=record)
    assert row["status"] == "failed"
    saved = pd.read_csv(out / "results.csv").iloc[0]
    assert saved["status"] == "failed"
    assert saved["failure_type"] in {"FileExistsError", "NotADirectoryError"}
    assert saved["failure_stage"] == "setup"


def test_run_metrics_keep_numeric_and_semantic_results_separate():
    verification = {
        "total": 2, "grounded": 1, "weak": 0, "unsupported": 1, "ignored": 0, "score": 0.5,
        "semantic_checks": [{"status": "contradicted"}, {"status": "uncertain"}, {"status": "supported"}],
    }
    metrics = run_metrics({"raw_verification": verification, "verification": verification,
                           "repairs": 1, "steps": []})
    assert metrics["numeric_unsupported_final"] == 1
    assert metrics["numeric_grounding_score_final"] == 0.5
    assert metrics["semantic_contradicted_final"] == 1
    assert metrics["semantic_uncertain_final"] == 1
    assert metrics["semantic_contradiction_rate_final"] == 0.5
    assert metrics["semantic_uncertainty_rate_final"] == pytest.approx(1 / 3)
    assert metrics["numeric_ground_truth_accuracy"] is None


def test_run_condition_records_identity_settings_tokens_and_failure_safely(monkeypatch, tmp_path):
    base = Settings(provider="mock", data_dir=tmp_path / "lake", cache_dir=tmp_path / "cache", use_cache=False,
                    experiment_budget_path=tmp_path / "out" / "budget.json", experiment_budget_usd=1.0,
                    experiment_max_api_attempts=10)

    def fake_pipeline(path, settings, *, repair, run_id):
        return {
            "run_id": run_id, "model": "mock-analyst-1", "status": "pending_review", "needs_review": True,
            "narrative": {"summary": "The answer is 3000.", "findings": [], "caveats": [], "next_steps": []},
            "raw_verification": {"total": 1, "grounded": 1, "weak": 0, "unsupported": 0, "ignored": 0,
                                 "score": 1, "semantic_checks": []},
            "verification": {"total": 1, "grounded": 1, "weak": 0, "unsupported": 0, "ignored": 0,
                              "score": 1, "semantic_checks": [{"status": "uncertain"}]},
            "steps": [{"ok": True, "attempts": 2}], "repairs": 1,
            "usage": {"input_tokens": 11, "output_tokens": 7, "cost_usd": 0, "calls": 2},
            "stage_timings": {"plan": 0.1, "execute": 0.2, "total": 0.4},
        }

    monkeypatch.setattr("eval.run_eval.run_pipeline", fake_pipeline)
    row = run_condition("sales", "mock", None, True, 0, 0, base, experiment_id="exp", output_dir=tmp_path / "out")
    assert row["model_id"] == "mock-analyst-1" and row["result_class"] == "mock_integration"
    assert (row["input_tokens"], row["output_tokens"]) == (11, 7)
    assert row["needs_review"] and row["semantic_uncertain_final"] == 1
    assert row["dataset_sha256"] == hashlib.sha256((FROZEN / "sales.csv").read_bytes()).hexdigest()
    assert row["max_steps"] == base.max_steps and row["cache_enabled"] is False

    def fail_pipeline(*args, **kwargs):
        raise RuntimeError("OPENAI_API_KEY=secret daily quota exceeded")

    monkeypatch.setattr("eval.run_eval.run_pipeline", fail_pipeline)
    failed = run_condition("sales", "openai", "gpt-5-mini", True, 0, 1, base,
                           experiment_id="exp", output_dir=tmp_path / "out")
    assert failed["status"] == "failed" and failed["failure_type"] == "RuntimeError"
    assert failed["failure_category"] == "quota_exhausted"
    assert "secret" not in json.dumps(failed) and "OPENAI_API_KEY" not in json.dumps(failed)


def test_gemini_36_free_attempt_metadata_and_costs_persist(tmp_path, monkeypatch):
    out = create_experiment_dir(tmp_path, "gemini36-free-run")
    base = Settings(
        provider="gemini", model="gemini-3.6-flash", data_dir=tmp_path / "lake",
        cache_dir=tmp_path / "cache", use_cache=False, billing_mode="gemini_free",
        experiment_budget_path=out / "budget.json", experiment_budget_usd=1,
        experiment_max_api_attempts=4, experiment_max_input_tokens=80_000,
    )

    def fake_pipeline(_path, _settings, *, repair, run_id):
        assert repair is True
        return {
            "run_id": run_id, "model": "gemini-3.6-flash", "status": "pending_review", "needs_review": True,
            "narrative": {"summary": "Computed summary", "findings": [], "caveats": [], "next_steps": []},
            "raw_verification": {"total": 1, "grounded": 1, "weak": 0, "unsupported": 0,
                                 "ignored": 0, "score": 1, "semantic_checks": []},
            "verification": {"total": 1, "grounded": 1, "weak": 0, "unsupported": 0,
                             "ignored": 0, "score": 1,
                             "semantic_checks": [{"status": "uncertain"}]},
            "steps": [{"ok": True, "attempts": 2}], "repairs": 1,
            "usage": {"input_tokens": 8, "output_tokens": 12, "cost_usd": 0.0,
                      "billable_cost_usd": 0.0, "paid_tier_equivalent_cost_usd": 0.000051},
            "stage_timings": {"plan": 0.1, "execute": 0.2, "total": 0.4},
        }

    monkeypatch.setattr("eval.run_eval.run_pipeline", fake_pipeline)
    row = run_condition(
        "sales", "gemini", "gemini-3.6-flash", True, 0, 0, base,
        experiment_id=out.name, output_dir=out, on_update=lambda current: persist_attempt(out, current),
    )
    stored = pd.read_csv(out / "results.csv").iloc[0]
    assert stored["model_id"] == "gemini-3.6-flash"
    assert stored["billing_mode"] == "gemini_free"
    assert stored["status"] == "pending_review" and bool(stored["needs_review"])
    assert stored["input_tokens"] == 8 and stored["output_tokens"] == 12
    assert stored["cost_usd"] == 0 and stored["billable_cost_usd"] == 0
    assert stored["paid_tier_equivalent_cost_usd"] == pytest.approx(0.000051)
    assert stored["numeric_grounding_score_final"] == 1
    assert stored["semantic_uncertain_final"] == 1
    assert stored["code_repair_attempts"] == 1 and stored["narrative_repair_attempts"] == 1
    assert pd.isna(stored["temperature"])  # CSV represents omitted temperature as NaN.
    assert row["attempt_id"] == stored["attempt_id"]


def test_summary_keeps_mock_and_real_model_rows_separate():
    frame = pd.DataFrame([
        {"dataset": "sales", "attempt_id": "a", "provider": "mock", "model_id": "mock-analyst-1", "result_class": "mock_integration",
         "repair": True, "status": "completed", "numbers_checked": 1, "hallucination_rate_raw": 0,
         "hallucination_rate_final": 0, "insight_coverage": 1, "step_success_rate": 1, "needs_review": False,
         "latency_s": 1, "cost_usd": 0, "repair_attempts": 0, "input_tokens": 0, "output_tokens": 0},
        {"dataset": "sales", "attempt_id": "b", "provider": "openai", "model_id": "gpt-5-mini", "result_class": "real_model",
         "repair": True, "status": "completed", "numbers_checked": 1, "hallucination_rate_raw": 0,
         "hallucination_rate_final": 0, "insight_coverage": 1, "step_success_rate": 1, "needs_review": False,
         "latency_s": 1, "cost_usd": 0.01, "repair_attempts": 0, "input_tokens": 1, "output_tokens": 1},
    ])
    summary = summarise(frame)
    assert set(summary["result_class"]) == {"mock_integration", "real_model"}
    assert len(summary) == 2


def test_budget_estimator_uses_explicit_assumptions_and_rejects_unknown_prices():
    budget = estimate_experiment_budget(
        {"openai": "gpt-5-mini", "gemini": "gemini-3.8-flash"}, dataset_count=3, repeats=3,
        repair_conditions=2, input_tokens=20_000, output_tokens=8_000, contingency=0.5,
    )
    assert budget["runs_per_model"] == 18
    assert budget["estimated_total_usd"] == pytest.approx(1.188)
    assert budget["budget_with_contingency_usd"] == pytest.approx(1.782)
    assert len(budget["warnings"]) == 2 and budget["enforced_cap"] is False
    with pytest.raises(ValueError, match="cost estimate"):
        estimate_experiment_budget({"openai": "unknown-model"}, dataset_count=1, repeats=1,
                                   repair_conditions=1, input_tokens=1, output_tokens=1)
