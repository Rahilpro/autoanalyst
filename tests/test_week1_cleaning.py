import numpy as np
import pandas as pd

from autoanalyst.pipeline import read_table, run_pipeline
from autoanalyst.profiling import clean_dataframe, profile
from autoanalyst.validation import validate_clean


def codes(issues):
    return {i.code for i in issues}


# ---- fix 1: codes that look like numbers --------------------------------------------------
def test_leading_zero_codes_survive_ingestion_and_cleaning(tmp_path):
    p = tmp_path / "z.csv"
    pd.DataFrame({"zip": ["02134", "10001", "94105", "07302"] * 10, "x": range(40)}).to_csv(p, index=False)
    clean, log = clean_dataframe(read_table(p))
    assert clean["zip"].head(4).tolist() == ["02134", "10001", "94105", "07302"]
    assert pd.api.types.is_integer_dtype(clean["x"])
    assert any("looks like a code" in m for m in log)
    kinds = {c["name"]: c["kind"] for c in profile(clean)["columns"]}
    assert kinds["zip"] != "numeric"


def test_code_named_columns_stay_text_even_without_leading_zeros():
    df = pd.DataFrame({"phone_number": ["5551234567", "5559876543"] * 20, "amount": ["$1,200.50", "$30"] * 20})
    clean, _ = clean_dataframe(df)
    assert clean["phone_number"].iloc[0] == "5551234567"
    assert clean["amount"].tolist()[:2] == [1200.5, 30.0]


# ---- fix 2: placeholders ------------------------------------------------------------------
def test_placeholders_are_masked_case_insensitively_and_logged():
    df = pd.DataFrame({"status": ["Unknown", "active", "NONE", "-", "N/A", "XNA", "active", "inactive"] * 5,
                       "row": range(40)})  # unique column so duplicate-row removal does not interfere
    clean, log = clean_dataframe(df)
    assert set(clean["status"].dropna().unique()) == {"active", "inactive"}
    assert clean["status"].isna().sum() == 25
    assert any("Replaced 25 placeholder values in 'status'" in m for m in log)


# ---- fix 3: dates -------------------------------------------------------------------------
def dates(values):
    clean, log = clean_dataframe(pd.DataFrame({"d": values * 10, "v": range(len(values) * 10)}))
    return clean["d"], log


def test_day_first_detected_from_values_above_12():
    s, log = dates(["03/04/2024", "13/04/2024", "25/12/2024"])
    assert s.iloc[0] == pd.Timestamp("2024-04-03") and any("day-first" in m for m in log)


def test_month_first_detected_from_second_part_above_12():
    s, log = dates(["03/04/2024", "04/13/2024"])
    assert s.iloc[0] == pd.Timestamp("2024-03-04") and any("month-first" in m for m in log)


def test_ambiguous_slash_dates_produce_a_warning():
    s, log = dates(["03/04/2024", "05/06/2024"])
    assert s.iloc[0] == pd.Timestamp("2024-03-04")
    assert any(m.startswith("WARNING") and "ambiguous" in m for m in log)


def test_mixed_conventions_are_left_as_text_with_warning():
    s, log = dates(["13/04/2024", "04/13/2024"])
    assert not pd.api.types.is_datetime64_any_dtype(s)
    assert any(m.startswith("WARNING") and "mixes" in m for m in log)


def test_iso_dates_are_not_flipped_by_dayfirst():
    s, _ = dates(["2024-05-06", "13/04/2024", "25/12/2024"])
    assert s.iloc[0] == pd.Timestamp("2024-05-06")  # May 6, not June 5


# ---- new validation rules -----------------------------------------------------------------
def test_negative_and_future_values_are_flagged():
    df = pd.DataFrame({"fare_amount": [10.0, 12.5, -3.0, 8.0] * 10, "temperature": [-5.0, 3.0, 8.0, -1.0] * 10,
                       "pickup": pd.to_datetime(["2020-01-01", "2099-01-01"] * 20)})
    issues = validate_clean(df)
    msgs = " ".join(i.message for i in issues)
    assert codes(issues) == {"negative_values", "future_dates"}
    assert "fare_amount" in msgs and "temperature" not in msgs  # temperature may legitimately be negative


def test_sentinel_placeholder_is_detected_like_home_credit_days_employed():
    rng = np.random.default_rng(0)
    real = -rng.integers(100, 15000, 800).astype(float)
    df = pd.DataFrame({"days_employed": np.concatenate([real, np.full(200, 365243.0)])})
    (issue,) = validate_clean(df)
    assert issue.code == "sentinel_value" and "365243" in issue.message and "20.0%" in issue.message


def test_no_false_alarms_on_zero_inflated_or_skewed_data():
    rng = np.random.default_rng(1)
    zero_inflated = np.concatenate([np.zeros(300), rng.gamma(2, 100, 700)])
    df = pd.DataFrame({"claims": zero_inflated, "salary": rng.lognormal(10, 0.6, 1000)})
    assert validate_clean(df) == []


# ---- integration --------------------------------------------------------------------------
def test_cleaning_warnings_reach_the_report(tmp_path, settings):
    rng = np.random.default_rng(2)
    n = 300
    df = pd.DataFrame({"order_date": ["03/04/2024", "05/06/2024", "07/08/2024"] * 100,
                       "region": rng.choice(["a", "b", "c"], n), "revenue": rng.gamma(3, 50, n).round(2)})
    path = tmp_path / "d.csv"
    df.to_csv(path, index=False)
    run = run_pipeline(path, settings)
    assert any(i["code"] == "cleaning" and "ambiguous" in i["message"] for i in run["issues"])