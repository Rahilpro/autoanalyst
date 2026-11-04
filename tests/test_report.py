from autoanalyst.report import render_html, render_markdown


def report_run(**updates):
    run = {
        "run_id": "20261024-120000-abcdef",
        "dataset": "sales.csv",
        "goal": "Compare regional revenue.",
        "provider": "mock",
        "model": "mock-analyst-1",
        "status": "pending_review",
        "review_reasons": ["verification warnings"],
        "profile": {"rows": 10, "cols": 2},
        "narrative": {
            "summary": "Revenue was 1,250.",
            "findings": [{"headline": "Revenue", "text": "Revenue was 1,250.", "fact_ids": ["F001"]}],
            "caveats": ["Small sample."],
            "next_steps": ["Collect more data."],
        },
        "verification": {
            "grounded": 1, "weak": 1, "unsupported": 1, "total": 3, "score": 2 / 3,
            "checks": [
                {"section": "summary", "status": "unsupported", "text": "999.5", "fact_id": None,
                 "note": "no matching fact"},
                {"section": "finding 1", "status": "weak", "text": "1,250", "fact_id": "F001",
                 "note": "citation missing or incorrect"},
            ],
            "bad_refs": ["finding 1: F999"],
            "semantic_checks": [
                {"section": "finding 1", "status": "supported", "text": "Claim A", "note": "matched", "fact_ids": ["F001"]},
                {"section": "finding 1", "status": "contradicted", "text": "Claim B", "note": "opposite", "fact_ids": ["F001"]},
                {"section": "finding 1", "status": "uncertain", "text": "Claim C", "note": "ambiguous", "fact_ids": []},
            ],
        },
        "facts": [{"id": "F001", "source": "S1", "description": "regional revenue | East", "value": 1250}],
        "steps": [{"id": "S1", "title": "Regional revenue", "ok": True, "error": None,
                   "rationale": "Compute revenue by region.", "code": "RESULT={'revenue': 1250}"}],
        "issues": [{"message": "Two rows had missing region values."}],
        "charts": [],
        "repairs": 0,
        "usage": {"calls": 2, "input_tokens": 100, "output_tokens": 50, "cost_usd": 0.01, "latency_s": 1.2},
        "stage_timings": {"total": 2.5, "execute": 0.5},
    }
    run.update(updates)
    return run


def test_markdown_has_goal_fact_to_step_trace_and_run_metadata(tmp_path):
    run = report_run()
    html = render_html(run, None, tmp_path)
    markdown = render_markdown(run, None, tmp_path)

    for output in (html, markdown):
        assert run["dataset"] in output
        assert run["run_id"] in output
        assert run["goal"] in output
        assert "mock-analyst-1" in output
        assert "F001" in output and "1,250" in output and "S1" in output
        assert "1,250" in output
        assert "0.01" in output or "$0.0100" in output

    assert "Compute revenue by region." in markdown
    assert "RESULT={'revenue': 1250}" in markdown
    assert "Rows: 10" in markdown
    assert "Two rows had missing region values." in markdown
    assert "regional revenue \\| East" in markdown


def test_reports_show_warnings_semantic_limits_and_safe_review_state(tmp_path):
    run = report_run()
    html = render_html(run, None, tmp_path)
    markdown = render_markdown(run, None, tmp_path)

    for output in (html, markdown):
        assert "finding 1: F999" in output
        assert "999.5" in output and "unsupported" in output
        assert "weakly grounded" in output or "weak" in output
        assert "supported" in output and "contradicted" in output and "uncertain" in output
        assert "does not establish complete factual correctness" in output
        assert "pending human review" in output.lower()
        assert "narrative text is model-generated" in output.lower()
        assert "sandbox-executed" in output
        assert "row-level provenance is not recorded" in output
        assert "human approval records a reviewer decision" in output.lower()

    completed = report_run(status="completed", review_reasons=[])
    assert "auto-approved" not in render_markdown(completed, None, tmp_path).lower()
    reviewless_approved = report_run(status="approved")
    reviewless_html = render_html(reviewless_approved, None, tmp_path)
    assert "APPROVED by" not in reviewless_html
    assert "approved" not in reviewless_html.lower()
    failed = report_run(status="failed")
    assert "not approved" in render_markdown(failed, None, tmp_path).lower()


def test_reports_explain_missing_charts_empty_findings_and_failed_steps(tmp_path):
    run = report_run(
        narrative={"summary": "", "findings": [], "caveats": [], "next_steps": []},
        charts=[{"step_id": "S1", "file": "charts/missing.png", "title": "Revenue trend"}],
        steps=[{"id": "S2", "title": "Trend", "ok": False, "error": "execution failed",
                "rationale": "Inspect trend.", "code": "raise RuntimeError()"}],
        issues=[{"message": "A validation warning."}],
    )
    html = render_html(run, None, tmp_path)
    markdown = render_markdown(run, None, tmp_path)

    for output in (html, markdown):
        assert "No narrative findings were produced" in output
        assert "Revenue trend" in output
        assert "chart unavailable" in output.lower()
        assert "execution failed" in output
        assert "A validation warning." in output


def test_fact_and_step_references_navigate_to_matching_evidence_in_both_formats(tmp_path):
    run = report_run(
        narrative={"summary": "", "findings": [
            {"headline": "One", "text": "Uses two facts.", "fact_ids": ["F001", "F002"]},
            {"headline": "Two", "text": "Reuses one fact.", "fact_ids": ["F001"]},
        ], "caveats": [], "next_steps": []},
        facts=[
            {"id": "F001", "source": "S1", "description": "Revenue East", "value": 1250},
            {"id": "F002", "source": "S2", "description": "Revenue West", "value": 1400},
        ],
        steps=[
            {"id": "S1", "title": "East revenue", "ok": True, "error": "", "rationale": "Group East.", "code": "RESULT={}"},
            {"id": "S2", "title": "West revenue", "ok": True, "error": "", "rationale": "Group West.", "code": "RESULT={}"},
        ],
    )
    html = render_html(run, None, tmp_path)
    markdown = render_markdown(run, None, tmp_path)

    assert html.count('href="#fact-F001"') >= 2
    assert 'id="fact-F001"' in html and 'id="fact-F002"' in html
    assert 'href="#step-S1"' in html and 'id="step-S1"' in html
    assert markdown.count("[F001](#fact-F001)") == 2
    assert "[F002](#fact-F002)" in markdown
    assert "[S1](#step-S1)" in markdown and '<a id="step-S1"></a>' in markdown


def test_missing_or_invalid_evidence_is_labeled_without_creating_links(tmp_path):
    run = report_run(
        narrative={"summary": "", "findings": [
            {"headline": "Unknown", "text": "This cited fact is absent.", "fact_ids": ["F999"]},
            {"headline": "Uncited", "text": "No source was provided.", "fact_ids": []},
        ], "caveats": [], "next_steps": []},
        facts=[{"id": "F001", "source": "S2", "description": "Persisted value", "value": 17}],
        steps=[{"id": "S1", "title": "Other step", "ok": False, "error": "execution failed",
                "rationale": "", "code": "RESULT={}"}],
    )
    html = render_html(run, None, tmp_path)
    markdown = render_markdown(run, None, tmp_path)

    for output in (html, markdown):
        assert "F999" in output and "evidence unavailable" in output
        assert "No fact IDs cited" in output
        assert "S2" in output and "step details unavailable" in output
        assert "source step failed; computed output unavailable" not in output  # F001 has no S2 record.
        assert "Invalid fact reference" in output
        assert 'href="#fact-F999"' not in output
        assert "#fact-F999" not in output


def test_html_escapes_untrusted_finding_fact_and_step_text(tmp_path):
    payload = '<img src=x onerror="alert(1)">'
    run = report_run(
        narrative={"summary": payload, "findings": [
            {"headline": payload, "text": payload, "fact_ids": ["F001"]}], "caveats": [], "next_steps": []},
        facts=[{"id": "F001", "source": "S1", "description": payload, "value": 5}],
        steps=[{"id": "S1", "title": payload, "ok": True, "error": "", "rationale": payload, "code": payload}],
    )
    html = render_html(run, None, tmp_path)

    assert payload not in html
    assert "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in html


def test_review_notes_are_safe_in_html_and_markdown_reports(tmp_path):
    import html

    payload = '<script>alert("review")</script>'
    run = report_run(status="approved")
    review = {"status": "approved", "reviewer": "Reviewer", "comment": payload, "updated_at": 1}

    html_report = render_html(run, review, tmp_path)
    markdown_report = render_markdown(run, review, tmp_path)

    assert payload not in html_report
    assert payload not in markdown_report
    assert html.escape(payload) in html_report
    assert html.escape(payload) in markdown_report


def test_failed_source_step_is_disclosed_for_any_persisted_fact(tmp_path):
    run = report_run(
        facts=[{"id": "F001", "source": "S1", "description": "Persisted value", "value": 17}],
        steps=[{"id": "S1", "title": "Failed source", "ok": False, "error": "execution failed",
                "rationale": "", "code": "RESULT={}"}],
    )
    html = render_html(run, None, tmp_path)
    markdown = render_markdown(run, None, tmp_path)

    assert "source step failed; computed output unavailable" in html
    assert "source step failed; computed output unavailable" in markdown


def test_reports_render_unknown_usage_without_turning_it_into_zero(tmp_path):
    run = report_run(usage={"calls": 2, "input_tokens": None, "output_tokens": None,
                            "cost_usd": None, "latency_s": 20, "usage_status": "incomplete"})
    html = render_html(run, None, tmp_path)
    markdown = render_markdown(run, None, tmp_path)
    for output in (html, markdown):
        assert "unknown" in output.lower()
        assert "incomplete" in output.lower()
        assert "$0.0000" not in output


def test_html_dashboard_is_light_accessible_interactive_and_preserves_report_data(tmp_path):
    run = report_run(
        charts=[{"step_id": "S1", "file": "charts/revenue.png", "title": "Revenue by region"}],
    )
    (tmp_path / "charts").mkdir()
    (tmp_path / "charts" / "revenue.png").write_bytes(b"png-fixture")
    html = render_html(run, None, tmp_path)

    for section in (
        "overview", "key-findings", "data-quality", "analysis-steps", "visualizations",
        "verification", "review-limitations", "run-details",
    ):
        assert f'id="{section}"' in html
    for label in (
        "Overview", "Key Findings", "Data Quality", "Analysis Steps", "Visualizations",
        "Verification", "Review &amp; Limitations", "Run Details",
    ):
        assert label in html

    assert "#F8FAFC" in html and "#FFFFFF" in html and "#0F172A" in html
    assert "prefers-color-scheme:dark" not in html
    assert "@media print" in html and "prefers-reduced-motion" in html
    assert "type='search'" in html and "data-searchable" in html
    assert "scrollIntoView" in html and "back-to-top" in html
    assert "<details" in html and "<summary" in html
    assert "Revenue was 1,250." in html
    assert "Small sample." in html and "Collect more data." in html
    assert "pending human review" in html.lower()
    assert "Claim A" in html and "Claim B" in html and "Claim C" in html
    assert "<dt>Grounded</dt><dd>1" in html and "<dt>Weak</dt><dd>1" in html
    assert "Revenue by region" in html
    assert "src='data:image/png;base64," in html
    assert "Numeric grounding does not establish complete factual correctness." in html
    assert "No independent factual accuracy score is recorded for this run." in html
