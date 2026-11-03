import hashlib
import json

import pytest

from autoanalyst import store
from autoanalyst.pipeline import load_run, refresh_report, run_dir, run_pipeline
from autoanalyst.validation import ValidationError
from conftest import ScriptedLLM


def test_end_to_end_with_mock_creates_all_artifacts(sales_csv, settings):
    run = run_pipeline(sales_csv, settings)
    assert run["status"] == "completed" and run["verification"]["unsupported"] == 0
    gold = run_dir(settings, run["run_id"])
    assert (gold / "report.html").exists() and (gold / "report.md").exists() and (gold / "run.json").exists()
    assert list((settings.data_dir / "bronze" / run["run_id"]).iterdir())  # raw copy kept
    assert (settings.data_dir / "silver" / run["run_id"] / "clean.parquet").exists()
    assert store.get_run(settings.db_path, run["run_id"])["status"] == "completed"
    html = (gold / "report.html").read_text()
    assert "Completed without human review" in html and "Appendix B" in html
    markdown = (gold / "report.md").read_text()
    assert run["goal"] in markdown
    assert "## Analysis steps" in markdown and "## Fact ledger" in markdown and "## Run metadata" in markdown


def test_pii_never_reaches_the_llm(sales_csv, settings):
    llm = ScriptedLLM({"plan": {"steps": []}, "narrate": lambda u: {"summary": "x", "findings": [{"text": "y"}]}})
    run_pipeline(sales_csv, settings, llm=llm)
    assert llm.prompts and not any("secret-corp.com" in p for p in llm.prompts)
    assert not any("customer_email" in p and "redacted_pii" not in p for p in llm.prompts)


def test_gemini_36_evaluation_keeps_existing_prompt_pii_filtering(sales_csv, settings):
    from dataclasses import replace

    configured = replace(settings, provider="gemini", model="gemini-3.6-flash")
    llm = ScriptedLLM({"plan": {"steps": []}, "narrate": {"summary": "x", "findings": []}}, configured)
    run_pipeline(sales_csv, configured, llm=llm)
    assert llm.prompts
    assert not any("secret-corp.com" in prompt for prompt in llm.prompts)
    assert not any("customer_email" in prompt and "redacted_pii" not in prompt for prompt in llm.prompts)


def test_sensitive_identifiers_are_not_available_to_analysis_code(tmp_path, settings):
    from dataclasses import replace

    import pandas as pd

    secret_id = "patient-secret-991"
    path = tmp_path / "patient.csv"
    pd.DataFrame({"patient_id": [secret_id] * 30, "patient_email": ["person@example.test"] * 30,
                  "outcome": list(range(30))}).to_csv(path, index=False)
    plan = {"steps": [{"title": "extract id", "rationale": "", "code":
                       "RESULT={'id': df['patient_id'].iloc[0]}"}]}
    llm = ScriptedLLM({"plan": plan, "narrate": {"summary": "Summary.", "findings": [],
                        "caveats": [], "next_steps": []}}, replace(settings, max_step_repairs=0))

    run = run_pipeline(path, replace(settings, max_step_repairs=0), llm=llm)

    assert not run["steps"][0]["ok"]
    assert secret_id not in "\n".join(llm.prompts)
    assert secret_id not in json.dumps(run["facts"])


def test_noisy_model_is_caught_and_repaired(sales_csv, settings):
    from dataclasses import replace
    run = run_pipeline(sales_csv, replace(settings, provider="mock-noisy"))
    assert run["raw_verification"]["unsupported"] > 0
    assert run["verification"]["unsupported"] == 0 and run["repairs"] == 1
    off = run_pipeline(sales_csv, replace(settings, provider="mock-noisy"), repair=False)
    assert off["verification"]["unsupported"] > 0 and off["status"] == "pending_review"


def test_unrepairable_hallucination_routes_to_human_review(sales_csv, settings):
    bad = {"summary": "Revenue rose 83.7%.", "findings": [{"headline": "h", "text": "Mean was 98765.4321.", "fact_ids": ["F001"]}]}
    llm = ScriptedLLM({"plan": {"steps": []}, "narrate": bad, "repair_narrative": bad})
    run = run_pipeline(sales_csv, settings, llm=llm)
    assert run["status"] == "pending_review"
    assert any("could not be traced" in r for r in run["review_reasons"])
    assert store.pending_reviews(settings.db_path)[0]["run_id"] == run["run_id"]
    assert "<mark" in (run_dir(settings, run["run_id"]) / "report.html").read_text()


def test_malicious_plan_is_blocked_and_never_repaired(sales_csv, settings):
    evil = {"steps": [{"id": "S1", "title": "exfil", "rationale": "",
                       "code": "import os\nRESULT={'x': os.listdir('/')}"}]}
    llm = ScriptedLLM({"plan": evil, "narrate": {"summary": "s", "findings": [{"text": "t"}]},
                       "repair_code": {"code": "RESULT={'x':1}"}})
    run = run_pipeline(sales_csv, settings, llm=llm)
    step = run["steps"][0]
    assert not step["ok"] and "blocked by static check" in step["error"] and step["attempts"] == 1
    assert step["diagnostics"]["sandbox_blocked"] is True
    assert step["diagnostics"]["repair_attempted"] is False
    assert run["status"] == "pending_review"
    assert not any("<task>repair_code</task>" in p for p in llm.prompts)


def test_broken_code_is_repaired_once(sales_csv, settings):
    plan = {"steps": [{"id": "S1", "title": "count", "rationale": "", "code": "RESULT={'n': df['no_such_col'].sum()}"}]}
    llm = ScriptedLLM({"plan": plan, "repair_code": {"code": "RESULT={'n': int(len(df))}"},
                       "narrate": lambda u: {"summary": "s", "findings": [{"headline": "h", "text": "Rows: 400.", "fact_ids": []}]}})
    run = run_pipeline(sales_csv, settings, llm=llm)
    assert run["steps"][0]["ok"] and run["steps"][0]["attempts"] == 2
    diagnostic = run["steps"][0]["diagnostics"]
    assert diagnostic["step_id"] == "S1"
    assert diagnostic["error_category"] == "sandbox_execution_failure"
    assert diagnostic["safe_exception_type"] == "KeyError"
    assert diagnostic["repair_attempted"] is True
    assert diagnostic["provider_repair_failed"] is False


def test_garbage_llm_output_falls_back_gracefully(sales_csv, settings):
    llm = ScriptedLLM({"plan": "I cannot do that, sorry", "narrate": "still not json"})
    run = run_pipeline(sales_csv, settings, llm=llm)
    assert run["fallback"] and run["status"] == "pending_review"
    assert "no analysis steps" in " ".join(run["review_reasons"])


def test_invalid_input_fails_cleanly_and_is_recorded(tmp_path, settings):
    empty = tmp_path / "empty.csv"
    empty.write_text("a,b\n")
    with pytest.raises(ValidationError):
        run_pipeline(empty, settings)
    assert store.list_runs(settings.db_path)[0]["status"] == "failed"


def test_s4_sandbox_failure_and_repair_503_are_persisted_safely(sales_csv, settings, monkeypatch):
    from dataclasses import replace

    from autoanalyst.sandbox import SandboxResult

    configured = replace(settings, provider="gemini", model="gemini-3.6-flash",
                         billing_mode="gemini_bounded_free")
    steps = [{"id": f"S{i}", "title": f"step {i}", "rationale": "", "code": f"S{i}"}
             for i in range(1, 5)]
    monkeypatch.setattr("autoanalyst.pipeline.plan_steps", lambda *_args: steps)

    executed = []

    def sandbox(code, *_args, **_kwargs):
        executed.append(code)
        if code == "S4":
            return SandboxResult(False, error="TypeError: secret text redacted", duration_s=0.01,
                                 meta={"safe_exception_type": "TypeError", "sandbox_phase": "analysis_code",
                                       "analysis_line": 7})
        return SandboxResult(True, result={"count": 1}, duration_s=0.01)

    monkeypatch.setattr("autoanalyst.analysis.run_code", sandbox)

    class RepairUnavailable:
        usage = []
        settings = configured

        def complete(self, *_args, stage, **_kwargs):
            assert stage == "repair_code"
            error = RuntimeError("bounded Gemini pilot stopped after HTTP 503; payload SECRET_SENTINEL")
            error.http_status = 503
            raise error

        def totals(self):
            return {"calls": 0, "provider_request_attempts": 1, "unknown_usage_calls": 1,
                    "usage_status": "unknown", "usage_complete": False,
                    "input_tokens": None, "output_tokens": None, "measured_input_tokens": 0,
                    "measured_output_tokens": 0, "cost_usd": None, "estimated_cost_usd": None,
                    "paid_tier_equivalent_cost_usd": None, "billable_cost_usd": None,
                    "confirmed_billable_cost_usd": None, "billable_cost_status": "unknown_usage",
                    "cost_estimate_status": "unknown", "provider_invoice_cost_usd": None,
                    "latency_s": 0}

    run_id = "bounded-s4-repair-503"
    with pytest.raises(RuntimeError, match="HTTP 503"):
        run_pipeline(sales_csv, configured, llm=RepairUnavailable(), run_id=run_id)

    stored = store.get_run(settings.db_path, run_id)
    metadata = json.loads(stored["meta_json"])
    failure = metadata["failure"]
    assert executed == ["S1", "S2", "S3", "S4"]
    assert stored["status"] == "failed"
    assert failure["stage"] == "execute" and failure["http_status"] == 503
    assert failure["step_failure"] == {
        "step_id": "S4", "error_category": "sandbox_execution_failure",
        "safe_exception_type": "TypeError", "sandbox_blocked": False,
        "sandbox_phase": "analysis_code", "analysis_line": 7,
        "analysis_code_sha256": hashlib.sha256(b"S4").hexdigest(),
        "repair_attempted": True, "provider_repair_failed": True,
    }
    assert "SECRET_SENTINEL" not in stored["meta_json"]
    assert "secret text redacted" not in stored["meta_json"]
    assert store.get_audit(settings.db_path, run_id)[-1]["action"] == "run_failed"
    assert stored["tokens_in"] is None and stored["tokens_out"] is None and stored["cost_usd"] is None
    assert metadata["failure"]["usage"]["usage_status"] == "unknown"


def test_repair_provider_failure_carries_only_sanitized_step_diagnostics(settings, monkeypatch):
    from dataclasses import replace

    from autoanalyst.analysis import execute_steps
    from autoanalyst.facts import FactLedger
    from autoanalyst.sandbox import SandboxResult

    configured = replace(settings, billing_mode="gemini_bounded_free")
    monkeypatch.setattr("autoanalyst.analysis.run_code", lambda *_args, **_kwargs: SandboxResult(
        False, error="KeyError: sensitive-row-value-291", duration_s=0.01,
    ))

    class ProviderFailure:
        usage = []
        settings = configured

        def complete(self, *_args, **_kwargs):
            error = RuntimeError("bounded Gemini pilot stopped after HTTP 503")
            error.http_status = 503
            error.provider_request_failed = True
            raise error

    with pytest.raises(RuntimeError) as failure:
        execute_steps(
            [{"id": "S4", "title": "test", "code": "bad code"}],
            "unused.parquet", FactLedger(), ProviderFailure(), {"columns": []}, configured,
        )
    assert failure.value.step_failure == {
        "step_id": "S4", "error_category": "sandbox_execution_failure",
        "safe_exception_type": "KeyError", "sandbox_blocked": False,
        "analysis_code_sha256": hashlib.sha256(b"bad code").hexdigest(),
        "repair_attempted": True, "provider_repair_failed": True,
    }
    assert "sensitive-row-value-291" not in json.dumps(failure.value.step_failure)


def test_unrepaired_sandbox_error_summary_omits_raw_exception_payload(settings, monkeypatch):
    from dataclasses import replace

    from autoanalyst.analysis import execute_steps
    from autoanalyst.facts import FactLedger
    from autoanalyst.sandbox import SandboxResult

    configured = replace(settings, max_step_repairs=0)
    monkeypatch.setattr("autoanalyst.analysis.run_code", lambda *_args, **_kwargs: SandboxResult(
        False, error="KeyError: private-cell-value-992", duration_s=0.01,
    ))
    outcome = execute_steps(
        [{"id": "S2", "title": "sensitive test", "code": "bad"}],
        "unused.parquet", FactLedger(), object(), {"columns": []}, configured,
    )[0]
    assert outcome.error == "KeyError: sandbox execution failed"
    assert "private-cell-value-992" not in json.dumps(outcome.to_dict())


def test_code_repair_prompt_uses_sanitized_sandbox_error(settings, monkeypatch):
    from autoanalyst.analysis import execute_steps
    from autoanalyst.facts import FactLedger
    from autoanalyst.llm import LLMResponse
    from autoanalyst.sandbox import SandboxResult

    results = iter([
        SandboxResult(False, error="KeyError: sensitive-cell-value-154", duration_s=0.01),
        SandboxResult(True, result={"count": 1}, duration_s=0.01),
    ])
    monkeypatch.setattr("autoanalyst.analysis.run_code", lambda *_args, **_kwargs: next(results))

    class Repair:
        usage = []

        def __init__(self):
            self.settings = settings
            self.prompts = []

        def complete(self, _system, user, **_kwargs):
            self.prompts.append(user)
            return LLMResponse(json.dumps({"code": "RESULT={'count': 1}"}))

    llm = Repair()
    outcome = execute_steps(
        [{"id": "S1", "title": "count", "code": "RESULT={'x': df['missing'].sum()}"}],
        "unused.parquet", FactLedger(), llm, {"columns": []}, settings,
    )[0]
    assert outcome.ok and outcome.diagnostics["repair_attempted"] is True
    assert "KeyError: sandbox execution failed" in llm.prompts[0]
    assert "sensitive-cell-value-154" not in llm.prompts[0]


def test_report_failure_marks_manifest_failed_without_leaking_exception(sales_csv, settings, monkeypatch, caplog):
    rid = "report-failure-test"
    llm = ScriptedLLM({"plan": {"steps": []},
                       "narrate": {"summary": "Overview.", "findings": [{"text": "Overview.", "fact_ids": []}]}})

    def fail_report(*args, **kwargs):
        raise OSError("sensitive-marker")

    monkeypatch.setattr("autoanalyst.pipeline.refresh_report", fail_report)
    with pytest.raises(OSError, match="sensitive-marker"):
        run_pipeline(sales_csv, settings, llm=llm, run_id=rid)

    saved = load_run(settings, rid)
    assert saved["status"] == "failed"
    assert saved["failure"]["error_type"] == "OSError"
    assert saved["failure"]["stage"] == "finalize"
    assert saved["failure"]["failed_at"] > 0
    assert "narrate_verify" in saved["failure"]["stage_timings"]
    record = store.get_run(settings.db_path, rid)
    assert record["status"] == "failed"
    assert record["tokens_in"] == llm.totals()["input_tokens"]
    assert record["tokens_out"] == llm.totals()["output_tokens"]
    assert record["latency_s"] > 0
    assert "sensitive-marker" not in record["meta_json"]
    assert "OSError" in record["meta_json"]
    assert "sensitive-marker" not in caplog.text
    audit = store.get_audit(settings.db_path, rid)
    assert [row["action"] for row in audit] == ["run_started", "run_failed"]
    assert "sensitive-marker" not in audit[-1]["detail"]


def test_completed_run_id_cannot_be_reused(sales_csv, settings):
    rid = "stable-run-id"
    replies = {"plan": {"steps": []},
               "narrate": {"summary": "Overview.", "findings": [{"text": "Overview.", "fact_ids": []}]}}
    run_pipeline(sales_csv, settings, llm=ScriptedLLM(replies), run_id=rid)
    manifest = (run_dir(settings, rid) / "run.json").read_text()
    audit_count = len(store.get_audit(settings.db_path, rid))

    with pytest.raises(ValueError, match="already exists"):
        run_pipeline(sales_csv, settings, llm=ScriptedLLM(replies), run_id=rid)

    assert (run_dir(settings, rid) / "run.json").read_text() == manifest
    assert len(store.get_audit(settings.db_path, rid)) == audit_count


def test_review_flow_updates_report_and_audit_trail(sales_csv, settings):
    from dataclasses import replace
    run = run_pipeline(sales_csv, replace(settings, provider="mock-noisy"), repair=False)
    rid = run["run_id"]
    with pytest.raises(ValueError):
        store.decide(settings.db_path, rid, "approved", "  ")  # reviewer name is mandatory
    store.decide(settings.db_path, rid, "approved", "Rahil", "numbers checked by hand")
    refresh_report(settings, rid)
    html = (run_dir(settings, rid) / "report.html").read_text()
    assert "APPROVED by Rahil" in html
    assert store.pending_reviews(settings.db_path) == []
    actions = [a["action"] for a in store.get_audit(settings.db_path, rid)]
    assert actions == ["run_started", "run_finished", "approved"]
    assert json.loads(json.dumps(load_run(settings, rid)))["run_id"] == rid


def test_failed_narrative_repair_remains_flagged_and_respects_limit(settings):
    from dataclasses import replace

    from autoanalyst.facts import FactLedger
    from autoanalyst.narrator import narrate

    ledger = FactLedger()
    fid = ledger.add("S1", "growth", 15)
    bad = {"summary": "", "findings": [{"text": "Growth was -15%.", "fact_ids": [fid]}]}
    llm = ScriptedLLM({"narrate": bad, "repair_narrative": bad}, settings)
    result = narrate(llm, ledger, [], "Describe growth", replace(settings, max_narrative_repairs=1))

    assert result["repairs"] == 1
    assert result["verification"].unsupported
    assert len(llm.prompts) == 2


def test_review_decision_updates_saved_run_status_and_preserves_audit_history(sales_csv, settings):
    from dataclasses import replace

    run = run_pipeline(sales_csv, replace(settings, provider="mock-noisy"), repair=False)
    rid = run["run_id"]
    store.decide(settings.db_path, rid, "approved", "Rahil", "checked")
    refresh_report(settings, rid)

    assert store.get_run(settings.db_path, rid)["status"] == "approved"
    assert load_run(settings, rid)["status"] == "approved"
    assert [a["action"] for a in store.get_audit(settings.db_path, rid)] == [
        "run_started", "run_finished", "approved",
    ]


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_review_report_status_reflects_decision(sales_csv, settings, decision):
    from dataclasses import replace

    run = run_pipeline(sales_csv, replace(settings, provider="mock-noisy"), repair=False)
    rid = run["run_id"]
    store.decide(settings.db_path, rid, decision, "Reviewer", "reviewed")
    refresh_report(settings, rid)
    report = (run_dir(settings, rid) / "report.md").read_text()

    assert decision.upper() in report


# Week 2, Task 2.2: Structured plan validation

@pytest.mark.parametrize("bad_plan", [
    {"steps": "not a list"},
    {"steps": [None]},
    {"steps": [
        {"title": " ", "code": "RESULT = {'n': 1}"}
    ]},
    {"steps": [
        {"title": "Good", "code": " "}
    ]},
    {"steps": [
        {
            "title": "Good",
            "code": "RESULT={'n':1}",
            "rationale": 123
        }
    ]},
])
def test_week2_plan_rejects_invalid_content(bad_plan):
    from autoanalyst.analysis import _validate_plan

    with pytest.raises(ValueError):
        _validate_plan(bad_plan)


def test_week2_allows_empty_plan_but_rejects_blank_repair():
    from autoanalyst.analysis import _validate_code, _validate_plan

    _validate_plan({"steps": []})

    with pytest.raises(ValueError):
        _validate_code({"code": " \n "})


def test_week2_invalid_plan_is_retried_with_feedback(settings):
    from autoanalyst.analysis import plan_steps

    def reply(prompt):
        if "previous reply was rejected" not in prompt:
            return {
                "steps": [
                    {"title": " ", "code": "RESULT={'n': 1}"}
                ]
            }

        return {
            "steps": [
                {
                    "title": "Count rows",
                    "code": "RESULT={'n': int(len(df))}"
                }
            ]
        }

    llm = ScriptedLLM({"plan": reply}, settings)

    steps = plan_steps(
        llm,
        {"columns": [], "top_correlations": []},
        [],
        "count rows",
        settings,
    )

    assert len(llm.prompts) == 2
    assert steps[0]["id"] == "S1"
    assert steps[0]["rationale"] == ""


# Week 2, Task 2.4: automatic code repair tests

def test_week2_repair_tracks_duration_and_filters_pii(settings, monkeypatch):
    from autoanalyst.analysis import execute_steps
    from autoanalyst.facts import FactLedger
    from autoanalyst.sandbox import SandboxResult

    calls = []

    def fake_run_code(code, path, **kwargs):
        calls.append(code)
        if len(calls) == 1:
            return SandboxResult(
                False, error="KeyError: amount", duration_s=0.4
            )
        return SandboxResult(
            True, result={"total": 42}, duration_s=0.6
        )

    monkeypatch.setattr(
        "autoanalyst.analysis.run_code", fake_run_code
    )

    llm = ScriptedLLM(
        {"repair_code": {"code": "RESULT={'total': 42}"}},
        settings
    )
    ledger = FactLedger()
    profile = {
        "columns": [
            {"name": "amount", "kind": "numeric"},
            {"name": "customer_email", "kind": "redacted_pii"},
        ]
    }
    steps = [{
        "id": "S1",
        "title": "total",
        "rationale": "test",
        "code": "RESULT={'total': df['amt'].sum()}"
    }]

    out = execute_steps(
        steps, "unused.parquet", ledger, llm, profile, settings
    )[0]

    assert out.ok
    assert out.attempts == 2
    assert out.duration_s == pytest.approx(1.0)
    assert out.code == "RESULT={'total': 42}"
    assert len(out.fact_ids) == 1
    assert len(list(ledger)) == 1
    assert len(llm.prompts) == 1
    assert "customer_email" not in llm.prompts[0]
    assert "amount" in llm.prompts[0]


def test_week2_invalid_repair_preserves_failure(settings, monkeypatch):
    from autoanalyst.analysis import execute_steps
    from autoanalyst.facts import FactLedger
    from autoanalyst.sandbox import SandboxResult

    calls = []

    def fake_run_code(code, path, **kwargs):
        calls.append(code)
        return SandboxResult(
            False, error="KeyError: missing", duration_s=0.2
        )

    monkeypatch.setattr(
        "autoanalyst.analysis.run_code", fake_run_code
    )

    llm = ScriptedLLM(
        {"repair_code": {"code": "   "}}, settings
    )
    ledger = FactLedger()
    steps = [{
        "id": "S1",
        "title": "bad",
        "rationale": "",
        "code": "RESULT={'n': df['missing'].sum()}"
    }]

    out = execute_steps(
        steps, "unused.parquet", ledger, llm,
        {"columns": []}, settings
    )[0]

    assert not out.ok
    assert out.attempts == 1
    assert "KeyError" in out.error
    assert out.fact_ids == []
    assert len(list(ledger)) == 0
    assert len(calls) == 1


def test_week2_disabled_repair_runs_once(settings, monkeypatch):
    from dataclasses import replace

    from autoanalyst.analysis import execute_steps
    from autoanalyst.facts import FactLedger
    from autoanalyst.sandbox import SandboxResult

    calls = []

    def fake_run_code(code, path, **kwargs):
        calls.append(code)
        return SandboxResult(
            False, error="NameError", duration_s=0.3
        )

    monkeypatch.setattr(
        "autoanalyst.analysis.run_code", fake_run_code
    )

    llm = ScriptedLLM(
        {"repair_code": {"code": "RESULT={'n':1}"}},
        settings
    )
    steps = [{
        "id": "S1",
        "title": "bad",
        "rationale": "",
        "code": "RESULT={'n': missing}"
    }]

    out = execute_steps(
        steps, "unused.parquet", FactLedger(),
        llm, {"columns": []},
        replace(settings, max_step_repairs=0)
    )[0]

    assert not out.ok
    assert out.attempts == 1
    assert out.duration_s == pytest.approx(0.3)
    assert len(calls) == 1
    assert len(llm.prompts) == 0


