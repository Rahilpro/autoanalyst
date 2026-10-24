"""Evaluation harness: LLM automated analysis vs an independently computed answer key (and your manual timing).

Usage:
  python -m eval.run_eval --datasets sales,churn,healthcare --providers mock,mock-noisy --repeats 3
  python -m eval.run_eval --providers anthropic,openai --repeats 3 --manual-minutes sales=45,churn=40,healthcare=50

Metric definitions (also in docs/EVALUATION.md):
  hallucination_rate_raw    unsupported numbers / numbers checked, in the model's FIRST narrative draft.
  hallucination_rate_final  same, after the verify-and-repair loop (equal to raw when repair is off).
  insight_coverage          planted ground-truth insights whose value appears in the final narrative.
  step_success_rate         analysis steps that ran successfully / steps planned.
  reproducibility           mean pairwise Jaccard similarity of covered-insight sets across repeats.
  latency_s / cost_usd      end-to-end wall time and LLM spend per report.
Results from mock providers validate the harness only; they say nothing about real model quality.
"""

from __future__ import annotations

import argparse
import itertools
import tempfile
import time
from dataclasses import replace
from pathlib import Path

import pandas as pd

from autoanalyst.config import Settings
from autoanalyst.pipeline import run_pipeline
from autoanalyst.verifier import extract_numbers, number_matches

from .datasets import DATASETS, make_dataset


def narrative_text(nar: dict) -> str:
    parts = [nar.get("summary", "")]
    for f in nar.get("findings", []):
        parts += [f.get("headline", ""), f.get("text", "")]
    parts += nar.get("caveats", []) + nar.get("next_steps", [])
    return "\n".join(parts)


def covered_insights(text: str, insights) -> set[str]:
    nums = extract_numbers(text)
    hit = set()
    for ins in insights:
        if any(number_matches(v, dec, unit, ins.value)[0] and not number_matches(v, dec, unit, ins.value)[1]
               for _raw, v, dec, _has, unit in nums):
            hit.add(ins.id)
    return hit


def jaccard(a: set, b: set) -> float:
    return 1.0 if not a and not b else len(a & b) / len(a | b)


def run_condition(dataset: str, provider: str, model: str | None, repair: bool, seed: int, repeat: int,
                  base: Settings) -> dict:
    df, insights = make_dataset(dataset, seed)
    with tempfile.TemporaryDirectory() as tmp:
        csv = Path(tmp) / f"{dataset}.csv"
        df.to_csv(csv, index=False)
        s = replace(base, provider=provider, model=model or "", data_dir=Path(tmp) / "lake",
                    cache_dir=Path(tmp) / "cache", use_cache=False)
        t0 = time.perf_counter()
        run = run_pipeline(csv, s, repair=repair)
        wall = time.perf_counter() - t0
    raw, fin = run["raw_verification"], run["verification"]
    steps = run["steps"]
    cov = covered_insights(narrative_text(run["narrative"]), insights)
    return {
        "dataset": dataset, "provider": provider, "repair": repair, "repeat": repeat,
        "numbers_checked": fin["total"],
        "hallucination_rate_raw": raw["unsupported"] / raw["total"] if raw["total"] else 0.0,
        "hallucination_rate_final": fin["unsupported"] / fin["total"] if fin["total"] else 0.0,
        "insight_coverage": len(cov) / len(insights),
        "covered": sorted(cov), "missed": sorted({i.id for i in insights} - cov),
        "step_success_rate": (sum(1 for x in steps if x["ok"]) / len(steps)) if steps else 0.0,
        "status": run["status"], "latency_s": round(wall, 3), "cost_usd": run["usage"]["cost_usd"],
        "tokens": run["usage"]["input_tokens"] + run["usage"]["output_tokens"], "repairs": run["repairs"],
    }


def summarise(df: pd.DataFrame) -> pd.DataFrame:
    g = df.groupby(["provider", "repair"])
    out = g.agg(
        runs=("dataset", "count"), numbers_checked=("numbers_checked", "mean"),
        halluc_raw=("hallucination_rate_raw", "mean"), halluc_final=("hallucination_rate_final", "mean"),
        coverage=("insight_coverage", "mean"), step_success=("step_success_rate", "mean"),
        needs_review=("status", lambda s: (s == "pending_review").mean()),
        latency_s=("latency_s", "mean"), cost_usd=("cost_usd", "mean"), repairs=("repairs", "mean"),
    ).reset_index()
    return out


def reproducibility(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (ds, prov, rep), grp in df.groupby(["dataset", "provider", "repair"]):
        sets = [set(c) for c in grp["covered"]]
        pairs = list(itertools.combinations(sets, 2))
        rows.append({"dataset": ds, "provider": prov, "repair": rep,
                     "reproducibility": sum(jaccard(a, b) for a, b in pairs) / len(pairs) if pairs else float("nan")})
    return pd.DataFrame(rows)


def to_markdown(summary: pd.DataFrame, repro: pd.DataFrame, per_dataset: pd.DataFrame, manual: dict,
                providers: list[str], latency: dict) -> str:
    def md(frame: pd.DataFrame) -> str:
        return frame.round(3).to_markdown(index=False) if hasattr(frame, "to_markdown") else frame.round(3).to_string(index=False)

    only_mock = all(p.startswith("mock") for p in providers)
    lines = ["# Evaluation results", ""]
    if only_mock:
        lines += ["> **These results come from the offline mock provider. They validate the harness and the verifier "
                  "(a noisy mock fabricates numbers on purpose); they say nothing about real LLM quality. "
                  "Re-run with `--providers anthropic,openai` and API keys for essay-grade numbers.**", ""]
    lines += ["## Aggregate by condition", md(summary), "", "## Coverage by dataset", md(per_dataset), "",
              "## Reproducibility across repeats (covered-insight Jaccard)", md(repro), "",
              "## Time versus a manual analysis", "",
              "Human minutes are NOT measured by this harness: time yourself doing the same analysis by hand "
              "and pass `--manual-minutes sales=45,churn=40`.", "",
              "| dataset | human minutes (you supply) | mean pipeline latency (s) | speed-up |", "|---|---|---|---|"]
    for ds, mins in manual.items():
        lat = latency[ds]
        speed = f"{mins * 60 / lat:.0f}x" if mins is not None and lat else "n/a"
        lines.append(f"| {ds} | {mins if mins is not None else 'n/a'} | {lat:.1f} | {speed} |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--datasets", default="sales,churn,healthcare")
    ap.add_argument("--providers", default="mock,mock-noisy")
    ap.add_argument("--models", default="", help="comma list aligned with --providers (blank = default)")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--no-ablation", action="store_true", help="only run with verify-and-repair enabled")
    ap.add_argument("--manual-minutes", default="", help="e.g. sales=45,churn=40")
    ap.add_argument("--out", default="eval/results")
    args = ap.parse_args(argv)

    datasets = args.datasets.split(",")
    providers = args.providers.split(",")
    models = (args.models.split(",") + [""] * len(providers))[: len(providers)]
    unknown = set(datasets) - set(DATASETS)
    if unknown:
        raise SystemExit(f"unknown datasets: {unknown}")
    mins = dict(kv.split("=") for kv in args.manual_minutes.split(",") if "=" in kv)
    base = Settings.from_env()
    rows = []
    for ds, (prov, mdl), repair, rep in itertools.product(
            datasets, zip(providers, models, strict=True), [True] if args.no_ablation else [True, False], range(args.repeats)):
        r = run_condition(ds, prov, mdl or None, repair, seed=0, repeat=rep, base=base)
        rows.append(r)
        print(f"{ds:10s} {prov:11s} repair={str(repair):5s} rep={rep} coverage={r['insight_coverage']:.2f} "
              f"halluc raw/final={r['hallucination_rate_raw']:.2f}/{r['hallucination_rate_final']:.2f} {r['status']}")
    df = pd.DataFrame(rows)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    df.drop(columns=["covered", "missed"]).to_csv(out / "results.csv", index=False)
    per_dataset = df.groupby(["dataset", "provider", "repair"])["insight_coverage"].mean().reset_index()
    manual = {ds: float(mins[ds]) if ds in mins else None for ds in datasets}
    latency = df[df.repair].groupby("dataset")["latency_s"].mean().to_dict()
    (out / "results.md").write_text(
        to_markdown(summarise(df), reproducibility(df), per_dataset, manual, providers, latency))
    print(f"\nWrote {out / 'results.csv'} and {out / 'results.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
