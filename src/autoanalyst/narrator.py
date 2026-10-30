"""Grounded narrative generation with a verify -> repair loop and a deterministic fallback."""

from __future__ import annotations

from .config import Settings
from .facts import FactLedger, format_value
from .llm import BaseLLM, LLMFormatError, complete_json
from .logging_utils import get_logger, log
from .prompts import NARRATE_SYSTEM, narrate_prompt, repair_narrative_prompt
from .verifier import VerificationReport, verify_narrative

logger = get_logger()


def _validate(obj: dict) -> None:
    if not isinstance(obj.get("summary"), str):
        raise ValueError("'summary' must be a string")
    if not isinstance(obj.get("findings"), list) or not obj["findings"]:
        raise ValueError("'findings' must be a non-empty list")
    for f in obj["findings"]:
        if not isinstance(f, dict) or not isinstance(f.get("text"), str):
            raise ValueError("each finding needs a 'text' string")
        f.setdefault("headline", "")
        f["fact_ids"] = [str(x) for x in f.get("fact_ids", []) if isinstance(x, (str, int))]
    for key in ("caveats", "next_steps"):
        obj[key] = [str(x) for x in obj.get(key, [])] if isinstance(obj.get(key, []), list) else []


def fallback_narrative(ledger: FactLedger) -> dict:
    """No-LLM report built from profile facts, used if the model cannot produce valid JSON."""
    prof = [f for f in ledger if f.source == "profile"][:12]
    return {
        "summary": "Automated narrative generation failed; this report lists verified profile statistics only.",
        "findings": [{"headline": "Profile statistics",
                      "text": "; ".join(f"{f.description} was {format_value(f.value)}" for f in prof) + ".",
                      "fact_ids": [f.id for f in prof]}],
        "caveats": ["Narrative generation failed; a human should review before use."],
        "next_steps": ["Re-run the analysis or write the narrative manually."],
    }


def _problems(rep: VerificationReport) -> list[str]:
    probs = [f"'{c.text}' in {c.section} matches no fact" for c in rep.unsupported]
    probs += [f"{b} cites a fact id that does not exist" for b in rep.bad_refs]
    return probs


def narrate(llm: BaseLLM, ledger: FactLedger, issues: list[dict], goal: str, settings: Settings,
            repair: bool = True) -> dict:
    """Returns {narrative, verification (final), raw_verification (first draft), repairs, fallback}."""
    facts_text = ledger.to_prompt()
    try:
        narrative = complete_json(llm, NARRATE_SYSTEM, narrate_prompt(facts_text, issues, goal), stage="narrate",
                                  validate=_validate, max_tokens=5000)
    except LLMFormatError as exc:
        if settings.billing_mode == "gemini_bounded_free":
            raise
        log(logger, "narrate_failed", error=str(exc))
        nar = fallback_narrative(ledger)
        rep = verify_narrative(nar, ledger)
        return {"narrative": nar, "verification": rep, "raw_verification": rep, "repairs": 0, "fallback": True}

    raw = verify_narrative(narrative, ledger)
    final, repairs = raw, 0
    while repair and (final.unsupported or final.bad_refs) and repairs < settings.max_narrative_repairs:
        repairs += 1
        try:
            candidate = complete_json(llm, NARRATE_SYSTEM, repair_narrative_prompt(facts_text, narrative, _problems(final)),
                                      stage="repair_narrative", validate=_validate, max_tokens=5000)
        except LLMFormatError:
            break
        cand_rep = verify_narrative(candidate, ledger)
        if len(cand_rep.unsupported) + len(cand_rep.bad_refs) < len(final.unsupported) + len(final.bad_refs):
            narrative, final = candidate, cand_rep  # keep only if it reduces numeric/reference issues
        log(logger, "narrative_repaired", repairs=repairs, unsupported_left=len(final.unsupported))
    return {"narrative": narrative, "verification": final, "raw_verification": raw, "repairs": repairs,
            "fallback": False}
