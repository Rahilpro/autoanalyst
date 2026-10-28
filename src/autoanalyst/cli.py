"""Command line interface: run analyses, inspect runs, and handle the human-review queue."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from . import store
from .config import Settings, load_dotenv
from .llm import (
    BudgetExceededError,
    ConfigError,
    complete_json,
    gemini_free_tier_connectivity_probe,
    make_llm,
)
from .pipeline import DEFAULT_GOAL, refresh_report, run_pipeline


def _settings(args) -> Settings:
    return Settings.from_env(provider=getattr(args, "provider", None), model=getattr(args, "model", None),
                             data_dir=Path(args.data_dir) if getattr(args, "data_dir", None) else None)


def cmd_run(args) -> int:
    run = run_pipeline(args.file, _settings(args), goal=args.goal, repair=not args.no_repair)
    v = run["verification"]
    print(json.dumps({
        "run_id": run["run_id"], "status": run["status"], "verification_score": v["score"],
        "numbers_checked": v["total"], "unsupported": v["unsupported"], "repairs": run["repairs"],
        "cost_usd": run["usage"]["cost_usd"], "review_reasons": run["review_reasons"],
        "report": str(Path(_settings(args).data_dir) / "gold" / run["run_id"] / "report.html"),
    }, indent=2))
    return 0


def cmd_runs(args) -> int:
    for r in store.list_runs(_settings(args).db_path, args.limit):
        print(f"{r['run_id']}  {r['status']:15s} score={r['score'] if r['score'] is not None else '-':<6} "
              f"cost=${r['cost_usd'] or 0:.4f}  {r['dataset']}")
    return 0


def cmd_review(args) -> int:
    s = _settings(args)
    if args.action == "list":
        rows = store.pending_reviews(s.db_path)
        for r in rows:
            reasons = json.loads(r["meta_json"]).get("review_reasons", [])
            print(f"{r['run_id']}  {r['dataset']}  {'; '.join(reasons)}")
        if not rows:
            print("No runs pending review.")
        return 0
    if not args.run_id:
        print("run_id is required", file=sys.stderr)
        return 2
    decision = {"approve": "approved", "reject": "rejected"}[args.action]
    try:
        store.decide(s.db_path, args.run_id, decision, args.reviewer or "", args.comment or "")
    except KeyError:
        print(f"Run not found: {args.run_id}", file=sys.stderr)
        return 2
    except store.ReviewConflict as exc:
        print(f"Review not recorded: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"Review not recorded: {exc}", file=sys.stderr)
        return 2
    except sqlite3.Error as exc:
        print(f"Review could not be saved: {exc}", file=sys.stderr)
        return 1
    try:
        print(refresh_report(s, args.run_id))
    except OSError as exc:
        print(f"Decision saved, but report refresh failed: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_check(args) -> int:
    """One tiny real call to confirm the key, model name and JSON mode work before spending on a full run."""
    s = _settings(args)
    llm = make_llm(s, use_cache=False)
    obj = complete_json(llm, "You reply with JSON only.", 'Reply with exactly {"ok": true, "word": "ready"}.',
                        stage="check", max_tokens=200)
    t = llm.totals()
    print(json.dumps({"provider": s.provider, "model": s.resolved_model, "reply": obj, "tokens_in": t["input_tokens"],
                      "tokens_out": t["output_tokens"], "cost_usd": t["cost_usd"], "latency_s": t["latency_s"]}, indent=2))
    return 0


def cmd_gemini_free_probe(args) -> int:
    load_dotenv()
    result = gemini_free_tier_connectivity_probe(
        confirm_project_free_tier=args.confirm_free_tier_project,
        confirm_key_association=args.confirm_key_project_association,
        confirm_model_free_tier=args.confirm_model_free_tier,
        model=args.model,
    )
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "success" else 1


def cmd_serve(args) -> int:
    import uvicorn

    uvicorn.run("autoanalyst.api:app", host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="autoanalyst", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", help="data lake + database directory (default ./data_lake)")

    p = sub.add_parser("run", parents=[common], help="analyse a CSV/TSV/Parquet file")
    p.add_argument("file")
    p.add_argument("--provider", help="mock | mock-noisy | anthropic | openai | gemini")
    p.add_argument("--model")
    p.add_argument("--goal", default=DEFAULT_GOAL)
    p.add_argument("--no-repair", action="store_true", help="disable the verify-and-repair loop (for ablations)")
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("runs", parents=[common], help="list recent runs")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(fn=cmd_runs)

    p = sub.add_parser("review", parents=[common], help="human review queue")
    p.add_argument("action", choices=["list", "approve", "reject"])
    p.add_argument("run_id", nargs="?")
    p.add_argument("--reviewer", help="your name (recorded in the audit trail)")
    p.add_argument("--comment")
    p.set_defaults(fn=cmd_review)

    p = sub.add_parser("check", parents=[common], help="verify API key and model with one tiny call")
    p.add_argument("--provider", required=True)
    p.add_argument("--model")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser(
        "gemini-free-probe", help="one no-retry Gemini Free Tier request after explicit project/model confirmation"
    )
    p.add_argument("--model", default="gemini-3.8-flash",
                   choices=("gemini-3.8-flash", "gemini-3.6-flash"),
                   help="exact probe model; defaults to gemini-3.8-flash")
    p.add_argument("--confirm-free-tier-project", action="store_true",
                   help="confirm this project has billing disabled and is on Gemini Free Tier")
    p.add_argument("--confirm-key-project-association", action="store_true",
                   help="confirm the active Gemini API key belongs to that non-billing project")
    p.add_argument("--confirm-model-free-tier", action="store_true",
                   help="confirm the selected model is listed as Free Tier for this project")
    p.set_defaults(fn=cmd_gemini_free_probe)

    p = sub.add_parser("serve", help="start the REST API")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(fn=cmd_serve)

    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except (ValueError, KeyError, FileNotFoundError, ConfigError, BudgetExceededError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:  # e.g. provider rejected the request after retries
        print(f"error: {exc}\nTip: run `autoanalyst check --provider {getattr(args, 'provider', None) or '<provider>'}` "
              "to test your key and model name.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
