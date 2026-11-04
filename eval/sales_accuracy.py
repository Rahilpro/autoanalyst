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
CAUSAL_RE = re.compile(r"\b(caus(?:e|es|ed|al)|because|therefore|led to|result(?:s|ed) in|impact(?:s|ed)?|driv(?:e|s|er|ers|en))\b", re.I)
COMPARISON_RE = re.compile(r"\b(higher|lower|greater|less|more|fewer|exceeded|outperformed)\b", re.I)
ATOMIC_METRIC_LABELS = (
    "regional_revenue", "regional_avg_order_val", "top_5pct_order_count",
    "top_orders_by_region", "top_5pct_revenue_share_pct", "exact_match_orders",
    "large_discrepancy_orders", "mean_revenue_difference", "max_positive_diff",
    "max_negative_diff", "monthly_revenue", "category_revenue_share",
    "category_avg_order_value", "discount_status_order_count",
    "discount_status_avg_revenue",
)
ATOMIC_METRIC_RE = re.compile(
    rf"(?<![\w])(?P<metric>{'|'.join(sorted(ATOMIC_METRIC_LABELS, key=len, reverse=True))})(?![\w])"
    r"\s*(?:\[(?P<entity>[^\]]+)\])?\s*(?:was|is|=)\s*"
    r"(?P<value>-?\$?\d[\d,]*(?:\.\d+)?%?)", re.I,
)
MONTH_EXTREME_RE = re.compile(
    r"(?P<metric>lowest_revenue_month|highest_revenue_month)\s+(?:was|is)\s+(?P<value>20\d{2}-\d{2})\b", re.I,
)
IQR_OUTLIER_RE = re.compile(r"(?P<value>\d[\d,]*)\s+IQR outliers? in (?P<entity>revenue|unit price)\b", re.I)
FOLLOWED_MONTH_RE = re.compile(r"\bfollowed by monthly_revenue\s+\[(?P<month>20\d{2}-\d{2})\]", re.I)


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
    missing_discount_count = int(work["discount_pct"].isna().sum())
    missing_discount_pct = round(missing_discount_count / len(work) * 100, 6)
    category_revenue = work.groupby("product_category", sort=True)["revenue"].sum()
    category_shares = {str(key): round(float(value / work["revenue"].sum() * 100), 2)
                       for key, value in category_revenue.items()}
    discount_status = work["discount_pct"].map(
        lambda value: "Missing" if pd.isna(value) else "No Discount" if value == 0 else "Discounted"
    )
    discount_frame = work.assign(discount_status=discount_status)
    discount_groups = discount_frame.groupby("discount_status", sort=True)
    discount_counts = {str(key): int(group["order_id"].nunique()) for key, group in discount_groups}
    discount_average_revenue = {str(key): round(float(group["revenue"].mean()), 2)
                                for key, group in discount_groups}
    revenue_95th = float(work["revenue"].quantile(0.95))
    high_value = work.loc[work["revenue"] >= revenue_95th]
    expected_revenue = (work["units"] * work["unit_price"] *
                        (1.0 - work["discount_pct"].fillna(0) / 100.0)).round(2)
    revenue_diff = (work["revenue"] - expected_revenue).round(2)
    generator_months = (dates.dt.year - 2023) * 12 + dates.dt.month - 1
    generator_multiplier = work["region"].map(
        {"North": 1.0, "South": 0.9, "East": 1.05, "West": 1.35}
    ) * (1 + 0.015 * generator_months)
    generator_revenue = (work["units"] * work["unit_price"] * generator_multiplier).round(2)
    generator_diff = (work["revenue"] - generator_revenue).round(2)
    iqr_counts = {}
    for column in ("revenue", "unit_price"):
        q1, q3 = work[column].quantile([0.25, 0.75])
        iqr = q3 - q1
        iqr_counts[column] = int(((work[column] < q1 - 1.5 * iqr) |
                                  (work[column] > q3 + 1.5 * iqr)).sum())
    month_extrema = {"lowest_revenue_month": str(monthly_revenue.idxmin()),
                     "highest_revenue_month": str(monthly_revenue.idxmax())}
    metrics = {
        "record_count": _metric(int(len(work)), unit="rows",
                                 definition="Number of records in the frozen CSV.", methodology="pandas len(frame)"),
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
        "missing_discount_count": _metric(missing_discount_count, unit="rows",
                                           definition="Rows where discount_pct is missing.", methodology="pandas isna(discount_pct).sum()"),
        "missing_discount_pct": _metric(missing_discount_pct, unit="percent",
                                         definition="Share of rows where discount_pct is missing.",
                                         methodology="missing discount_pct rows / total rows * 100, rounded to 6 decimals"),
        "category_revenue_share_pct": _metric(category_shares, unit="percent",
                                               definition="Category revenue as a percent of total row revenue.",
                                               grouping_keys=["product_category"],
                                               methodology="category sum(revenue) / total sum(revenue) * 100, rounded to cents"),
        "discount_status_performance": _metric({
            key: {"transaction_count": discount_counts[key], "average_revenue": discount_average_revenue[key]}
            for key in discount_counts
        }, unit="orders, USD/order", definition="Distinct order counts and mean row revenue by discount status.",
            grouping_keys=["discount_status"],
            methodology="discount_pct > 0 = Discounted; 0 = No Discount; NA = Missing; pandas groupby"),
        "high_value_orders": _metric({
            "threshold_revenue": round(revenue_95th, 2), "count": int(len(high_value)),
            "revenue_share_pct": round(float(high_value["revenue"].sum() / work["revenue"].sum() * 100), 2),
            "region_counts": {str(key): int(value) for key, value in high_value.groupby("region").size().items()},
            "category_counts": {str(key): int(value) for key, value in high_value.groupby("product_category").size().items()},
        }, unit="rows, percent", definition="Rows at or above the 95th percentile of row revenue and their grouped counts.",
            grouping_keys=["region", "product_category"],
            methodology="pandas revenue.quantile(0.95), linear interpolation; retain revenue >= threshold"),
        "pricing_consistency": _metric({
            "exact_match_orders": int((revenue_diff.abs() <= 0.05).sum()),
            "large_discrepancy_orders": int((revenue_diff.abs() > 1.0).sum()),
            "mean_revenue_difference": round(float(revenue_diff.mean()), 4),
            "max_positive_diff": round(float(revenue_diff.max()), 2),
            "max_negative_diff": round(float(revenue_diff.min()), 2),
        }, unit="orders, USD", definition="Reproducibility check of the stated row-revenue arithmetic rule; not proof of the business definition of revenue.",
            methodology="expected=(units * unit_price * (1 - discount_pct/100)), discount_pct missing values treated as zero; expected and actual-minus-expected rounded to cents; exact <= $0.05, large discrepancy > $1"),
        "generator_revenue_reconciliation": _metric({
            "exact_match_orders": int((generator_diff.abs() <= 0.05).sum()),
            "large_difference_orders": int((generator_diff.abs() > 1.0).sum()),
        }, unit="orders", definition="Reconciliation using the deterministic synthetic sales generator's documented regional and month revenue multipliers; the generator then intentionally multiplies 25 planted outlier rows by 12.",
            methodology="multiplier=region_weight * (1 + 0.015 * ((year-2023)*12 + month-1)); expected=round(units * unit_price * multiplier, 2); compare to revenue using absolute difference > $1. This is a generator reconciliation, not a business-validity judgment."),
        "iqr_outlier_count": _metric(iqr_counts, unit="rows",
                                      definition="Outlier row count for each numeric field under the 1.5 IQR rule.",
                                      grouping_keys=["column"],
                                      methodology="Pandas linear Q1/Q3; count values below Q1-1.5*IQR or above Q3+1.5*IQR"),
        "monthly_revenue_extrema": _metric(month_extrema, unit="calendar month",
                                            definition="Calendar months with minimum and maximum total revenue.",
                                            methodology="argmin/argmax of pandas monthly revenue sums, chronological index"),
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
    if ("discount" in lower and any(token in lower for token in ("percent", "percentage", "%", "pct"))):
        return metrics.get("missing_discount_pct", {}).get("value")
    if "missing discount" in lower or "missing discount_pct" in lower:
        return metrics["missing_discount_count"]["value"]
    if "records" in lower or "rows" in lower:
        if re.search(r"\b(records|rows)\b", lower) and metrics.get("record_count"):
            return metrics["record_count"]["value"]
    if "average order value" in lower or re.search(r"\baov\b", lower):
        for key in ("category_performance", "region_performance"):
            for entity, values in metrics[key]["value"].items():
                if re.search(rf"(?<!\w){re.escape(entity.casefold())}(?!\w)", lower):
                    return values["average_order_value"]
        return metrics["average_order_value"]["value"]
    month_match = re.search(r"\b(20\d{2}-\d{2})\b", lower)
    if month_match and "revenue" in lower and any(
            word in lower for word in ("change", "growth", "increased", "decreased", "up", "down")):
        return metrics["monthly_revenue_change_pct"]["value"].get(month_match.group(1))
    if month_match and "revenue" in lower:
        return metrics["monthly_revenue"]["value"].get(month_match.group(1))
    if "share" in lower and "category" in lower:
        for entity, value in metrics.get("category_revenue_share_pct", {}).get("value", {}).items():
            if re.search(rf"(?<!\w){re.escape(entity.casefold())}(?!\w)", lower):
                return value
    for key in ("category_performance", "region_performance"):
        for entity, values in metrics[key]["value"].items():
            if not re.search(rf"(?<!\w){re.escape(entity.casefold())}(?!\w)", lower):
                continue
            if "unit" in lower:
                return values["units"]
            if "order" in lower or "transaction" in lower:
                return values["transaction_count"]
            if any(w in lower for w in ("revenue", "sales", "sold")):
                return values["revenue"]
    if "average order value" in lower or re.search(r"\baov\b", lower):
        return metrics["average_order_value"]["value"]
    if "order" in lower or "transaction" in lower:
        return metrics["transaction_count"]["value"]
    if "unit" in lower:
        return metrics["total_units"]["value"]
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


def _atomic_reference(metrics: dict, label: str, entity: str | None):
    def normalize(value):
        return re.sub(r"[_\s]+", " ", str(value).strip().casefold())

    group = {
        "regional_revenue": ("region_performance", "revenue", "numeric"),
        "regional_avg_order_val": ("region_performance", "average_order_value", "numeric"),
        "top_orders_by_region": ("high_value_orders", "region_counts", "numeric"),
        "category_revenue_share": ("category_revenue_share_pct", None, "percent"),
        "category_avg_order_value": ("category_performance", "average_order_value", "numeric"),
        "discount_status_order_count": ("discount_status_performance", "transaction_count", "numeric"),
        "discount_status_avg_revenue": ("discount_status_performance", "average_revenue", "numeric"),
    }
    if label in group:
        metric, field, unit = group[label]
        values = metrics.get(metric, {}).get("value", {})
        if field == "region_counts":
            values = values.get("region_counts", {})
            field = "numeric"
        key = next((name for name in values if entity and normalize(name) == normalize(entity)), None)
        if key is None:
            return None, f"metrics.{metric}[{entity}]", unit, "entity is missing from independent grouped reference"
        value = values[key] if field in (None, "numeric") else values[key].get(field)
        suffix = f".{field}" if field not in (None, "numeric") else ""
        method = metrics[metric].get("methodology", "grouped frozen-CSV reference")
        return value, f"metrics.{metric}.value[{key}]{suffix}", unit, method

    scalar = {
        "top_5pct_order_count": ("high_value_orders", "count", "numeric"),
        "top_5pct_revenue_share_pct": ("high_value_orders", "revenue_share_pct", "percent"),
        "exact_match_orders": ("pricing_consistency", "exact_match_orders", "numeric"),
        "large_discrepancy_orders": ("pricing_consistency", "large_discrepancy_orders", "numeric"),
        "mean_revenue_difference": ("pricing_consistency", "mean_revenue_difference", "numeric"),
        "max_positive_diff": ("pricing_consistency", "max_positive_diff", "numeric"),
        "max_negative_diff": ("pricing_consistency", "max_negative_diff", "numeric"),
        "monthly_revenue": ("monthly_revenue", entity, "numeric"),
        "record_count": ("record_count", None, "numeric"),
        "missing_discount_pct": ("missing_discount_pct", None, "percent"),
        "missing_discount_count": ("missing_discount_count", None, "numeric"),
        "iqr_outlier_count": ("iqr_outlier_count", entity, "numeric"),
    }
    metric, field, unit = scalar.get(label, (None, None, None))
    if metric is None or metric not in metrics:
        return None, f"metrics.{label}", unit, "metric is not present in independent reference"
    value = metrics[metric]["value"]
    if field is not None:
        key = next((name for name in value if normalize(name) == normalize(field)), None) if isinstance(value, dict) else None
        if key is None:
            return None, f"metrics.{metric}.value[{field}]", unit, "entity is missing from independent reference"
        value = value[key]
        field = key
    ref = f"metrics.{metric}.value" + (f"[{field}]" if field is not None else "")
    return value, ref, unit, metrics[metric].get("methodology", "deterministic frozen-CSV calculation")


def _atomic_truth(ground_truth: dict) -> dict:
    """Add reproducible derived metrics in memory; never writes the saved ground-truth file."""
    required = {"record_count", "missing_discount_pct", "category_revenue_share_pct",
                "discount_status_performance", "high_value_orders", "pricing_consistency",
                "generator_revenue_reconciliation", "iqr_outlier_count", "monthly_revenue_extrema"}
    if required.issubset(ground_truth.get("metrics", {})):
        return ground_truth
    computed = build_sales_ground_truth()
    if computed["dataset_sha256"] != ground_truth.get("dataset_sha256"):
        return ground_truth
    enriched = {**ground_truth, "metrics": {**ground_truth.get("metrics", {})}}
    enriched["metrics"].update({key: computed["metrics"][key] for key in required})
    return enriched


def evaluate_atomic_report_claims(claims: list[dict], ground_truth: dict) -> dict:
    """Split supported metric-label patterns into separately scored atoms."""
    truth = _atomic_truth(ground_truth)
    metrics = truth["metrics"]
    atoms: list[dict] = []
    source_rows: list[dict] = []

    def add_numeric(index, item, atom_text, label, entity, raw_value):
        expected, reference, unit, method = _atomic_reference(metrics, label, entity)
        raw = raw_value.strip().rstrip(",;:")
        observed_is_percent = raw.endswith("%")
        try:
            observed = float(raw.removeprefix("$").replace(",", "").removesuffix("%"))
        except ValueError:
            observed = None
        # Counts are discrete observations and must match exactly. The general
        # relative tolerance is for rounded continuous metrics, not integer rows.
        tolerance = (0 if isinstance(expected, int) and not isinstance(expected, bool) else
                     max(ABS_TOLERANCE, REL_TOLERANCE * abs(float(expected)))
                     if isinstance(expected, (int, float)) and not isinstance(expected, bool) else None)
        pricing_rule_only = label in {
            "exact_match_orders", "large_discrepancy_orders", "mean_revenue_difference",
            "max_positive_diff", "max_negative_diff",
        }
        if pricing_rule_only and expected is not None and observed is not None:
            status, reason = (
                "uncheckable",
                "value is reproducible under the S5 rule, but that expected-revenue rule differs from the frozen dataset generator's documented rule; this does not establish pricing errors",
            )
        elif expected is None or observed is None:
            status, reason = "uncheckable", method
        elif observed_is_percent and unit != "percent":
            status, reason = "uncheckable", "reported percent unit does not match the reference metric unit"
        elif isinstance(expected, (int, float)) and abs(observed - float(expected)) <= tolerance:
            status, reason = "correct", "within documented numeric tolerance"
        elif isinstance(expected, (int, float)):
            status, reason = "incorrect", "outside documented numeric tolerance"
        else:
            status, reason = "uncheckable", "reference value is not numeric"
        atoms.append({
            "source_claim_index": index, "section": item.get("section"), "source_text": item.get("text", ""),
            "text": atom_text, "metric": label, "entity": entity, "reported_value": raw,
            "reported_numeric_value": observed, "reference_field": reference, "expected_value": expected,
            "unit": unit, "tolerance": tolerance, "classification": status, "reason": reason,
            "evidence_method": method, "numeric": True,
            "conditional_calculation_matches": (
                bool(abs(observed - float(expected)) <= tolerance)
                if pricing_rule_only and expected is not None and observed is not None else None
            ),
        })

    def add_month(index, item, atom_text, label, month):
        key = "lowest_revenue_month" if label.casefold().startswith("lowest") else "highest_revenue_month"
        expected = metrics.get("monthly_revenue_extrema", {}).get("value", {}).get(key)
        status = "correct" if expected == month else "incorrect" if expected else "uncheckable"
        atoms.append({
            "source_claim_index": index, "section": item.get("section"), "source_text": item.get("text", ""),
            "text": atom_text, "metric": key, "entity": None, "reported_value": month,
            "reported_numeric_value": None, "reference_field": f"metrics.monthly_revenue_extrema.value.{key}",
            "expected_value": expected, "unit": "calendar month", "tolerance": None,
            "classification": status,
            "reason": ("month matches deterministic monthly revenue argmin/argmax" if status == "correct" else
                       "month differs from deterministic monthly revenue argmin/argmax" if status == "incorrect" else
                       "monthly extrema unavailable in the independent reference"),
            "evidence_method": metrics.get("monthly_revenue_extrema", {}).get("methodology"), "numeric": False,
        })

    def add_month_rank(index, item, atom_text, month):
        monthly = metrics.get("monthly_revenue", {}).get("value", {})
        ranked = sorted(monthly.items(), key=lambda pair: pair[1], reverse=True)
        expected = ranked[1][0] if len(ranked) > 1 else None
        status = "correct" if month == expected else "incorrect" if expected else "uncheckable"
        atoms.append({
            "source_claim_index": index, "section": item.get("section"), "source_text": item.get("text", ""),
            "text": atom_text, "metric": "second_highest_revenue_month", "entity": None,
            "reported_value": month, "reported_numeric_value": None,
            "reference_field": "metrics.monthly_revenue.value sorted descending [1]",
            "expected_value": expected, "unit": "calendar month", "tolerance": None,
            "classification": status,
            "reason": "month matches the second-highest monthly revenue" if status == "correct" else
                      "month differs from the second-highest monthly revenue" if status == "incorrect" else
                      "monthly revenue values are unavailable for ranking",
            "evidence_method": "descending rank of deterministic monthly revenue sums from frozen CSV",
            "numeric": False,
        })

    for index, item in enumerate(claims, 1):
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        start = len(atoms)
        for match in MONTH_EXTREME_RE.finditer(text):
            add_month(index, item, match.group(0), match.group("metric"), match.group("value"))
        for match in FOLLOWED_MONTH_RE.finditer(text):
            add_month_rank(index, item, match.group(0), match.group("month"))
        for match in ATOMIC_METRIC_RE.finditer(text):
            add_numeric(index, item, match.group(0), match.group("metric").casefold(),
                        match.group("entity"), match.group("value"))

        if len(atoms) == start:
            if "discount" in text.casefold() and "missing" in text.casefold() and re.search(
                    r"(?:percent|percentage|\bpct\b|%)", text, re.I):
                remainder = re.sub(r"\b20\d{2}-\d{2}(?:-\d{2})?\b", "", text)
                values = NUMBER_RE.findall(remainder)
                if len(values) == 1:
                    add_numeric(index, item, text, "missing_discount_pct", None,
                                values[0][0] + values[0][1])
            for match in IQR_OUTLIER_RE.finditer(text):
                add_numeric(index, item, match.group(0), "iqr_outlier_count", match.group("entity"), match.group("value"))
            match = re.search(r"(?P<value>\d[\d,]*)\s+orders?\s+(?:have|exhibiting|with)\s+large pricing discrepanc", text, re.I)
            if not match:
                match = re.search(r"(?P<value>\d[\d,]*)\s+(?:large pricing discrepancy|large discrepancy) orders?\b", text, re.I)
            if match:
                add_numeric(index, item, match.group(0), "large_discrepancy_orders", None, match.group("value"))
            regions = metrics.get("region_performance", {}).get("value", {})
            region_pattern = "|".join(re.escape(name) for name in sorted(regions, key=len, reverse=True))
            regional_high_value = re.search(
                rf"\b(?P<entity>{region_pattern})\s+(?:region\s+)?(?:to capture|captured|had)\s+"
                r"(?P<regional>\d[\d,]*)\s+of the\s+(?P<total>\d[\d,]*)\s+top\s+5%\s+high-value orders\b",
                text, re.I,
            ) if region_pattern else None
            if regional_high_value:
                add_numeric(index, item, regional_high_value.group(0), "top_orders_by_region",
                            regional_high_value.group("entity"), regional_high_value.group("regional"))
                add_numeric(index, item, regional_high_value.group(0), "top_5pct_order_count",
                            None, regional_high_value.group("total"))
            match = re.search(r"(?P<value>\d[\d,]*)\s+(?:dataset\s+)?records\b", text, re.I)
            if match:
                add_numeric(index, item, match.group(0), "record_count", None, match.group("value"))

        if re.search(r"\b(caus(?:e|es|ed|al)|because|therefore|led to|result(?:s|ed) in|impact(?:s|ed)?|driv(?:e|s|er|ers|en)|indicating potential|responsible for|enabling)\b", text, re.I):
            atoms.append({
                "source_claim_index": index, "section": item.get("section"), "source_text": text, "text": text,
                "metric": None, "entity": None, "reported_value": None, "reported_numeric_value": None,
                "reference_field": None, "expected_value": None, "unit": None, "tolerance": None,
                "classification": "requires_manual_review",
                "reason": "causal or interpretive language is not established by descriptive calculations",
                "evidence_method": None, "numeric": False,
            })
        if len(atoms) == start:
            legacy = evaluate_report_claims([item], truth)["claims"]
            row = legacy[0] if legacy else {"classification": "uncheckable", "reason": "empty claim"}
            status = row["classification"] if row["classification"] in {
                "correct", "incorrect", "correct_comparison", "contradictory_comparison", "requires_manual_review",
            } else "uncheckable"
            atoms.append({
                "source_claim_index": index, "section": item.get("section"), "source_text": text, "text": text,
                "metric": None, "entity": None, "reported_value": None, "reported_numeric_value": None,
                "reference_field": None, "expected_value": None, "unit": None, "tolerance": None,
                "classification": status, "reason": row.get("reason", "claim cannot be mapped deterministically"),
                "evidence_method": None, "numeric": False,
            })

        claim_atoms = atoms[start:]
        classes = [atom["classification"] for atom in claim_atoms]
        source_status = ("requires_manual_review" if "requires_manual_review" in classes else
                         "incorrect" if "incorrect" in classes or "contradictory_comparison" in classes else
                         "uncheckable" if "uncheckable" in classes else "correct")
        source_rows.append({
            "source_claim_index": index, "section": item.get("section"), "text": text,
            "original_claim_classification": item.get("original_classification"),
            "audited_classification": source_status, "atom_indices": list(range(start, len(atoms))),
        })

    checked_classes = {"correct", "incorrect", "correct_comparison", "contradictory_comparison"}
    evaluated = sum(atom["classification"] in checked_classes for atom in atoms)
    numeric_atoms = [atom for atom in atoms if atom["numeric"]]
    checked_numeric = [atom for atom in numeric_atoms if atom["classification"] in {"correct", "incorrect"}]
    numeric_correct = sum(atom["classification"] == "correct" for atom in checked_numeric)
    return {
        "total_claims": len(atoms), "evaluated_claims": evaluated,
        "correct_claims": sum(atom["classification"] in {"correct", "correct_comparison"} for atom in atoms),
        "incorrect_claims": sum(atom["classification"] in {"incorrect", "contradictory_comparison"} for atom in atoms),
        "uncheckable_claims": sum(atom["classification"] == "uncheckable" for atom in atoms),
        "manual_review_claims": sum(atom["classification"] == "requires_manual_review" for atom in atoms),
        "numeric_claims_total": len(numeric_atoms), "numeric_claims_evaluated": len(checked_numeric),
        "numeric_correct_claims": numeric_correct,
        "numeric_accuracy_checked": numeric_correct / len(checked_numeric) if checked_numeric else None,
        "claim_coverage": evaluated / len(atoms) if atoms else None,
        "contradictory_comparisons": sum(atom["classification"] == "contradictory_comparison" for atom in atoms),
        "claims": atoms, "source_claims": source_rows,
        "accuracy_denominator_note": (
            "Numeric accuracy = correct directly checked numeric atoms / all checked numeric atoms. "
            "Claim coverage = evaluated numeric/comparison atoms / all audited atoms, including uncheckable "
            "and manual-review atoms in the denominator."
        ),
    }


def evaluate_run_report(report_path: str | Path, ground_truth: dict | None = None,
                        execution_class: str | None = None) -> dict:
    """Evaluate a saved AutoAnalyst run manifest; ledger grounding stays a separate field."""
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    truth = ground_truth or build_sales_ground_truth()
    claims = evaluate_atomic_report_claims(extract_report_claims(report.get("narrative", {})), truth)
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
