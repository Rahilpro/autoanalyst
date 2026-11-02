import hashlib
import json
from pathlib import Path

import pandas as pd
from eval.sales_accuracy import build_sales_ground_truth, evaluate_report_claims, evaluate_run_report

FROZEN = Path(__file__).parents[1] / "eval" / "frozen" / "seed0-v1"


def test_sales_ground_truth_is_reproducible_and_independently_calculated(tmp_path):
    source = FROZEN / "sales.csv"
    first = build_sales_ground_truth(source)
    second = build_sales_ground_truth(source)
    frame = pd.read_csv(source)
    assert first == second
    assert first["dataset_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert first["row_count"] == len(frame)
    assert first["metrics"]["total_revenue"]["value"] == round(float(frame["revenue"].sum()), 2)
    assert first["metrics"]["transaction_count"]["value"] == int(frame["order_id"].nunique())
    assert first["metrics"]["average_order_value"]["value"] == round(
        float(frame["revenue"].sum() / frame["order_id"].nunique()), 2)
    path = tmp_path / "ground_truth.json"
    path.write_text(json.dumps(first, sort_keys=True, indent=2) + "\n")
    assert json.loads(path.read_text()) == first


def test_claim_evaluator_keeps_uncheckable_and_contradictions_in_denominator():
    truth = build_sales_ground_truth(FROZEN / "sales.csv")
    total = truth["metrics"]["total_revenue"]["value"]
    result = evaluate_report_claims([
        {"section": "summary", "text": f"Total revenue was ${total:,.2f}."},
        {"section": "findings", "text": "Total revenue was $1.00."},
        {"section": "caveats", "text": "Revenue was caused by the discount policy."},
        {"section": "next_steps", "text": "The dashboard looks useful."},
    ], truth)
    assert result["total_claims"] == 4
    assert result["correct_claims"] == 1
    assert result["incorrect_claims"] == 1
    assert result["uncheckable_claims"] == 1
    assert result["manual_review_claims"] == 1
    assert result["numeric_accuracy_checked"] == 0.5
    assert result["claim_coverage"] == 0.5
    assert result["claims"][2]["classification"] == "requires_manual_review"


def test_category_comparisons_are_checked_against_independent_group_totals():
    truth = build_sales_ground_truth(FROZEN / "sales.csv")
    categories = truth["metrics"]["category_performance"]["value"]
    ordered = sorted(categories, key=lambda name: categories[name]["revenue"])
    low, high = ordered[0], ordered[-1]
    result = evaluate_report_claims([
        {"text": f"{high} revenue was higher than {low} revenue."},
        {"text": f"{low} revenue was higher than {high} revenue."},
    ], truth)
    assert [claim["classification"] for claim in result["claims"]] == [
        "correct_comparison", "contradictory_comparison"]
    assert result["incorrect_claims"] == 1
    assert result["claim_coverage"] == 1.0


def test_monthly_percentage_claim_uses_frozen_month_reference():
    truth = build_sales_ground_truth(FROZEN / "sales.csv")
    expected = truth["metrics"]["monthly_revenue_change_pct"]["value"]["2023-02"]
    result = evaluate_report_claims([
        {"text": f"Revenue change in 2023-02 was {expected:.4f}%."},
        {"text": "Revenue change in 2023-02 was 999%."},
    ], truth)
    assert [claim["classification"] for claim in result["claims"]] == ["correct", "incorrect"]
    assert result["numeric_accuracy_checked"] == 0.5


def test_report_evaluator_separates_grounding_semantics_and_step_success(tmp_path):
    truth = build_sales_ground_truth(FROZEN / "sales.csv")
    report = {
        "provider": "gemini", "model": "gemini-3.6-flash",
        "narrative": {"summary": "Observed revenue increased.",
                      "findings": [{"text": "Sales increased in the latest month.", "fact_ids": ["F001"]}],
                      "caveats": ["This does not establish causation."], "next_steps": []},
        "verification": {"score": 1.0, "semantic_checks": [{"status": "supported"}, {"status": "uncertain"}]},
        "steps": [{"ok": True}, {"ok": False}],
    }
    path = tmp_path / "run.json"
    path.write_text(json.dumps(report))
    result = evaluate_run_report(path, truth, execution_class="real_model")
    assert result["internal_numeric_grounding_score"] == 1.0
    assert result["semantic_consistency"] == {"supported": 1, "contradicted": 0, "uncertain": 1}
    assert result["execution_step_success_rate"] == 0.5
    assert result["real_model_accuracy_status"] == "measured_from_report_claims"


def test_mock_or_unclassified_report_is_never_counted_as_real_accuracy(tmp_path):
    truth = build_sales_ground_truth(FROZEN / "sales.csv")
    report = {"provider": "gemini", "narrative": {"summary": "Total revenue was $1.00.", "findings": []},
              "verification": {"score": 1.0}, "steps": []}
    path = tmp_path / "mock-backed-run.json"
    path.write_text(json.dumps(report))
    unclassified = evaluate_run_report(path, truth)
    mocked = evaluate_run_report(path, truth, execution_class="mock_integration")
    assert unclassified["real_model_accuracy_status"] == "not_measured_execution_class_unverified"
    assert mocked["real_model_accuracy_status"] == "not_measured_mock"
    assert unclassified["numeric_accuracy_checked"] is None
    assert mocked["numeric_accuracy_checked"] is None
