import sqlite3

import pytest

from autoanalyst import store


def save_pending(settings, run_id="20261024-120000-abcdef"):
    store.save_run(settings.db_path, {
        "run_id": run_id, "status": "pending_review", "needs_review": 1,
        "created_at": 1, "dataset": "review.csv",
    })
    return run_id


def test_audit_failure_rolls_back_the_review_decision(settings):
    run_id = save_pending(settings)
    with sqlite3.connect(settings.db_path) as con:
        con.execute("CREATE TRIGGER reject_audit BEFORE INSERT ON audit "
                    "BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END")

    with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
        store.decide(settings.db_path, run_id, "approved", "Reviewer", "checked")

    assert store.get_run(settings.db_path, run_id)["status"] == "pending_review"
    assert store.get_review(settings.db_path, run_id)["status"] == "pending"
    assert store.get_audit(settings.db_path, run_id) == []


def test_duplicate_decisions_are_rejected_without_overwriting_history(settings):
    run_id = save_pending(settings)
    store.decide(settings.db_path, run_id, "approved", "Reviewer", "first decision")

    with pytest.raises(store.ReviewConflict, match="not pending review"):
        store.decide(settings.db_path, run_id, "rejected", "Other reviewer", "second decision")

    assert store.get_run(settings.db_path, run_id)["status"] == "approved"
    review = store.get_review(settings.db_path, run_id)
    assert (review["status"], review["reviewer"], review["comment"]) == (
        "approved", "Reviewer", "first decision",
    )
    assert [event["action"] for event in store.get_audit(settings.db_path, run_id)] == ["approved"]


def test_pending_queue_excludes_runs_without_pending_run_status(settings):
    run_id = save_pending(settings)
    completed_id = "20261024-120001-abcdef"
    store.save_run(settings.db_path, {
        "run_id": completed_id, "status": "completed", "needs_review": 1,
        "created_at": 2, "dataset": "inconsistent.csv",
    })

    assert [row["run_id"] for row in store.pending_reviews(settings.db_path)] == [run_id]
