"""Offline, labeled evaluation of numeric and semantic claim verification.

Run with ``python -m eval.hallucination_eval``. Uncertain semantic judgments are
reported separately as abstentions and are never relabeled as hallucinations.
"""

from __future__ import annotations

import json
from pathlib import Path

from autoanalyst.facts import FactLedger
from autoanalyst.verifier import verify_narrative

DATASET = Path(__file__).with_name("hallucination_cases.json")


def binary_counts(gold_positive: list[bool], predicted_positive: list[bool]) -> dict[str, int]:
    if len(gold_positive) != len(predicted_positive):
        raise ValueError("gold and prediction lists must have equal length")
    tp = sum(g and p for g, p in zip(gold_positive, predicted_positive, strict=True))
    fp = sum(not g and p for g, p in zip(gold_positive, predicted_positive, strict=True))
    tn = sum(not g and not p for g, p in zip(gold_positive, predicted_positive, strict=True))
    fn = sum(g and not p for g, p in zip(gold_positive, predicted_positive, strict=True))
    return {"tp": tp, "fp": fp, "tn": tn, "fn": fn}


def _binary_metrics(counts: dict[str, int]) -> dict[str, float | int | None]:
    tp, fp, tn, fn = (counts[k] for k in ("tp", "fp", "tn", "fn"))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and precision + recall else None)
    far = fp / (fp + tn) if fp + tn else None
    return {**counts, "precision": precision, "recall": recall, "f1": f1, "false_alarm_rate": far}


def classify_case(case: dict) -> dict:
    ledger = FactLedger.from_list(case["facts"])
    narrative = {"summary": "", "findings": [{"text": case["text"], "fact_ids": case["fact_ids"]}],
                 "caveats": [], "next_steps": []}
    report = verify_narrative(narrative, ledger)
    numeric_checks = report.checks
    checked_numeric = [c for c in numeric_checks if c.status != "ignored"]
    numeric_prediction = (
        "unsupported" if any(c.status == "unsupported" for c in checked_numeric)
        else "supported" if checked_numeric
        else "ignored" if numeric_checks else "not_applicable"
    )
    semantic_prediction = report.semantic_checks[0].status if report.semantic_checks else "not_checked"
    return {
        "id": case["id"],
        "category": case["category"],
        "expected_numeric": case["numeric_truth"],
        "predicted_numeric": numeric_prediction,
        "expected_semantic": case["semantic_truth"],
        "predicted_semantic": semantic_prediction,
        "bad_refs": report.bad_refs,
    }


def evaluate(cases: list[dict]) -> dict:
    results = [classify_case(case) for case in cases]
    numeric_rows = [r for r in results if r["expected_numeric"] != "not_applicable"]
    numeric_counts = binary_counts(
        [r["expected_numeric"] == "unsupported" for r in numeric_rows],
        [r["predicted_numeric"] == "unsupported" for r in numeric_rows],
    )

    # Uncertain ground truth is outside the contradiction detector's binary task.
    semantic_rows = [r for r in results if r["expected_semantic"] != "uncertain"]
    semantic_tp = sum(r["expected_semantic"] == "contradicted" and r["predicted_semantic"] == "contradicted"
                      for r in semantic_rows)
    semantic_fp = sum(r["expected_semantic"] == "supported" and r["predicted_semantic"] == "contradicted"
                      for r in semantic_rows)
    semantic_tn = sum(r["expected_semantic"] == "supported" and r["predicted_semantic"] == "supported"
                      for r in semantic_rows)
    semantic_fn = sum(r["expected_semantic"] == "contradicted" and r["predicted_semantic"] != "contradicted"
                      for r in semantic_rows)
    semantic_counts = {"tp": semantic_tp, "fp": semantic_fp, "tn": semantic_tn, "fn": semantic_fn}

    all_semantic = [r for r in results if r["expected_semantic"] != "not_applicable"]
    predicted_uncertain = sum(r["predicted_semantic"] == "uncertain" for r in all_semantic)
    exact = sum(r["expected_semantic"] == r["predicted_semantic"] for r in all_semantic)
    known_unsupported = [r for r in results if r["expected_numeric"] == "unsupported"
                         or r["expected_semantic"] == "contradicted"]
    detected_unsupported = sum(r["predicted_numeric"] == "unsupported"
                               or r["predicted_semantic"] == "contradicted" for r in known_unsupported)
    return {
        "case_count": len(results),
        "numeric": {"case_count": len(numeric_rows), **_binary_metrics(numeric_counts),
                    "unsupported_claim_detection_rate": (numeric_counts["tp"] / (numeric_counts["tp"] + numeric_counts["fn"])
                                                          if numeric_counts["tp"] + numeric_counts["fn"] else None)},
        "semantic": {"decisive_ground_truth_cases": len(semantic_rows), **_binary_metrics(semantic_counts),
                     "three_way_exact_accuracy": exact / len(all_semantic) if all_semantic else None,
                     "uncertain_predictions": predicted_uncertain,
                     "abstention_rate": predicted_uncertain / len(all_semantic) if all_semantic else None,
                     "uncertain_ground_truth_cases_excluded_from_binary_metrics": sum(
                         r["expected_semantic"] == "uncertain" for r in results)},
        "combined_known_unsupported_cases": len(known_unsupported),
        "combined_unsupported_claim_detection_rate": (detected_unsupported / len(known_unsupported)
                                                       if known_unsupported else None),
        "results": results,
        "metric_notes": [
            "Numeric supported includes grounded and weak matches; it evaluates numeric value/sign only, not attribution or citation quality.",
            "Semantic binary positives are contradicted; supported is negative. Uncertain ground-truth cases are excluded from binary metrics.",
            "A predicted uncertain result on a known contradiction counts as a false negative. On a supported case it is an abstention, excluded from FP/TN and visible in the abstention rate.",
            "Combined unsupported detection counts each case once when numeric truth is unsupported or semantic truth is contradicted; uncertain is not positive.",
        ],
    }


def main() -> int:
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    print(json.dumps(evaluate(dataset["cases"]), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
