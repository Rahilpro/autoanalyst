"""Independent, deterministic accuracy reference and conservative report-claim evaluator."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import pandas as pd

FROZEN_ROOT = Path(__file__).with_name("frozen") / "seed0-v1"
GROUND_TRUTH_PATH = Path(__file__).with_name("ground_truth") / "sales-seed0-v1.json"
ABS_TOLERANCE = 0.01
REL_TOLERANCE = 0.001
NUMBER_RE = re.compile(r"(?<![\w])\$?(-?\d[\d,]*(?:\.\d+)?)(%?)")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")
CAUSAL_RE = re.compile(r"\b(caus(?:e|es|ed|al)|because|therefore|led to|result(?:s|ed) in|impact(?:s|ed)?|driv(?:e|es|en))\b", re.I)
COMPARISON_RE = re.compile(r"\b(higher|lower|greater|less|more|fewer|exceeded|outperformed)\b", re.I)


def _metric(value, *, unit, definition, filters=None, grouping_keys=None, methodology):
    return {"value": value, "unit": unit, "definition": definition,
            "filters": filters or {}, "grouping_keys": grouping_keys or [], "methodology": methodology}


def build_sales_ground_truth(dataset_path: str | Path | None = None) -> dict:
    """Compute sales references from the frozen CSV only; does not consult AutoAnalyst facts."""
    source = Path(dataset_path) if dataset_path is not None else FROZEN_ROOT / "sales.csv"
    manifest = json.loads((FROZEN_ROOT / "manifest.json").read_text(encoding="utf-8"))
    expected = manifest["datasets"]["sales"]
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if digest != expected["sha256"]:
        raise ValueError("sales accuracy reference requires the unchanged frozen seed-0 CSV")
    frame = pd.read_csv(source)
    required = {"order_id", "order_date", "region", "product_category", "revenue", "units", "unit_price",
                "discount_pct"}
    if not required.issubset(frame.columns):
        raise ValueError("frozen sales schema is incomplete")
    dates = pd.to_datetime(frame["order_date"], errors="raise")
    work = frame.assign(month=dates.dt.to_period("M").astype(str))
    orders = int(work["order_id"].nunique())

    def groups(column: str) -> dict:
        grouped = work.groupby(column, sort=True, dropna=False)
        return {
            str(key): {
                "revenue": round(float(part["revenue"].sum()), 2),
                "transaction_count": int(part["order_id"].nunique()),
                "average_order_value": round(float(part["revenue"].sum() / part["order_id"].nunique()), 2),
                "units": int(part["units"].sum()),
            }
            for key, part in grouped
        }

    monthly_revenue = work.groupby("month", sort=True)["revenue"].sum()
    monthly_values = {str(key): round(float(value), 2) for key, value in monthly_revenue.items()}
    monthly_change = {}
    prior = None
    for month, value in monthly_revenue.items():
        monthly_change[str(month)] = (None if prior is None else
                                      round(float((value - prior) / prior * 100), 4))
        prior = value
    metrics = {
        "total_revenue": _metric(round(float(work["revenue"].sum()), 2), unit="USD",
                                  definition="Sum of the revenue column across all rows.", methodology="pandas sum(revenue), rounded to cents"),
        "transaction_count": _metric(orders, unit="orders",
                                     definition="Count of distinct order_id values.", methodology="pandas nunique(order_id)"),
        "average_order_value": _metric(round(float(work["revenue"].sum() / orders), 2), unit="USD/order",
                                        definition="Total row revenue divided by distinct order count.",
                                        methodology="sum(revenue) / nunique(order_id), rounded to cents"),
        "total_units": _metric(int(work["units"].sum()), unit="units",
                               definition="Sum of units across all rows.", methodology="pandas sum(units)"),
        "category_performance": _metric(groups("product_category"), unit="USD, orders, USD/order, units",
                                         definition="Revenue, distinct order count, average order value, and units by product_category.",
                                         grouping_keys=["product_category"], methodology="pandas groupby(product_category, sort=True)"),
        "region_performance": _metric(groups("region"), unit="USD, orders, USD/order, units",
                                      definition="Revenue, distinct order count, average order value, and units by region.",
                                      grouping_keys=["region"], methodology="pandas groupby(region, sort=True)"),
        "monthly_revenue": _metric(monthly_values, unit="USD/month", definition="Revenue sum by calendar month.",
                                   grouping_keys=["order_date month"], methodology="pandas groupby(month).sum(), rounded to cents"),
        "monthly_revenue_change_pct": _metric(monthly_change, unit="percent",
                                               definition="Month-over-month revenue percentage change; first month has no prior month.",
                                               grouping_keys=["order_date month"],
                                               methodology="(current month revenue - previous month revenue) / previous month revenue * 100, rounded to 4 decimals"),
        "missing_discount_count": _metric(int(work["discount_pct"].isna().sum()), unit="rows",
                                           definition="Rows where discount_pct is missing.", methodology="pandas isna(discount_pct).sum()"),
    }
    return {
        "schema_version": 1, "reference_type": "independent_deterministic_pandas",
        "dataset": "sales", "freeze_id": manifest["freeze_id"], "dataset_sha256": digest,
        "row_count": int(len(work)), "columns": list(frame.columns), "objective": expected["objective"],
        "missing_value_policy": manifest["missing_value_policy"],
        "missing_values": {str(k): int(v) for k, v in frame.isna().sum().items() if int(v)},
        "rounding_tolerance": {"absolute": ABS_TOLERANCE, "relative": REL_TOLERANCE,
                               "policy": "Numeric claim matches when absolute error <= max(absolute tolerance, relative tolerance * abs(reference)); reported money uses cents."},
        "metrics": metrics,
    }


def extract_report_claims(narrative: dict) -> list[dict]:
    claims = []
    for section in ("summary", "findings", "caveats", "next_steps"):
        value = narrative.get(section, [])
        texts = ([value] if isinstance(value, str) else
                 [item.get("text", "") if isinstance(item, dict) else str(item) for item in value]
                 if isinstance(value, list) else [])
        if section == "findings" and isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    headline = str(item.get("headline", "")).strip()
                    if headline and (NUMBER_RE.search(headline) or COMPARISON_RE.search(headline) or
                                     CAUSAL_RE.search(headline)):
                        texts.append(headline)
        for text in texts:
            for sentence in SENTENCE_RE.split(str(text)):
                sentence = sentence.strip()
                if sentence:
                    claims.append({"section": section, "text": sentence})
    return claims


def _target(text: str, truth: dict):
    lower = text.casefold()
    metrics = truth["metrics"]
    if "average order value" in lower or re.search(r"\baov\b", lower):
        return metrics["average_order_value"]["value"]
    if "order" in lower or "transaction" in lower:
        return metrics["transaction_count"]["value"]
    if "unit" in lower:
        return metrics["total_units"]["value"]
    for key in ("category_performance", "region_performance"):
        for entity, values in metrics[key]["value"].items():
            if entity.casefold() in lower:
                return values["revenue"] if any(w in lower for w in ("revenue", "sales", "sold")) else None
    month_match = re.search(r"\b(20\d{2}-\d{2})\b", lower)
    if month_match and "revenue" in lower and any(
            word in lower for word in ("change", "growth", "increased", "decreased", "up", "down")):
        return metrics["monthly_revenue_change_pct"]["value"].get(month_match.group(1))
    if month_match and "revenue" in lower:
        return metrics["monthly_revenue"]["value"].get(month_match.group(1))
    if "missing discount" in lower or "missing discount_pct" in lower:
        return metrics["missing_discount_count"]["value"]
    if re.search(r"\b(total|overall)\b", lower) and any(w in lower for w in ("revenue", "sales")):
        return metrics["total_revenue"]["value"]
    return None


def _comparison(text: str, truth: dict) -> bool | None:
    match = COMPARISON_RE.search(text)
    if not match:
        return None
    lower = text.casefold()
    metric_key = "category_performance" if any(
        entity.casefold() in lower for entity in truth["metrics"]["category_performance"]["value"]
    ) else "region_performance" if any(
        entity.casefold() in lower for entity in truth["metrics"]["region_performance"]["value"]
    ) else None
    if metric_key is None:
        return None
    groups = truth["metrics"][metric_key]["value"]
    entities = [entity for entity in groups if entity.casefold() in lower]
    if len(entities) != 2:
        return None
    left = re.search(re.escape(entities[0]), text, re.I).start()
    right = re.search(re.escape(entities[1]), text, re.I).start()
    value_key = ("units" if "unit" in lower else
                 "transaction_count" if "order" in lower or "transaction" in lower else "revenue")
    lhs = groups[entities[0]][value_key]
    rhs = groups[entities[1]][value_key]
    word = match.group(1).casefold()
    says_higher = word in {"higher", "greater", "more", "exceeded", "outperformed"}
    asserted = lhs > rhs if left < right else rhs > lhs
    return asserted if says_higher else not asserted


def evaluate_report_claims(claims: list[dict], ground_truth: dict) -> dict:
    """Conservatively score direct metric claims; causal/unmapped statements abstain for review."""
    rows = []
    numeric_total = numeric_checked = numeric_correct = 0
    for item in claims:
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        number_text = re.sub(r"\b20\d{2}-\d{2}(?:-\d{2})?\b", "", text)
        numbers = NUMBER_RE.findall(number_text)
        comparison = _comparison(text, ground_truth)
        if CAUSAL_RE.search(text):
            status, reason = "requires_manual_review", "causal language is not established by descriptive reference statistics"
        elif numbers:
            numeric_total += 1
            reference = _target(text, ground_truth) if len(numbers) == 1 else None
            if len(numbers) != 1 or reference is None:
                status, reason = "uncheckable", "no unique reference metric/entity could be mapped"
            else:
                numeric_checked += 1
                observed = float(numbers[0][0].replace(",", ""))
                tolerance = max(ABS_TOLERANCE, REL_TOLERANCE * abs(float(reference)))
                correct = abs(observed - float(reference)) <= tolerance
                numeric_correct += int(correct)
                status, reason = ("correct", "within documented numeric tolerance") if correct else (
                    "incorrect", "outside documented numeric tolerance")
        elif comparison is not None:
            status, reason = ("correct_comparison", "ordering matches independent grouped totals") if comparison else (
                "contradictory_comparison", "asserted ordering conflicts with independent grouped totals")
        else:
            status, reason = "uncheckable", "claim cannot be mapped deterministically to the frozen reference"
        rows.append({"section": item.get("section"), "text": text, "classification": status, "reason": reason})
    total = len(rows)
    correct = sum(row["classification"] in {"correct", "correct_comparison"} for row in rows)
    incorrect = sum(row["classification"] in {"incorrect", "contradictory_comparison"} for row in rows)
    checked = correct + incorrect
    uncheckable = sum(row["classification"] == "uncheckable" for row in rows)
    manual = sum(row["classification"] == "requires_manual_review" for row in rows)
    return {
        "total_claims": total, "evaluated_claims": checked, "correct_claims": correct,
        "incorrect_claims": incorrect, "uncheckable_claims": uncheckable,
        "manual_review_claims": manual, "numeric_claims_total": numeric_total,
        "numeric_claims_evaluated": numeric_checked, "numeric_correct_claims": numeric_correct,
        "numeric_accuracy_checked": numeric_correct / numeric_checked if numeric_checked else None,
        "claim_coverage": checked / total if total else None,
        "contradictory_comparisons": sum(row["classification"] == "contradictory_comparison" for row in rows),
        "claims": rows,
    }


def evaluate_run_report(report_path: str | Path, ground_truth: dict | None = None,
                        execution_class: str | None = None) -> dict:
    """Evaluate a saved AutoAnalyst run manifest; ledger grounding stays a separate field."""
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    truth = ground_truth or build_sales_ground_truth()
    claims = evaluate_report_claims(extract_report_claims(report.get("narrative", {})), truth)
    verification = report.get("verification", {})
    semantic = verification.get("semantic_checks", [])
    semantic_counts = {status: sum(item.get("status") == status for item in semantic)
                       for status in ("supported", "contradicted", "uncertain")}
    steps = report.get("steps", [])
    if execution_class not in {None, "real_model", "mock_integration"}:
        raise ValueError("execution_class must be real_model or mock_integration")
    real_status = ("not_measured_mock" if execution_class == "mock_integration" or
                   str(report.get("provider", "")).startswith("mock") else
                   "measured_from_report_claims" if execution_class == "real_model" else
                   "not_measured_execution_class_unverified")
    if real_status != "measured_from_report_claims":
        claims["numeric_accuracy_checked"] = None
        claims["numeric_claims_evaluated"] = 0
    claims.update({
        "dataset_sha256": truth["dataset_sha256"],
        "internal_numeric_grounding_score": verification.get("score"),
        "internal_numeric_grounding_is_independent_accuracy": False,
        "semantic_consistency": semantic_counts,
        "semantic_contradiction_rate": (semantic_counts["contradicted"] /
                                         (semantic_counts["supported"] + semantic_counts["contradicted"])
                                         if semantic_counts["supported"] + semantic_counts["contradicted"] else None),
        "semantic_uncertainty_rate": (semantic_counts["uncertain"] / len(semantic) if semantic else None),
        "execution_steps_total": len(steps),
        "execution_steps_succeeded": sum(bool(step.get("ok")) for step in steps),
        "execution_step_success_rate": (sum(bool(step.get("ok")) for step in steps) / len(steps) if steps else None),
        "provider": report.get("provider"), "model": report.get("model"),
        "execution_class": execution_class,
        "real_model_accuracy_status": real_status,
    })
    return claims


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-ground-truth", action="store_true")
    parser.add_argument("--ground-truth-out", default=str(GROUND_TRUTH_PATH))
    parser.add_argument("--evaluate-report")
    parser.add_argument("--out")
    parser.add_argument("--execution-class", choices=("real_model", "mock_integration"))
    args = parser.parse_args(argv)
    if args.write_ground_truth:
        target = Path(args.ground_truth_out)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(build_sales_ground_truth(), sort_keys=True, indent=2) + "\n"
        with target.open("x", encoding="utf-8") as handle:
            handle.write(payload)
        print(target)
        return 0
    if args.evaluate_report:
        if not args.execution_class:
            parser.error("--evaluate-report requires --execution-class to keep mock and real-model results separate")
        result = evaluate_run_report(args.evaluate_report, execution_class=args.execution_class)
        payload = json.dumps(result, indent=2, sort_keys=True) + "\n"
        if args.out:
            target = Path(args.out)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8") as handle:
                handle.write(payload)
            print(target)
        else:
            print(payload, end="")
        return 0
    parser.error("choose --write-ground-truth or --evaluate-report")


if __name__ == "__main__":
    raise SystemExit(main())
