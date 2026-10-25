from pathlib import Path

from streamlit.testing.v1 import AppTest

from autoanalyst import store


def test_streamlit_pending_queue_shows_run_and_missing_report_notice(tmp_path, monkeypatch):
    monkeypatch.setenv("AA_DATA_DIR", str(tmp_path))
    run_id = "20261024-120001-abcdef"
    store.save_run(tmp_path / "autoanalyst.db", {
        "run_id": run_id, "created_at": 1, "dataset": "pending.csv", "status": "pending_review",
        "needs_review": 1, "meta": {"review_reasons": ["uncertain semantic claim"]},
    })

    app = AppTest.from_file(Path(__file__).parents[1] / "app" / "streamlit_app.py", default_timeout=30).run()

    assert not app.exception
    queue = next(widget for widget in app.selectbox if widget.label == "Pending runs")
    assert any(run_id in option and "pending.csv" in option for option in queue.options)
    assert any("Report artifact is unavailable" in element.value for element in app.warning)


def test_streamlit_history_exposes_individual_reports_and_review_audit(tmp_path, monkeypatch):
    monkeypatch.setenv("AA_DATA_DIR", str(tmp_path))
    pending_id = "20261024-120000-abcdef"
    store.save_run(tmp_path / "autoanalyst.db", {
        "run_id": pending_id, "created_at": 1, "dataset": "pending.csv", "status": "pending_review",
        "needs_review": 1, "meta": {"review_reasons": ["uncertain semantic claim"]},
    })
    store.add_audit(tmp_path / "autoanalyst.db", pending_id, "system", "run_finished", "status=pending_review")
    store.decide(tmp_path / "autoanalyst.db", pending_id, "rejected", "Reviewer", "needs correction")

    app = AppTest.from_file(Path(__file__).parents[1] / "app" / "streamlit_app.py", default_timeout=30).run()

    assert not app.exception
    assert "Inspect runs" in [widget.label for widget in app.selectbox]
    assert "Review status: rejected" in [element.value for element in app.markdown]
    assert "Review note: needs correction" in [element.value for element in app.text]
    assert "Audit history" in [element.label for element in app.expander]
    audit_tables = [element.value for element in app.dataframe]
    assert any("rejected" in frame.astype(str).to_string().lower() for frame in audit_tables)
