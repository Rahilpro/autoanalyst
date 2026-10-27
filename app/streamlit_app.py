"""Streamlit front end: analyse a file, review flagged runs, track cost. Run: streamlit run app/streamlit_app.py"""

import sqlite3
import tempfile
from dataclasses import replace
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from autoanalyst import store
from autoanalyst.config import Settings
from autoanalyst.pipeline import DEFAULT_GOAL, refresh_report, run_dir, run_pipeline

st.set_page_config(page_title="AutoAnalyst", layout="wide")
st.title("AutoAnalyst")
st.caption("Automated analysis where every number is traced to computed results, and risky runs go to a human.")

PROVIDERS = ["mock", "mock-noisy", "anthropic", "openai", "gemini"]
base = Settings.from_env()
with st.sidebar:
    st.header("Settings")
    provider = st.selectbox("LLM provider", PROVIDERS,
                            index=PROVIDERS.index(base.provider)
                            if base.provider in PROVIDERS else 0)
    model = st.text_input("Model (blank = default)", base.model)
    data_dir = st.text_input("Data directory", str(base.data_dir))
    if provider.startswith("mock"):
        st.info("Offline mock provider: no API calls. 'mock-noisy' fabricates numbers to demo the verifier.")
settings = replace(base, provider=provider, model=model, data_dir=Path(data_dir))


def show_report(run_id: str, height: int = 900) -> None:
    path = run_dir(settings, run_id) / "report.html"
    if path.exists():
        try:
            components.html(path.read_text(), height=height, scrolling=True)
        except OSError as exc:
            st.warning(f"Report artifact could not be opened: {exc}")
    else:
        st.warning("Report artifact is unavailable for this run.")


tab_run, tab_review, tab_hist = st.tabs(["Analyze", "Review queue", "Runs and cost"])

with tab_run:
    up = st.file_uploader("Dataset", type=["csv", "tsv", "parquet"])
    goal = st.text_input("Analysis goal", DEFAULT_GOAL)
    if st.button("Run analysis", type="primary", disabled=up is None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / Path(up.name).name
            path.write_bytes(up.getvalue())
            try:
                with st.spinner("Profiling, planning, executing in the sandbox, verifying..."):
                    st.session_state["last_run"] = run_pipeline(path, settings, goal=goal)
            except ValueError as exc:
                st.error(f"Input rejected: {exc}")
    run = st.session_state.get("last_run")
    if run:
        v = run["verification"]
        c = st.columns(4)
        c[0].metric("Status", run["status"].replace("_", " "))
        c[1].metric("Verification score", f"{v['score']:.0%}")
        c[2].metric("Unsupported numbers", v["unsupported"], help="Numbers matching no computed fact")
        c[3].metric("LLM cost", f"${run['usage']['cost_usd']:.4f}")
        if run["review_reasons"]:
            st.warning("Sent to review: " + "; ".join(run["review_reasons"]))
        show_report(run["run_id"])

with tab_review:
    pending = store.pending_reviews(settings.db_path)
    if not pending:
        st.success("Nothing is waiting for review.")
    else:
        labels = {f"{r['run_id']} | {r['dataset']}": r["run_id"] for r in pending}
        rid = labels[st.selectbox("Pending runs", list(labels))]
        show_report(rid, 700)
        who = st.text_input("Your name (recorded in the audit trail)", key=f"reviewer_{rid}")
        note = st.text_area("Comment", key=f"review_note_{rid}")
        a, b = st.columns(2)
        for col, label, decision in ((a, "Approve", "approved"), (b, "Reject", "rejected")):
            if col.button(label, key=decision):
                try:
                    store.decide(settings.db_path, rid, decision, who, note)
                except store.ReviewConflict as exc:
                    st.error(f"Review was not recorded: {exc}")
                except ValueError as exc:
                    st.error(f"Review was not recorded: {exc}")
                except sqlite3.Error as exc:
                    st.error(f"Review could not be saved: {exc}")
                else:
                    try:
                        refresh_report(settings, rid)
                    except OSError as exc:
                        st.error(f"Decision saved, but report refresh failed: {exc}")
                    else:
                        st.rerun()

with tab_hist:
    runs = store.list_runs(settings.db_path, 200)
    if runs:
        df = pd.DataFrame(runs)[["run_id", "dataset", "provider", "model", "status", "score", "cost_usd",
                                 "tokens_in", "tokens_out", "latency_s"]]
        m = st.columns(3)
        m[0].metric("Runs", len(df))
        m[1].metric("Total LLM cost", f"${df.cost_usd.fillna(0).sum():.4f}")
        m[2].metric("Mean latency", f"{df.latency_s.dropna().mean():.1f}s" if df.latency_s.notna().any() else "n/a")
        st.dataframe(df, use_container_width=True, hide_index=True)
        labels = {f"{r['run_id']} | {r['dataset']} | {r['status']}": r["run_id"] for r in runs}
        rid = labels[st.selectbox("Inspect runs", list(labels))]
        selected = store.get_run(settings.db_path, rid)
        review = store.get_review(settings.db_path, rid)
        st.write(f"Review status: {selected['status']}")
        if review and review.get("status") != "pending":
            st.write(f"Reviewer: {review.get('reviewer') or 'unknown'}")
            st.text(f"Review note: {review.get('comment') or 'No note recorded.'}")
        with st.expander("Audit history"):
            events = store.get_audit(settings.db_path, rid)
            if events:
                st.dataframe(pd.DataFrame(events), use_container_width=True, hide_index=True)
            else:
                st.info("No audit events are recorded for this run.")
        show_report(rid, 700)
    else:
        st.info("No runs yet.")
