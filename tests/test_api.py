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


def test_api_key_enforced_when_configured(settings, monkeypatch, sales_csv):
    monkeypatch.setenv("AA_API_KEY", "s3cret")
    c = TestClient(create_app(settings))
    assert c.get("/health").status_code == 200
    assert c.get("/runs").status_code == 401
    assert c.get("/runs", headers={"X-API-Key": "wrong"}).status_code == 401
    assert c.get("/runs", headers={"X-API-Key": "s3cret"}).status_code == 200


def test_review_endpoints(client, settings, sales_csv):
    from dataclasses import replace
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
