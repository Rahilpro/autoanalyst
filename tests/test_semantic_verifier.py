import json
import re

import pytest

from autoanalyst.analysis import _register_facts
from autoanalyst.facts import FactLedger
from autoanalyst.pipeline import run_dir, run_pipeline
from autoanalyst.verifier import verify_narrative
from conftest import ScriptedLLM


def grouped_ledger(metric="mean_revenue_by_region", entities=("East", "West")):
    ledger = FactLedger()
    _register_facts("S1", "Segments", {metric: dict(zip(entities, (100, 200), strict=True))}, ledger)
    return ledger


def verify(text, ledger=None, ids=None):
    ledger = ledger if ledger is not None else grouped_ledger()
    return verify_narrative({"summary": "", "findings": [{
        "text": text, "fact_ids": ids if ids is not None else [f.id for f in ledger],
    }]}, ledger)


@pytest.mark.parametrize("metric,entities", [
    ("mean_revenue_by_region", ("East", "West")),
    ("mean_price_by_category", ("Home", "Apparel")),
])
def test_wrong_entity_has_correct_magnitude_but_semantic_contradiction(metric, entities):
    rep = verify(f"{metric} [{entities[0]}] was 200.", grouped_ledger(metric, entities))
    assert rep.score == 1  # Numeric grounding remains a separate measurement.
    assert rep.semantic_issues[0].status == "contradicted"
    assert rep.semantic_issues[0].fact_ids == ["F001"]


@pytest.mark.parametrize("text,status", [
    ("mean_revenue_by_region [East] was 100.", "supported"),
    ("mean_revenue_by_region for East was 100.", "supported"),
    ("mean_revenue_by_region [East] is lower than mean_revenue_by_region [West].", "supported"),
    ("mean_revenue_by_region [West] is higher than mean_revenue_by_region [East].", "supported"),
    ("mean_revenue_by_region [East] is higher than mean_revenue_by_region [West].", "contradicted"),
    ("mean_revenue_by_region [West] is lower than mean_revenue_by_region [East].", "contradicted"),
    ("East did better than West.", "uncertain"),
    ("East had revenue of 200.", "uncertain"),
    ("mean_revenue_by_region [East] was not 100.", "uncertain"),
    ("mean_revenue_by_region [East] was 100, unlike West.", "uncertain"),
    ("mean_revenue_by_region [Unknown] was 200.", "uncertain"),
])
def test_narrow_claim_grammar_does_not_certify_paraphrases_or_negations(text, status):
    rep = verify(text)
    assert [c.status for c in rep.semantic_checks] == [status]
    assert bool(rep.semantic_issues) == (status != "supported")


def test_missing_citations_and_ambiguous_duplicate_metrics_need_review():
    assert verify("mean_revenue_by_region [East] was 100.", ids=[]).semantic_issues
    ledger = grouped_ledger()
    _register_facts("S2", "Other period", {"mean_revenue_by_region": {"East": 300}}, ledger)
    assert verify("mean_revenue_by_region [East] was 100.", ledger).semantic_issues[0].status == "uncertain"
    assert not verify("Segments | mean_revenue_by_region [East] was 100.", ledger, ["F001"]).semantic_issues


def test_incomplete_or_incompatible_comparison_evidence_is_uncertain():
    text = "mean_revenue_by_region [East] is lower than mean_revenue_by_region [West]."
    assert verify(text, ids=["F001"]).semantic_issues[0].status == "uncertain"
    ledger = grouped_ledger()
    _register_facts("S2", "Other measure", {"total_revenue": {"West": 200}}, ledger)
    assert verify("mean_revenue_by_region [East] is lower than total_revenue [West].", ledger).semantic_issues[0].status == "uncertain"
    legacy = FactLedger()
    legacy.add("S1", "Segments | mean_revenue_by_region [East]", 100)
    legacy.add("S1", "Segments | mean_revenue_by_region [West]", 200)
    assert verify(text, legacy).semantic_issues[0].status == "uncertain"


def test_semantics_preserve_rounding_signed_values_and_fact_roundtrip():
    ledger = FactLedger()
    _register_facts("S1", "Shares", {"share": {"East": -0.1521, "West": 0.15}}, ledger)
    loaded = FactLedger.from_list(json.loads(json.dumps(ledger.to_list())))
    assert not verify("share [East] was -15.21%.", loaded).semantic_issues
    assert verify("share [East] was +15.21%.", loaded).semantic_issues[0].status == "contradicted"
    assert not verify("share [East] is lower than share [West].", loaded).semantic_issues


def test_qualifiers_ties_and_entity_punctuation_are_not_misread():
    ledger = grouped_ledger(entities=("North-East", "West (EU)"))
    assert not verify("mean_revenue_by_region [North-East] is lower than mean_revenue_by_region [West (EU)].", ledger).semantic_issues
    assert verify("mean_revenue_by_region [North-East] is not lower than mean_revenue_by_region [West (EU)].", ledger).semantic_issues
    tied = FactLedger()
    _register_facts("S1", "Ties", {"revenue": {"East": 100, "West": 100}}, tied)
    assert verify("revenue [East] is higher than revenue [West].", tied).semantic_issues[0].status == "contradicted"


def test_same_metric_from_different_steps_is_not_assumed_comparable():
    ledger = FactLedger()
    _register_facts("S1", "Period A", {"revenue": {"East": 100}}, ledger)
    _register_facts("S2", "Period B", {"revenue": {"West": 200}}, ledger)
    assert verify("revenue [East] is lower than revenue [West].", ledger).semantic_issues[0].status == "uncertain"


@pytest.mark.parametrize("summary,status", [
    ("The dataset contains 400 rows and 8 columns.", "supported"),
    ("The dataset contains 400 rows and 7 columns.", "contradicted"),
    ("The dataset contains 8 rows and 400 columns.", "contradicted"),
    ("There were many more rows than before.", "uncertain"),
])
def test_summary_dimensions_are_bound_to_their_specific_profile_facts(summary, status):
    ledger = FactLedger()
    ledger.add("profile", "Number of rows", 400)
    ledger.add("profile", "Number of columns", 8)
    rep = verify_narrative({"summary": summary, "findings": []}, ledger)
    assert [c.status for c in rep.semantic_checks] == [status]


@pytest.mark.parametrize("section", ["headline", "caveats", "next_steps"])
def test_explicit_semantic_claims_in_other_sections_are_not_silently_certified(section):
    text = "mean_revenue_by_region [East] is higher than mean_revenue_by_region [West]."
    narrative = {"summary": "", "findings": [{
        "text": "mean_revenue_by_region [East] was 100.", "fact_ids": ["F001", "F002"],
    }]}
    if section == "headline":
        narrative["findings"][0]["headline"] = text
    else:
        narrative[section] = [text]
    assert verify_narrative(narrative, grouped_ledger()).semantic_issues


def test_ordinary_caveats_and_recommendations_are_not_comparative_claims():
    rep = verify_narrative({"summary": "", "findings": [],
        "caveats": ["Findings describe associations and do not establish causes."],
        "next_steps": ["Validate differences with domain experts."],
    }, grouped_ledger())
    assert not rep.semantic_issues


def test_legacy_fact_rows_load_without_new_metadata():
    ledger = FactLedger.from_list([{"id": "F001", "source": "S1", "description": "total", "value": 100}])
    assert ledger.get("F001").metric is None
    assert ledger.get("F001").entity is None
    assert not verify("total was 100.", ledger).semantic_issues


@pytest.mark.parametrize("text,needs_review", [
    ("mean_revenue_by_region [East] was 200.", True),
    ("mean_revenue_by_region [East] is higher than mean_revenue_by_region [West].", True),
    ("East did better than West.", True),
    ("mean_revenue_by_region [East] was 100.", False),
])
def test_semantic_review_routing_and_reports(sales_csv, settings, text, needs_review):
    def narrative(prompt):
        ids = re.findall(r"^(F\d+) \[S1\]", prompt, re.M)
        return {"summary": "", "findings": [{"headline": "Segments", "text": text, "fact_ids": ids}]}

    llm = ScriptedLLM({
        "plan": {"steps": [{"title": "Segments", "code": "RESULT={'mean_revenue_by_region': {'East': 100, 'West': 200}}"}]},
        "narrate": narrative,
    }, settings)
    run = run_pipeline(sales_csv, settings, llm=llm)
    assert run["verification"]["score"] == 1
    assert run["needs_review"] == needs_review
    assert run["status"] == ("pending_review" if needs_review else "completed")
    assert any("semantic" in reason for reason in run["review_reasons"]) == needs_review
    assert run["verification"]["semantic_checks"]
    for name in ("report.html", "report.md"):
        report = (run_dir(settings, run["run_id"]) / name).read_text()
        assert "Semantic verification" in report
        assert ("uncertain" in report or "contradicted" in report) == needs_review
