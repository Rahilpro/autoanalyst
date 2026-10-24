import pytest

from autoanalyst.facts import FactLedger
from autoanalyst.verifier import check_text, extract_numbers, verify_narrative


def ledger():
    led = FactLedger()
    led.add("S1", "mean revenue", 1234.5678)  # F001
    led.add("S1", "correlation", -0.4521)  # F002
    led.add("S1", "share as fraction", 0.123)  # F003
    led.add("S1", "total", 2_340_000)  # F004
    return led


def status(text, cited=None):
    return [c.status for c in check_text(text, "t", ledger(), cited)]


def test_rounding_is_tolerated_but_wrong_numbers_are_not():
    assert status("Revenue averaged 1,234.57.", ["F001"]) == ["grounded"]
    assert status("Revenue averaged about 1,235.", ["F001"]) == ["grounded"]
    assert status("Revenue averaged 1,300.", ["F001"]) == ["unsupported"]


def test_units_and_scaling():
    assert status("The share was 12.3% of orders.", ["F003"]) == ["grounded"]
    assert status("Total was $2.34M.", ["F004"]) == ["grounded"]
    assert status("Total was 2.4M.", ["F004"]) == ["unsupported"]


def test_uncited_but_real_number_is_weak_not_unsupported():
    assert status("Mean was 1,234.57.", []) == ["weak"]
    assert status("Mean was 1,234.57.", ["F002"]) == ["weak"]  # cites the wrong fact


def test_sign_flip_is_surfaced():
    (c,) = check_text("Correlation was 0.45.", "t", ledger(), ["F002"])
    assert c.status == "unsupported" and "sign" in c.note


@pytest.mark.parametrize("value", [15, 0.15])
def test_opposite_sign_percent_is_unsupported_and_lowers_score(value):
    led = FactLedger()
    fid = led.add("S1", "growth", value)
    rep = verify_narrative({"summary": "", "findings": [
        {"text": "Growth was -15%.", "fact_ids": [fid]}
    ]}, led)
    assert len(rep.unsupported) == 1
    assert rep.count("weak") == 0
    assert rep.score == 0
    assert rep.unsupported[0].fact_id == fid
    assert "sign differs" in rep.unsupported[0].note


@pytest.mark.parametrize("value,text", [
    (15, "+15%"), (-15, "-15%"), (-0.15, "-15%"),
    (-0.4521, "-0.45"), (-1234.5678, "-1,234.57"),
    (0.15, "15%"), (-0.15, "−15%"),
])
def test_correct_signed_matches_remain_supported(value, text):
    led = FactLedger()
    fid = led.add("S1", "value", value)
    (check,) = check_text(f"Value was {text}.", "t", led, [fid])
    assert check.status == "grounded"


def test_exact_signed_match_takes_precedence_over_opposite_sign():
    led = FactLedger()
    positive = led.add("S1", "gain", 15)
    negative = led.add("S2", "loss", -15)
    (check,) = check_text("Change was -15%.", "t", led, [positive])
    assert check.status == "weak"
    assert check.fact_id == negative


@pytest.mark.parametrize("repaired_text,unsupported", [
    ("Growth was +15%.", 0), ("Growth was -15%.", 1),
])
def test_sign_mismatch_triggers_narrative_repair(settings, repaired_text, unsupported):
    from autoanalyst.narrator import narrate
    from conftest import ScriptedLLM

    led = FactLedger()
    fid = led.add("S1", "growth percent", 15)

    def narrative(text):
        return {"summary": "", "findings": [{"text": text, "fact_ids": [fid]}]}

    llm = ScriptedLLM({
        "narrate": narrative("Growth was -15%."),
        "repair_narrative": narrative(repaired_text),
    }, settings)
    result = narrate(llm, led, [], "Describe growth", settings)
    assert len(result["raw_verification"].unsupported) == 1
    assert result["repairs"] == 1
    assert len(llm.prompts) == 2
    assert len(result["verification"].unsupported) == unsupported
    assert result["verification"].score == 1 - unsupported


def test_repair_cannot_swap_one_unsupported_claim_for_another(settings):
    from autoanalyst.narrator import narrate
    from conftest import ScriptedLLM

    led = FactLedger()
    fid = led.add("S1", "growth", 15)
    initial = {"summary": "", "findings": [{"text": "Growth was -15%.", "fact_ids": [fid]}]}
    replacement = {"summary": "", "findings": [{"text": "Growth was -16%.", "fact_ids": [fid]}]}
    llm = ScriptedLLM({"narrate": initial, "repair_narrative": replacement}, settings)

    result = narrate(llm, led, [], "Describe growth", settings)

    assert result["repairs"] == 1
    assert result["narrative"]["findings"][0]["text"] == "Growth was -15%."
    assert result["verification"].unsupported


def test_years_dates_small_ints_and_fact_refs_are_ignored():
    checks = check_text("In 2024-05-01 there were 3 regions, Q3 of 2023, see [F001].", "t", ledger())
    assert all(c.status == "ignored" for c in checks) or checks == []


def test_invented_percent_change_is_flagged():
    assert "unsupported" in status("Revenue grew 47.3% year over year.", ["F001"])


def test_extract_numbers_handles_negative_and_commas():
    vals = [v for _, v, *_ in extract_numbers("fell from 1,200 to -3.5")]
    assert vals == [1200.0, -3.5]


def test_verify_narrative_reports_bad_refs_and_score():
    nar = {"summary": "There are 400 rows.", "findings": [
        {"headline": "A", "text": "Mean 1,234.57 and 999.99.", "fact_ids": ["F001", "F999"]}],
        "caveats": [], "next_steps": []}
    rep = verify_narrative(nar, ledger())
    assert rep.bad_refs == ["finding 1: F999"]
    assert [c.status for c in rep.checks if c.section == "finding 1"] == ["grounded", "unsupported"]
    assert 0 < rep.score < 1
