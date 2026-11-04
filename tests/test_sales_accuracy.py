import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest
from eval.sales_accuracy import (
    build_sales_ground_truth,
    evaluate_atomic_report_claims,
    evaluate_report_claims,
    evaluate_run_report,
)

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


def test_mixed_claim_fixture_counts_correct_wrong_uncheckable_and_review_separately():
    truth = json.loads((Path(__file__).parents[1] / "eval" / "ground_truth" /
                        "sales-seed0-v1.json").read_text())
    categories = truth["metrics"]["category_performance"]["value"]
    ordered = sorted(categories, key=lambda name: categories[name]["revenue"])
    low, high = ordered[0], ordered[-1]
    february_change = truth["metrics"]["monthly_revenue_change_pct"]["value"]["2023-02"]
    claims = [
        {"section": "summary", "text": f"Total revenue was ${truth['metrics']['total_revenue']['value']:,.2f}."},
        {"section": "summary", "text": "Total revenue was $1.00."},
        {"section": "findings", "text": f"{high} revenue was higher than {low} revenue."},
        {"section": "findings", "text": f"Revenue change in 2023-02 was {february_change + 100:.4f}%."},
        {"section": "summary", "text": "Revenue per employee was 17 dollars."},
        {"section": "caveats", "text": "Discounts caused revenue growth."},
    ]

    result = evaluate_report_claims(claims, truth)

    assert [row["classification"] for row in result["claims"]] == [
        "correct", "incorrect", "correct_comparison", "incorrect", "uncheckable", "requires_manual_review",
    ]
    assert (result["correct_claims"], result["incorrect_claims"]) == (2, 2)
    assert result["uncheckable_claims"] == result["manual_review_claims"] == 1
    assert result["claim_coverage"] == pytest.approx(4 / 6)
    assert result["numeric_accuracy_checked"] == pytest.approx(1 / 3)
    assert result["numeric_claims_evaluated"] == 3


def test_claim_scoring_is_invariant_to_internal_fact_ledger_contents(tmp_path):
    truth = json.loads((Path(__file__).parents[1] / "eval" / "ground_truth" /
                        "sales-seed0-v1.json").read_text())
    revenue = truth["metrics"]["total_revenue"]["value"]
    narrative = {"summary": f"Total revenue was ${revenue:,.2f}.", "findings": [], "caveats": [], "next_steps": []}
    common = {"provider": "mock", "narrative": narrative, "verification": {"score": 1.0}, "steps": []}
    with_facts = tmp_path / "with-facts.json"
    without_facts = tmp_path / "without-facts.json"
    with_facts.write_text(json.dumps({**common, "facts": [{"value": -1_000_000}]}))
    without_facts.write_text(json.dumps({**common, "facts": [{"value": revenue}]}))

    first = evaluate_run_report(with_facts, execution_class="mock_integration")
    second = evaluate_run_report(without_facts, execution_class="mock_integration")

    assert first["claims"] == second["claims"]
    assert first["numeric_accuracy_checked"] is second["numeric_accuracy_checked"] is None
    assert first["real_model_accuracy_status"] == second["real_model_accuracy_status"] == "not_measured_mock"


def test_atomic_evaluator_does_not_match_west_inside_lowest_and_checks_period_values():
    truth = build_sales_ground_truth(FROZEN / "sales.csv")
    result = evaluate_atomic_report_claims([{
        "section": "finding",
        "text": "The lowest_revenue_month was 2023-02, where monthly_revenue [2023-02] was 12,078.2.",
    }], truth)

    assert [claim["classification"] for claim in result["claims"]] == ["correct", "correct"]
    assert [(claim["metric"], claim["entity"], claim["expected_value"]) for claim in result["claims"]] == [
        ("lowest_revenue_month", None, "2023-02"),
        ("monthly_revenue", "2023-02", 12078.2),
    ]
    assert result["numeric_accuracy_checked"] == 1.0


def test_missing_discount_percent_is_compared_with_percent_not_row_count():
    truth = build_sales_ground_truth(FROZEN / "sales.csv")
    result = evaluate_atomic_report_claims([
        {"section": "caveats", "text": "Missing percent in 'discount_pct' is 8.13."},
        {"section": "next_steps", "text": "Address missing discount percentage data affecting 8.13% of records."},
    ], truth)

    assert [claim["classification"] for claim in result["claims"]] == ["correct", "correct"]
    assert all(claim["metric"] == "missing_discount_pct" for claim in result["claims"])
    assert all(claim["expected_value"] == pytest.approx(244 / 3000 * 100) for claim in result["claims"])
    assert all(claim["tolerance"] == pytest.approx(0.01) for claim in result["claims"])


def test_atomic_evaluator_splits_compound_category_metrics_and_uses_explicit_tolerance():
    truth = build_sales_ground_truth(FROZEN / "sales.csv")
    result = evaluate_atomic_report_claims([{
        "section": "finding",
        "text": "category_revenue_share [Electronics] was 26.27 with category_avg_order_value [Electronics] was 163.99.",
    }], truth)

    assert result["total_claims"] == result["evaluated_claims"] == result["correct_claims"] == 2
    assert [claim["metric"] for claim in result["claims"]] == [
        "category_revenue_share", "category_avg_order_value",
    ]
    assert [claim["expected_value"] for claim in result["claims"]] == [26.27, 163.99]
    assert [claim["tolerance"] for claim in result["claims"]] == pytest.approx([0.02627, 0.16399])


def test_independent_extensions_recompute_pricing_top5_and_iqr_from_frozen_csv():
    truth = build_sales_ground_truth(FROZEN / "sales.csv")
    pricing = truth["metrics"]["pricing_consistency"]
    high_value = truth["metrics"]["high_value_orders"]
    iqr = truth["metrics"]["iqr_outlier_count"]

    assert pricing["value"]["exact_match_orders"] == 20
    assert pricing["value"]["large_discrepancy_orders"] == 2936
    assert pricing["value"]["mean_revenue_difference"] == 50.6684
    assert pricing["value"]["max_positive_diff"] == 4139.69
    assert pricing["value"]["max_negative_diff"] == -23.67
    assert "discount_pct missing values treated as zero" in pricing["methodology"]
    generator = truth["metrics"]["generator_revenue_reconciliation"]
    assert generator["value"] == {"exact_match_orders": 2975, "large_difference_orders": 25}
    assert high_value["value"]["count"] == 150
    assert high_value["value"]["region_counts"]["West"] == 86
    assert high_value["value"]["revenue_share_pct"] == 21.95
    assert iqr["value"] == {"revenue": 127, "unit_price": 102}


def test_atomic_counts_are_exact_and_human_review_text_keeps_checkable_atoms():
    truth = build_sales_ground_truth(FROZEN / "sales.csv")
    result = evaluate_atomic_report_claims([
        {"text": "top_orders_by_region [West] was 86, and top_5pct_order_count was 150."},
        {"text": "top_5pct_order_count was 151."},
        {"text": "Investigate factors enabling the West region to capture 86 of the 150 top 5% high-value orders."},
        {"text": "The dataset contains 127 IQR outliers in revenue and 102 IQR outliers in unit price."},
    ], truth)

    assert [row["classification"] for row in result["claims"][:2]] == ["correct", "correct"]
    assert [row["tolerance"] for row in result["claims"][:2]] == [0, 0]
    assert result["claims"][2]["classification"] == "incorrect"
    assert result["claims"][2]["tolerance"] == 0
    assert [row["classification"] for row in result["claims"][3:5]] == ["correct", "correct"]
    assert result["claims"][5]["classification"] == "requires_manual_review"
    assert [row["classification"] for row in result["claims"][6:8]] == ["correct", "correct"]


def test_model_defined_pricing_rule_is_reproduced_but_not_scored_as_independent_accuracy():
    truth = build_sales_ground_truth(FROZEN / "sales.csv")
    result = evaluate_atomic_report_claims([
        {"text": "large_discrepancy_orders was 2,936."},
    ], truth)

    claim = result["claims"][0]
    assert claim["expected_value"] == 2936
    assert claim["conditional_calculation_matches"] is True
    assert claim["classification"] == "uncheckable"
    assert "differs from the frozen dataset generator" in claim["reason"]
    assert truth["metrics"]["generator_revenue_reconciliation"]["value"]["large_difference_orders"] == 25


def test_second_highest_month_comparison_is_checked_separately_from_month_values():
    truth = build_sales_ground_truth(FROZEN / "sales.csv")
    result = evaluate_atomic_report_claims([{
        "text": "highest_revenue_month was 2024-10, followed by monthly_revenue [2024-12] was 27,095.86."
    }], truth)
    ranked_month = next(claim for claim in result["claims"]
                        if claim["metric"] == "second_highest_revenue_month")
    assert ranked_month["expected_value"] == "2024-12"
    assert ranked_month["classification"] == "correct"
