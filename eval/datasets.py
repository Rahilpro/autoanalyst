"""Synthetic benchmark datasets with planted, independently computed ground truth.

Public datasets cannot be downloaded in every environment, so the harness ships seeded generators.
Each returns (DataFrame, insights). Insight values are computed here with plain pandas/numpy, fully
independent of the pipeline, so they act as the manual-baseline answer key."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class Insight:
    id: str
    description: str
    value: float


def _strongest_corr(df: pd.DataFrame, cols: list[str]) -> float:
    cm = df[cols].corr()
    best = 0.0
    for i, a in enumerate(cols):
        for b in cols[i + 1:]:
            r = float(cm.loc[a, b])
            if abs(r) > abs(best):
                best = r
    return round(best, 4)


def _iqr_outliers(s: pd.Series) -> int:
    s = s.dropna()
    q1, q3 = s.quantile(0.25), s.quantile(0.75)
    return int(((s < q1 - 1.5 * (q3 - q1)) | (s > q3 + 1.5 * (q3 - q1))).sum())


def make_sales(seed: int = 0, n: int = 3000):
    rng = np.random.default_rng(seed)
    dates = pd.to_datetime("2023-01-01") + pd.to_timedelta(rng.integers(0, 730, n), unit="D")
    region = rng.choice(["North", "South", "East", "West"], n, p=[0.28, 0.24, 0.24, 0.24])
    cat = rng.choice(["Electronics", "Home", "Grocery", "Apparel"], n)
    price = np.round(rng.lognormal(3.2, 0.5, n), 2)
    units = np.maximum(1, np.round(rng.poisson(4, n) * np.exp(-0.004 * (price - price.mean())))).astype(int)
    months = ((dates.year - 2023) * 12 + dates.month - 1).to_numpy()
    mult = pd.Series(region).map({"North": 1.0, "South": 0.9, "East": 1.05, "West": 1.35}).to_numpy() * (1 + 0.015 * months)
    revenue = np.round(units * price * mult, 2)
    revenue[rng.choice(n, 25, replace=False)] *= 12  # planted outliers
    discount = np.round(rng.choice([0, 5, 10, 15], n), 1).astype(float)
    discount[rng.random(n) < 0.08] = np.nan
    df = pd.DataFrame({"order_id": np.arange(1, n + 1), "order_date": dates.strftime("%Y-%m-%d"), "region": region,
                       "product_category": cat, "revenue": revenue, "units": units, "unit_price": price,
                       "discount_pct": discount})
    by_region = df.groupby("region")["revenue"].mean()
    by_cat = df.groupby("product_category")["revenue"].mean()
    monthly = df.assign(d=pd.to_datetime(df.order_date)).set_index("d")["revenue"].resample("MS").mean().dropna()
    ins = [
        Insight("rows", "Number of orders", float(n)),
        Insight("missing_discount", "Percent of missing discount_pct", round(float(df.discount_pct.isna().mean() * 100), 2)),
        Insight("top_region", "Highest mean revenue region", round(float(by_region.max()), 2)),
        Insight("bottom_region", "Lowest mean revenue region", round(float(by_region.min()), 2)),
        Insight("top_category", "Highest mean revenue category", round(float(by_cat.max()), 2)),
        Insight("strongest_corr", "Strongest numeric correlation", _strongest_corr(df, ["revenue", "units", "unit_price", "discount_pct"])),
        Insight("revenue_outliers", "IQR outliers in revenue", float(_iqr_outliers(df.revenue))),
        Insight("trend", "Percent change in monthly mean revenue, first to last month",
                round(float((monthly.iloc[-1] / monthly.iloc[0] - 1) * 100), 2)),
    ]
    return df, ins


def make_churn(seed: int = 0, n: int = 2500):
    rng = np.random.default_rng(seed)
    contract = rng.choice(["Month-to-month", "One year", "Two year"], n, p=[0.55, 0.25, 0.20])
    internet = rng.choice(["DSL", "Fiber", "None"], n, p=[0.35, 0.45, 0.20])
    tenure = np.clip(rng.gamma(2.2, 14, n), 1, 72).round().astype(int)
    monthly = np.round(25 + 40 * (internet == "Fiber") + 18 * (internet == "DSL") + rng.normal(0, 6, n), 2)
    p_churn = np.where(contract == "Month-to-month", 0.42, np.where(contract == "One year", 0.12, 0.04))
    p_churn = np.clip(p_churn - 0.003 * (tenure - 30), 0.01, 0.9)
    churned = (rng.random(n) < p_churn).astype(int)
    total = np.round(monthly * tenure * rng.uniform(0.95, 1.05, n), 2)
    total[rng.random(n) < 0.015] = np.nan
    calls = rng.poisson(1.4, n) + (churned * rng.poisson(1.5, n))
    pay = rng.choice(["Card", "Bank transfer", "Check", "Wallet"], n)
    df = pd.DataFrame({"customer_id": [f"C{i:05d}" for i in range(n)], "churned": churned, "tenure_months": tenure,
                       "monthly_charges": monthly, "total_charges": total, "support_calls": calls, "contract": contract,
                       "internet_service": internet, "payment_method": pay})
    by_contract = df.groupby("contract")["churned"].mean()
    by_net = df.groupby("internet_service")["monthly_charges"].mean()
    ins = [
        Insight("rows", "Number of customers", float(n)),
        Insight("churn_m2m", "Churn rate, month-to-month contracts", round(float(by_contract["Month-to-month"]), 4)),
        Insight("churn_two_year", "Churn rate, two-year contracts", round(float(by_contract["Two year"]), 4)),
        Insight("fiber_charges", "Mean monthly charges, fiber customers", round(float(by_net["Fiber"]), 2)),
        Insight("missing_total", "Percent of missing total_charges", round(float(df.total_charges.isna().mean() * 100), 2)),
        Insight("strongest_corr", "Strongest numeric correlation",
                _strongest_corr(df, ["churned", "tenure_months", "monthly_charges", "total_charges", "support_calls"])),
        Insight("calls_outliers", "IQR outliers in support_calls", float(_iqr_outliers(df.support_calls))),
    ]
    return df, ins


def make_healthcare(seed: int = 0, n: int = 2000):
    rng = np.random.default_rng(seed)
    dept = rng.choice(["ICU", "Cardiology", "Orthopedics", "General", "Oncology", "Neurology"], n,
                      p=[0.10, 0.18, 0.17, 0.30, 0.13, 0.12])
    base = pd.Series(dept).map({"ICU": 9.0, "Cardiology": 5.0, "Orthopedics": 4.0, "General": 3.0,
                                "Oncology": 7.0, "Neurology": 6.0}).to_numpy()
    age = np.clip(rng.normal(58, 17, n), 18, 98).round().astype(int)
    procs = rng.poisson(1.2 + (dept == "ICU") * 1.5, n)
    los = np.round(np.maximum(1, base + 1.3 * procs + 0.05 * (age - 58) + rng.gamma(1.5, 1.2, n)), 1)
    los[rng.choice(n, 20, replace=False)] += 30  # planted long stays
    readm = (rng.random(n) < np.clip(0.06 + 0.002 * (age - 40) + 0.01 * procs, 0.01, 0.5)).astype(int)
    bmi = np.round(rng.normal(27, 5, n), 1)
    bmi[rng.random(n) < 0.03] = np.nan
    ins_type = rng.choice(["Private", "Medicare", "Medicaid", "Self-pay"], n)
    email = [f"patient{i}@example.org" for i in range(n)]
    adm = pd.to_datetime("2024-01-01") + pd.to_timedelta(rng.integers(0, 365, n), unit="D")
    df = pd.DataFrame({"patient_id": np.arange(10_000, 10_000 + n), "admit_date": adm.strftime("%Y-%m-%d"),
                       "length_of_stay": los, "age": age, "num_procedures": procs, "readmitted_30d": readm,
                       "department": dept, "insurance": ins_type, "bmi": bmi, "patient_email": email})
    by_dept = df.groupby("department")["length_of_stay"].mean()
    ins = [
        Insight("rows", "Number of admissions", float(n)),
        Insight("icu_los", "Mean length of stay, ICU", round(float(by_dept["ICU"]), 2)),
        Insight("general_los", "Mean length of stay, General", round(float(by_dept["General"]), 2)),
        Insight("missing_bmi", "Percent of missing bmi", round(float(df.bmi.isna().mean() * 100), 2)),
        Insight("strongest_corr", "Strongest numeric correlation",
                _strongest_corr(df, ["length_of_stay", "age", "num_procedures", "readmitted_30d", "bmi"])),
        Insight("los_outliers", "IQR outliers in length_of_stay", float(_iqr_outliers(df.length_of_stay))),
    ]
    return df, ins


DATASETS = {"sales": make_sales, "churn": make_churn, "healthcare": make_healthcare}


def make_dataset(name: str, seed: int = 0):
    return DATASETS[name](seed)


if __name__ == "__main__":  # writes example CSVs used by the README quickstart
    from pathlib import Path

    out = Path("examples")
    out.mkdir(exist_ok=True)
    for name in DATASETS:
        frame, _ = make_dataset(name, seed=0)
        frame.to_csv(out / f"{name}.csv", index=False)
        print("wrote", out / f"{name}.csv", frame.shape)
