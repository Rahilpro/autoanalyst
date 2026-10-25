import json

from eval.hallucination_eval import DATASET, binary_counts, evaluate


def test_binary_metrics_counts_and_rates():
    counts = binary_counts([True, True, False, False], [True, False, True, False])
    assert counts == {"tp": 1, "fp": 1, "tn": 1, "fn": 1}
    report = evaluate(json.loads(DATASET.read_text())["cases"])
    assert report["numeric"]["precision"] == 1.0
    assert report["numeric"]["recall"] == 2 / 3
    assert report["numeric"]["f1"] == 0.8
    assert report["numeric"]["false_alarm_rate"] == 0.0
    assert report["semantic"]["precision"] == 1.0
    assert report["semantic"]["recall"] == 1.0


def test_labeled_cases_keep_uncertain_separate_from_contradicted():
    report = evaluate(json.loads(DATASET.read_text())["cases"])
    results = {r["id"]: r for r in report["results"]}

    assert results["wrong_entity"]["predicted_numeric"] == "supported"
    assert results["wrong_entity"]["predicted_semantic"] == "contradicted"
    assert results["yearlike_fabrication"]["predicted_numeric"] == "ignored"
    assert results["ambiguous_fact_label"]["predicted_semantic"] == "uncertain"
    assert results["unsupported_causation"]["predicted_semantic"] == "uncertain"
    assert report["semantic"]["uncertain_predictions"] == 6
    assert report["combined_unsupported_claim_detection_rate"] == 0.8


def test_dataset_covers_required_error_types():
    cases = json.loads(DATASET.read_text())["cases"]
    categories = {case["category"] for case in cases}
    assert categories == {
        "correct numerical claim", "fabricated numerical value", "fabricated year-like numerical value", "opposite-sign error",
        "incorrect entity attribution", "reversed higher/lower comparison", "correct comparison",
        "invalid citation", "missing citation", "ambiguous claim label", "ambiguous paraphrase",
        "unsupported causal statement",
    }
