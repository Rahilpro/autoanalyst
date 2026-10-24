"""Lightweight data-quality gate. Errors stop the run; warnings become caveats in the report."""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class Issue:
    severity: str  # "error" | "warning"
    code: str
    message: str


class ValidationError(ValueError):
    def __init__(self, issues: list[Issue]):
        self.issues = issues
        super().__init__("; ".join(i.message for i in issues if i.severity == "error"))


def validate(df: pd.DataFrame) -> list[Issue]:
    issues: list[Issue] = []
    if df.shape[0] == 0 or df.shape[1] == 0:
        return [Issue("error", "empty", "Dataset is empty.")]
    if df.shape[0] < 20:
        issues.append(Issue("warning", "few_rows", f"Only {df.shape[0]} rows; statistics will be unstable."))
    if df.shape[1] < 2:
        issues.append(Issue("error", "one_column", "Dataset needs at least two columns."))
    if df.shape[0] > 5_000_000:
        issues.append(Issue("error", "too_large", "Dataset exceeds 5M rows; sample it first."))
    for col in df.columns:
        s = df[col]
        missing = s.isna().mean()
        if missing == 1.0:
            issues.append(Issue("warning", "all_null", f"Column '{col}' is entirely empty."))
        elif missing > 0.4:
            issues.append(Issue("warning", "high_missing", f"Column '{col}' is {missing:.0%} missing."))
        elif s.nunique(dropna=True) == 1 and len(s) > 1:
            issues.append(Issue("warning", "constant", f"Column '{col}' is constant."))
    dup = int(df.duplicated().sum())
    if dup:
        issues.append(Issue("warning", "duplicates", f"{dup} exact duplicate rows were found."))
    return issues


def raise_on_errors(issues: list[Issue]) -> None:
    if any(i.severity == "error" for i in issues):
        raise ValidationError([i for i in issues if i.severity == "error"])


NONNEG_TOKENS = {"price", "revenue", "amount", "amt", "fare", "cost", "quantity", "qty", "units", "count", "age",
                 "salary", "income", "distance", "duration", "passenger", "passengers", "tip", "tax", "fee",
                 "total", "length", "weight", "height"}


def validate_clean(df: pd.DataFrame) -> list[Issue]:
    """Semantic checks on the cleaned frame: impossible values, future dates, and placeholder numbers."""
    issues: list[Issue] = []
    now = pd.Timestamp.now() + pd.Timedelta(days=1)
    for col in df.columns:
        s = df[col]
        if pd.api.types.is_datetime64_any_dtype(s):
            n_future = int((s > now).sum())
            if n_future:
                issues.append(Issue("warning", "future_dates", f"{n_future} dates in '{col}' are in the future."))
            continue
        if not pd.api.types.is_numeric_dtype(s) or pd.api.types.is_bool_dtype(s):
            continue
        x = s.dropna().astype(float)
        if x.empty:
            continue
        if NONNEG_TOKENS & set(re.split(r"[_\W]+", col.lower())):
            neg = int((x < 0).sum())
            if neg:
                issues.append(Issue("warning", "negative_values",
                                    f"{neg} negative values in '{col}', a column that is normally non-negative."))
        sentinel = _find_sentinel(x)
        if sentinel:
            value, share = sentinel
            issues.append(Issue("warning", "sentinel_value",
                                f"The value {value:g} repeats in '{col}' ({share:.1%} of rows) and lies far outside "
                                "the rest of the data; it is probably a placeholder, so averages are unreliable."))
    return issues


def _find_sentinel(x: pd.Series) -> tuple[float, float] | None:
    """A frequent value that sits outside the range of everything else (e.g. 365243 days of employment)."""
    if len(x) < 100:
        return None
    vc = x.value_counts()
    value, count = float(vc.index[0]), int(vc.iloc[0])
    share = count / len(x)
    if share < 0.02 or count < 20:
        return None
    rest = x[x != value]
    if len(rest) < 50 or not (value > rest.max() or value < rest.min()):
        return None
    iqr = float(rest.quantile(0.75) - rest.quantile(0.25))
    spread = iqr if iqr > 0 else float(rest.std() or 0)
    if spread == 0:
        return None
    return (value, share) if abs(value - float(np.median(rest))) > 5 * spread else None