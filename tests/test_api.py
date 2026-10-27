import pytest
from fastapi.testclient import TestClient

from autoanalyst.api import create_app


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings))


def test_full_api_flow(client, sales_csv):
    assert client.get("/health").json()["status"] == "ok"
    with open(sales_csv, "rb") as fh:
        r = client.post("/analyze", files={"file": ("sales.csv", fh, "text/csv")}, data={"goal": "find drivers"})
    assert r.status_code == 200, r.text
    rid = r.json()["run_id"]
    assert client.get("/runs").json()[0]["run_id"] == rid
    assert "Automated analysis report" in client.get(f"/runs/{rid}/report").text
    detail = client.get(f"/runs/{rid}").json()
    assert detail["narrative"]["findings"] and "verification" in detail
    assert [a["action"] for a in client.get(f"/runs/{rid}/audit").json()][0] == "run_started"


def test_rejects_bad_uploads_and_ids(client):
    assert client.post("/analyze", files={"file": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 415
    assert client.post("/analyze", files={"file": ("e.csv", b"a,b\n", "text/csv")}).status_code == 422
    assert client.get("/runs/../../etc/passwd/report").status_code in (400, 404)
    assert client.get("/runs/not-a-run-id").status_code == 400
    assert client.get("/runs/20260101-000000-abcdef").status_code == 404
    body = {"reviewer": "Reviewer", "comment": "checked"}
    assert client.post("/reviews/not-a-run/approve", json=body).status_code == 400
    assert client.post("/reviews/20260101-000000-abcdef/approve", json=body).status_code == 404


def test_api_key_enforced_when_configured(settings, monkeypatch, sales_csv):
    monkeypatch.setenv("AA_API_KEY", "s3cret")
    c = TestClient(create_app(settings))
    assert c.get("/health").status_code == 200
    assert c.get("/runs").status_code == 401
    assert c.get("/runs", headers={"X-API-Key": "wrong"}).status_code == 401
    assert c.get("/runs", headers={"X-API-Key": "s3cret"}).status_code == 200


def test_review_endpoints(client, settings, sales_csv):
    from dataclasses import replace

    from autoanalyst import store
    noisy = TestClient(create_app(replace(settings, provider="mock-noisy")))
    # no-repair path is not exposed via API, so create a pending run through the pipeline directly
    from autoanalyst.pipeline import run_pipeline
    run = run_pipeline(sales_csv, replace(settings, provider="mock-noisy"), repair=False)
    rid = run["run_id"]
    assert [p["run_id"] for p in noisy.get("/reviews/pending").json()] == [rid]
    assert noisy.post(f"/reviews/{rid}/approve", json={"reviewer": "", "comment": ""}).status_code == 422
    ok = noisy.post(f"/reviews/{rid}/reject", json={"reviewer": "Rahil", "comment": "bad numbers"})
    assert ok.status_code == 200 and ok.json()["status"] == "rejected"
    assert "REJECTED by Rahil" in noisy.get(f"/runs/{rid}/report").text
    assert noisy.get(f"/runs/{rid}").json()["status"] == "rejected"
    assert store.get_review(settings.db_path, rid)["comment"] == "bad numbers"
    assert [event["action"] for event in noisy.get(f"/runs/{rid}/audit").json()][-1] == "rejected"
    duplicate = noisy.post(f"/reviews/{rid}/approve", json={"reviewer": "Rahil", "comment": "retry"})
    assert duplicate.status_code == 409
    assert noisy.get(f"/runs/{rid}").json()["status"] == "rejected"

    approved_run = run_pipeline(sales_csv, replace(settings, provider="mock-noisy"), repair=False)
    approved_id = approved_run["run_id"]
    ok = noisy.post(f"/reviews/{approved_id}/approve", json={"reviewer": "Reviewer", "comment": "verified"})
    assert ok.status_code == 200
    assert noisy.get(f"/runs/{approved_id}").json()["status"] == "approved"
    assert store.get_run(settings.db_path, approved_id)["status"] == "approved"
    assert store.get_review(settings.db_path, approved_id)["comment"] == "verified"
    assert store.get_audit(settings.db_path, approved_id)[-1]["action"] == "approved"
    from autoanalyst.pipeline import load_run
    assert load_run(settings, approved_id)["status"] == "approved"
    assert "APPROVED by Reviewer" in noisy.get(f"/runs/{approved_id}/report").text


def test_report_refresh_failure_reports_persisted_decision(client, settings, monkeypatch):
    import autoanalyst.api as api_module
    from autoanalyst import store

    rid = "20261024-120001-abcdef"
    store.save_run(settings.db_path, {"run_id": rid, "created_at": 1, "dataset": "review.csv",
                                      "status": "pending_review", "needs_review": 1})
    def fail_refresh(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(api_module, "refresh_report", fail_refresh)

    response = client.post(f"/reviews/{rid}/approve", json={"reviewer": "Reviewer", "comment": "approved"})

    assert response.status_code == 500
    assert "decision was saved, but report refresh failed" in response.json()["detail"]
    assert store.get_run(settings.db_path, rid)["status"] == "approved"
    assert store.get_review(settings.db_path, rid)["comment"] == "approved"
    assert store.get_audit(settings.db_path, rid)[-1]["action"] == "approved"


def test_failed_audit_write_does_not_return_success(client, settings):
    import sqlite3

    from autoanalyst import store

    rid = "20261024-120000-abcdef"
    store.save_run(settings.db_path, {"run_id": rid, "created_at": 1, "dataset": "review.csv",
                                      "status": "pending_review", "needs_review": 1})
    with sqlite3.connect(settings.db_path) as con:
        con.execute("CREATE TRIGGER reject_audit BEFORE INSERT ON audit "
                    "BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END")
    client = TestClient(create_app(settings), raise_server_exceptions=False)

    response = client.post(f"/reviews/{rid}/approve", json={"reviewer": "Reviewer", "comment": "checked"})

    assert response.status_code == 503
    assert store.get_run(settings.db_path, rid)["status"] == "pending_review"
    assert store.get_review(settings.db_path, rid)["status"] == "pending"
