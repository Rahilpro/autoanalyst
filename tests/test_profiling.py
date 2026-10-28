import numpy as np
import pandas as pd

from autoanalyst.facts import FactLedger
from autoanalyst.profiling import clean_dataframe, profile, profile_facts, prompt_profile
from autoanalyst.validation import ValidationError, raise_on_errors, validate


def test_cleaning_standardises_and_parses():
    df = pd.DataFrame({"Order Date": pd.date_range("2024-01-01", periods=30).strftime("%Y-%m-%d"),
                       "Price ($)": [f"${1000 + 17 * i:,}.50" for i in range(30)], "Name": [f"n{i}" for i in range(30)]})
    df = pd.concat([df, df.iloc[[0]]])  # one exact duplicate
    clean, log = clean_dataframe(df)
    assert list(clean.columns) == ["order_date", "price", "name"]
    assert pd.api.types.is_datetime64_any_dtype(clean.order_date)
    assert pd.api.types.is_float_dtype(clean.price)
    assert len(clean) == 30 and any("duplicate" in entry for entry in log)


def test_pii_columns_are_redacted_from_prompt_view():
    n = 60
    df = pd.DataFrame({"email": [f"u{i}@x.com" for i in range(n)], "contact": [f"p{i}@y.org" for i in range(n)],
                       "amount": np.arange(n, dtype=float), "region": ["a", "b", "c"] * 20})
    prof = profile(df)
    view = str(prompt_profile(prof))
    assert "@" not in view and "u1@x.com" not in view
    ledger = FactLedger()
    profile_facts(prof, ledger)
    assert "email" not in ledger.to_prompt() and "contact" not in ledger.to_prompt()


def test_customer_and_patient_identifier_columns_are_redacted():
    df = pd.DataFrame({"customer_id": ["cust-001", "cust-002"], "patient_id": [90817, 90818],
                       "revenue": [12.0, 15.0]})
    prof = profile(df)
    ledger = FactLedger()
    profile_facts(prof, ledger)
    view = prompt_profile(prof)

    assert all(c["pii_suspected"] for c in prof["columns"][:2])
    assert all(c == {"name": name, "kind": "redacted_pii"}
               for c, name in zip(view["columns"][:2], ("customer_id", "patient_id"), strict=True))
    assert "cust-001" not in ledger.to_prompt() and "90817" not in ledger.to_prompt()


def test_profile_finds_strong_correlation_and_outliers():
    rng = np.random.default_rng(0)
    x = rng.normal(size=300)
    df = pd.DataFrame({"x": x, "y": 2 * x + rng.normal(0, 0.1, 300), "z": rng.normal(size=300)})
    df.loc[0, "z"] = 40
    prof = profile(df)
    assert prof["top_correlations"][0]["a"] == "x" and prof["top_correlations"][0]["r"] > 0.95
    z = next(c for c in prof["columns"] if c["name"] == "z")
    assert z["stats"]["iqr_outliers"] >= 1


def test_validation_gate():
    assert any(i.code == "empty" for i in validate(pd.DataFrame()))
    try:
        raise_on_errors(validate(pd.DataFrame({"a": []})))
    except ValidationError:
        pass
    else:
        raise AssertionError("expected ValidationError")
    warn = validate(pd.DataFrame({"a": range(50), "b": [None] * 50}))
    assert any(i.code == "all_null" for i in warn)


def test_id_columns_are_recognised_by_name_token_not_just_suffix():
    ids = pd.Series(np.arange(100000, 101000))
    from autoanalyst.profiling import _kind

    for name in ["sk_id_curr", "sk_id_bureau", "customer_id", "user_key"]:
        assert _kind(name, ids) == "id", name

    assert _kind("amt_credit", ids) == "numeric"

    low_cardinality = pd.Series(np.tile([1, 2, 3, 4], 250))
    assert _kind("sk_id_type", low_cardinality) == "numeric"
