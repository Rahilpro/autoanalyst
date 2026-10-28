"""Deterministic cleaning (bronze -> silver) and profiling. No LLM is involved here, so every
statistic produced is a trustworthy fact."""

from __future__ import annotations

import re
import warnings

import pandas as pd

from .facts import FactLedger

PII_NAME = re.compile(
    r"(name|email|e_mail|phone|mobile|ssn|social|address|passport|dob|birth|ip_addr|(?:^|_)(?:id|identifier)(?:_|$))",
    re.I,
)
EMAIL_VAL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")
SLASH_DATE = re.compile(r"^\d{1,2}/\d{1,2}/\d{2,4}")
MONEYISH = re.compile(r"^[\$€£]?\s?-?[\d,]+(\.\d+)?$")


# Strings that mean "no value". Matching is case-insensitive and every replacement is logged per column.
MISSING_TOKENS = {"", "na", "n/a", "n.a.", "nan", "null", "none", "nil", "missing", "unknown", "undefined",
                  "-", "--", "?", "#n/a", "xna"}
# Columns that look numeric but are identifiers: never convert these text columns to numbers.
CODE_TOKENS = {"zip", "zipcode", "postal", "postcode", "phone", "tel", "ssn", "code", "account", "passport"}
ID_TOKENS = {"id", "key", "uuid", "guid", "index"}
LEADING_ZERO = re.compile(r"^0\d")
SLASH_PARTS = re.compile(r"^(\d{1,2})/(\d{1,2})/")


def snake(name: str) -> str:
    name = re.sub(r"[^0-9a-zA-Z]+", "_", str(name).strip()).strip("_").lower()
    return name if name and not name[0].isdigit() else f"col_{name}"


def _looks_like_code(name: str, sample: pd.Series) -> bool:
    if CODE_TOKENS & set(name.split("_")):
        return True
    return bool(sample.str.match(LEADING_ZERO).any())  # "02134" must stay "02134"


def _parse_dates(s: pd.Series, non_null: pd.Series, sample: pd.Series, col: str, log: list[str]):
    """Parse ISO and slash dates separately: dayfirst must never touch ISO strings."""
    iso_share = float(sample.str.match(ISO_DATE).mean())
    slash_share = float(sample.str.match(SLASH_DATE).mean())
    if iso_share + slash_share < 0.9:
        return None
    dayfirst = False
    if slash_share > 0:
        parts = non_null[non_null.str.match(SLASH_DATE)].str.extract(SLASH_PARTS).astype(float)
        first_gt, second_gt = bool((parts[0] > 12).any()), bool((parts[1] > 12).any())
        if first_gt and second_gt:
            log.append(f"WARNING: '{col}' mixes day-first and month-first dates; it was left as text.")
            return None
        if first_gt:
            dayfirst = True
            log.append(f"Detected day-first dates in '{col}'.")
        elif second_gt:
            log.append(f"Detected month-first dates in '{col}'.")
        else:
            log.append(f"WARNING: slash dates in '{col}' are ambiguous (no day above 12); assumed month-first.")
    parsed = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    iso = s.str.match(ISO_DATE).fillna(False).astype(bool)
    slash = s.str.match(SLASH_DATE).fillna(False).astype(bool)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if iso.any():
            parsed[iso] = pd.to_datetime(s[iso], errors="coerce", format="mixed")
        if slash.any():
            parsed[slash] = pd.to_datetime(s[slash], errors="coerce", format="mixed", dayfirst=dayfirst)
    if parsed.notna().sum() < 0.9 * len(non_null):
        return None
    log.append(f"Parsed '{col}' as datetime.")
    return parsed


def clean_dataframe(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Standardise names, trim strings, mask placeholders, parse dates/numbers, drop exact duplicates.
    Returns the clean frame and a human-readable log. Entries starting with 'WARNING:' become report caveats."""
    log: list[str] = []
    df = df.copy()
    literal_none_rows = df.attrs.pop("literal_none_rows", {})
    original_cols = list(df.columns)
    new_cols, seen = [], {}
    for c in df.columns:
        base = snake(c)
        seen[base] = seen.get(base, 0) + 1
        new_cols.append(base if seen[base] == 1 else f"{base}_{seen[base]}")
    if new_cols != list(df.columns):
        log.append("Standardised column names to snake_case.")
    df.columns = new_cols

    for position, col in enumerate(df.columns):
        s = df[col]
        if not (pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)):
            continue
        s = s.astype("string").str.strip()
        placeholder = s.str.lower().isin(MISSING_TOKENS) & s.notna()
        preserved_rows = literal_none_rows.get(original_cols[position], [])
        if preserved_rows:
            placeholder &= ~s.index.isin(preserved_rows)
        if placeholder.any():
            top = s[placeholder].value_counts().head(3)
            shown = ", ".join(f"'{k}' x{v}" for k, v in top.items() if k != "")
            if shown:
                log.append(f"Replaced {int(placeholder.sum())} placeholder values in '{col}' with missing ({shown}).")
            s = s.mask(placeholder)
        non_null = s.dropna()
        if non_null.empty:
            df[col] = s
            continue
        sample = non_null.head(200)
        parsed = _parse_dates(s, non_null, sample, col, log)
        if parsed is not None:
            df[col] = parsed
            continue
        if sample.str.match(MONEYISH).mean() >= 0.95 and not _looks_like_code(col, non_null):
            num = pd.to_numeric(s.str.replace(r"[$€£,\s]", "", regex=True), errors="coerce").astype("float64")
            if num.notna().sum() >= 0.95 * len(non_null):
                if num.notna().all() and (num % 1 == 0).all():
                    num = num.astype("int64")
                df[col] = num
                log.append(f"Converted '{col}' from text to numeric.")
                continue
        elif sample.str.match(MONEYISH).mean() >= 0.95:
            log.append(f"Kept '{col}' as text because it looks like a code (leading zeros or ID-like name).")
        df[col] = s

    before = len(df)
    df = df.drop_duplicates().reset_index(drop=True)
    if len(df) < before:
        log.append(f"Dropped {before - len(df)} exact duplicate rows.")
    return df, log


ID_TOKENS = {"id", "key", "uuid", "guid", "index"}


def _kind(name: str, s: pd.Series) -> str:
    n, nun = len(s), s.nunique(dropna=True)
    if pd.api.types.is_bool_dtype(s):
        return "boolean"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "datetime"
    if pd.api.types.is_numeric_dtype(s):
        if ID_TOKENS & set(name.split("_")) and nun >= 0.95 * max(n, 1):  # catches sk_id_curr, not just *_id
            return "id"
        return "numeric"
    if nun >= 0.95 * max(n, 1) and n > 20:
        return "id" if nun == n else "text"
    return "categorical" if nun <= 50 else "text"


def _pii(name: str, s: pd.Series) -> bool:
    if PII_NAME.search(name):
        return True
    if not (pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)):
        return False
    sample = s.dropna().astype(str).head(50)
    return bool(len(sample) and float(sample.map(lambda v: bool(EMAIL_VAL.match(v))).mean()) > 0.3)


def profile(df: pd.DataFrame, dropped_duplicates: int = 0) -> dict:
    cols = []
    for name in df.columns:
        s = df[name]
        kind = _kind(name, s)
        info: dict = {
            "name": name,
            "dtype": str(s.dtype),
            "kind": kind,
            "missing_pct": round(float(s.isna().mean() * 100), 2),
            "n_unique": int(s.nunique(dropna=True)),
            "pii_suspected": _pii(name, s),
        }
        if info["pii_suspected"]:
            cols.append(info)
            continue
        if kind == "numeric":
            x = s.dropna().astype(float)
            if len(x):
                q1, q3 = x.quantile(0.25), x.quantile(0.75)
                iqr = q3 - q1
                info["stats"] = {
                    "mean": float(x.mean()), "median": float(x.median()), "std": float(x.std()) if len(x) > 1 else 0.0,
                    "min": float(x.min()), "max": float(x.max()),
                    "iqr_outliers": int(((x < q1 - 1.5 * iqr) | (x > q3 + 1.5 * iqr)).sum()),
                }
        elif kind == "categorical":
            vc = s.value_counts(dropna=True).head(5)
            info["top_values"] = {str(k): int(v) for k, v in vc.items()}
            info["top_share_pct"] = round(float(vc.iloc[0] / max(s.notna().sum(), 1) * 100), 2) if len(vc) else 0.0
        elif kind == "datetime" and s.notna().any():
            info["range"] = {"min": str(s.min().date()), "max": str(s.max().date()),
                             "span_days": int((s.max() - s.min()).days)}
        cols.append(info)

    num_cols = [c["name"] for c in cols if c["kind"] == "numeric" and not c["pii_suspected"]][:30]
    corrs = []
    if len(num_cols) >= 2:
        cm = df[num_cols].corr(numeric_only=True)
        for i, a in enumerate(num_cols):
            for b in num_cols[i + 1:]:
                r = cm.loc[a, b]
                if pd.notna(r) and abs(r) >= 0.3:
                    corrs.append({"a": a, "b": b, "r": round(float(r), 4)})
        corrs.sort(key=lambda d: -abs(d["r"]))
    return {"rows": int(len(df)), "cols": int(df.shape[1]), "duplicates_dropped": dropped_duplicates,
            "columns": cols, "top_correlations": corrs[:5]}


def profile_facts(prof: dict, ledger: FactLedger) -> None:
    """Register deterministic profile statistics as citable facts."""
    ledger.add("profile", "Number of rows", prof["rows"])
    ledger.add("profile", "Number of columns", prof["cols"])
    if prof["duplicates_dropped"]:
        ledger.add("profile", "Exact duplicate rows removed", prof["duplicates_dropped"])
    numeric_seen = 0
    for c in prof["columns"]:
        if c["pii_suspected"]:
            continue
        if c["missing_pct"] > 0:
            ledger.add("profile", f"Missing percent in '{c['name']}'", c["missing_pct"])
        st = c.get("stats")
        if st and numeric_seen < 12:
            numeric_seen += 1
            for key, label in [("mean", "Mean"), ("median", "Median"), ("min", "Minimum"), ("max", "Maximum"),
                               ("std", "Standard deviation")]:
                ledger.add("profile", f"{label} of '{c['name']}'", round(st[key], 4))
            ledger.add("profile", f"IQR outlier count in '{c['name']}'", st["iqr_outliers"])
        if c["kind"] == "categorical" and c.get("top_values"):
            top, cnt = next(iter(c["top_values"].items()))
            ledger.add("profile", f"Most frequent value of '{c['name']}' is '{top}'; its share percent",
                       c["top_share_pct"])
    for r in prof["top_correlations"]:
        ledger.add("profile", f"Pearson correlation between '{r['a']}' and '{r['b']}'", r["r"])


def prompt_profile(prof: dict) -> dict:
    """Privacy-minimising view sent to the LLM: aggregates only, PII columns redacted, no raw rows."""
    redacted = []
    for c in prof["columns"]:
        if c["pii_suspected"]:
            redacted.append({"name": c["name"], "kind": "redacted_pii"})
        else:
            redacted.append(c)
    return {**prof, "columns": redacted}
