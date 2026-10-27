"""Numeric claim verification: the core hallucination control.

Every number in the generated narrative is extracted and matched against the fact ledger
(values computed by the profiler or sandboxed code). A number is
  grounded      - matches a fact the sentence's finding cites,
  weak          - matches some other fact in the ledger (right number, citation missing/wrong),
  unsupported   - no signed match: treated as a likely hallucination or an unverified LLM calculation.

Numeric checks do not establish meaning. Separate semantic checks cover only explicit fact
labels and same-result dictionary comparisons; other assertions require review. Causality,
arbitrary paraphrases and temporal direction are not inferred. Numeric extraction still
ignores small integers 0-10 and calendar years.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from .facts import Fact, FactLedger

NUM = re.compile(
    r"(?<![\w.])(?P<sign>[-+\u2212])?\$?(?P<num>\d[\d,]*(?:\.\d+)?)\s?(?P<unit>%|percent\b|pct\b|[kKmMbB]\b)?"
)
DATE_ISO = re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b")
DATE_SLASH = re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")
FACT_REF = re.compile(r"\[?\bF\d{3,}\b\]?")
MULT = {"k": 1e3, "m": 1e6, "b": 1e9}


@dataclass
class NumberCheck:
    section: str
    text: str
    value: float
    status: str  # grounded | weak | unsupported | ignored
    fact_id: str | None = None
    note: str = ""


@dataclass
class SemanticCheck:
    section: str
    text: str
    status: str  # supported | contradicted | uncertain
    fact_ids: list[str] = field(default_factory=list)
    note: str = ""


@dataclass
class VerificationReport:
    checks: list[NumberCheck] = field(default_factory=list)
    bad_refs: list[str] = field(default_factory=list)
    semantic_checks: list[SemanticCheck] = field(default_factory=list)

    @property
    def semantic_issues(self) -> list[SemanticCheck]:
        return [c for c in self.semantic_checks if c.status != "supported"]

    def count(self, status: str) -> int:
        return sum(1 for c in self.checks if c.status == status)

    @property
    def total(self) -> int:
        return len(self.checks) - self.count("ignored")

    @property
    def unsupported(self) -> list[NumberCheck]:
        return [c for c in self.checks if c.status == "unsupported"]

    @property
    def score(self) -> float:
        """Share of checked numbers traceable to the ledger (1.0 when nothing needed checking)."""
        return 1.0 if self.total == 0 else (self.count("grounded") + self.count("weak")) / self.total

    @property
    def grounded_ratio(self) -> float:
        return 1.0 if self.total == 0 else self.count("grounded") / self.total

    def to_dict(self) -> dict:
        return {
            "score": round(self.score, 4), "grounded_ratio": round(self.grounded_ratio, 4),
            "total": self.total, "grounded": self.count("grounded"), "weak": self.count("weak"),
            "unsupported": self.count("unsupported"), "ignored": self.count("ignored"),
            "bad_refs": self.bad_refs, "checks": [asdict(c) for c in self.checks],
            "semantic_checks": [asdict(c) for c in self.semantic_checks],
        }


def extract_numbers(text: str) -> list[tuple[str, float, int, bool, str]]:
    """Return (raw, value, decimals, has_unit, unit) for each number in `text`."""
    cleaned = FACT_REF.sub(" ", text)
    cleaned = DATE_ISO.sub(" ", cleaned)
    cleaned = DATE_SLASH.sub(" ", cleaned)
    out = []
    for m in NUM.finditer(cleaned):
        raw_num = m.group("num").replace(",", "")
        try:
            val = float(raw_num)
        except ValueError:
            continue
        if m.group("sign") in ("-", "\u2212"):
            val = -val
        unit = (m.group("unit") or "").lower()
        dec = len(raw_num.split(".")[1]) if "." in raw_num else 0
        out.append((m.group(0).strip(), val, dec, bool(unit), unit))
    return out


def _is_ignorable(raw: str, val: float, dec: int, unit: str) -> str | None:
    if unit == "" and dec == 0:
        if abs(val) <= 10 and float(val).is_integer():
            return "small integer"
        if 1900 <= val <= 2100:
            return "year-like"
    return None


def _matches(text_val: float, dec: int, unit: str, fact_val: float) -> tuple[bool, bool]:
    """(match, sign_flipped). Considers rounding precision and %/K/M/B scaling."""
    scale = MULT.get(unit, 1.0)
    x = text_val * scale
    tol = 0.5 * 10 ** (-dec) * scale + 1e-9
    candidates = [fact_val]
    if unit in ("%", "percent", "pct"):
        candidates.append(fact_val * 100)  # fraction stored, percent written
    elif unit == "":
        candidates.append(fact_val * 100) if abs(fact_val) <= 1 and dec >= 1 else None
    for c in candidates:
        t = tol * (1 + 1e-9)
        if abs(x - c) <= t + 1e-9 * abs(c):
            return True, False
        if abs(abs(x) - abs(c)) <= t + 1e-9 * abs(c) and x != c:
            return True, True
    return False, False


number_matches = _matches  # public alias for the evaluation harness


def check_text(text: str, section: str, ledger: FactLedger, cited: list[str] | None = None) -> list[NumberCheck]:
    cited_facts = [f for f in (ledger.get(i) for i in (cited or [])) if f is not None and f.is_numeric]
    all_facts = ledger.numeric()
    results: list[NumberCheck] = []
    for raw, val, dec, _has_unit, unit in extract_numbers(text):
        reason = _is_ignorable(raw, val, dec, unit)
        if reason:
            results.append(NumberCheck(section, raw, val, "ignored", note=reason))
            continue
        hit = sign_only = None
        for pool, status in ((cited_facts, "grounded"), (all_facts, "weak")):
            for f in pool:
                ok, flipped = _matches(val, dec, unit, float(f.value))
                if ok and not flipped:
                    hit = (f, status)
                    break
                if ok and flipped and sign_only is None:
                    sign_only = (f, status)
            if hit:
                break
        if hit:
            results.append(NumberCheck(section, raw, val, hit[1], hit[0].id))
        elif sign_only:
            f, _ = sign_only  # magnitude alone does not support an opposite-sign claim
            results.append(NumberCheck(section, raw, val, "unsupported", f.id, note="matches magnitude only; sign differs"))
        else:
            results.append(NumberCheck(section, raw, val, "unsupported"))
    return results


def check_semantics(text: str, section: str, ledger: FactLedger,
                    cited: list[str] | None = None) -> list[SemanticCheck]:
    """Check literal labels, not inferred meanings of free-text descriptions.

    Comparability is limited to dictionary entries registered under the same source and
    exact result key. Missing structural labels on legacy facts never imply comparability.
    Each entire clause must match the small grammar; qualifiers/negation are not discarded.
    """
    labels: dict[str, list[Fact]] = {}
    for fact in ledger.numeric():
        aliases = {fact.description}
        if " | " in fact.description:
            aliases.add(fact.description.split(" | ", 1)[1])
        if fact.metric is not None and fact.entity is not None:
            aliases.update((f"{fact.metric} [{fact.entity}]", f"{fact.metric} for {fact.entity}"))
        for alias in aliases:
            labels.setdefault(alias, []).append(fact)

    def resolve(label: str) -> Fact | None:
        matches = labels.get(label, [])
        return matches[0] if len(matches) == 1 else None

    checks = []
    for clause in re.split(r";\s*|(?<=[.!?])\s+", text.strip()):
        clause = clause.strip()
        if not clause:
            continue
        claim = clause.removesuffix(".")
        status, facts, note = "uncertain", [], "Claim is outside the explicit fact-label grammar."
        comparison = re.fullmatch(r"(.+) (?:is|was) (higher|lower) than (.+)", claim)
        attribution = re.fullmatch(r"(.+) (?:is|was) (.+)", claim)
        dimensions = re.fullmatch(r"The dataset contains ([\d,]+) rows and ([\d,]+) columns", claim)
        if comparison:
            left, relation, right = comparison.groups()
            a, b = resolve(left), resolve(right)
            facts = [f for f in (a, b) if f is not None]
            if (a is not None and b is not None and a.metric is not None
                    and a.entity is not None and b.entity is not None
                    and a.source == b.source and a.metric == b.metric and a.entity != b.entity):
                correct = a.value > b.value if relation == "higher" else a.value < b.value
                status = "supported" if correct else "contradicted"
                note = "Numeric ordering within the same source/result key."
            else:
                note = "Unique comparable dictionary facts are missing; no metric or scope is inferred."
        elif attribution and NUM.fullmatch(attribution[2]):
            fact = resolve(attribution[1])
            if fact is not None:
                facts = [fact]
                _, value, decimals, _, unit = extract_numbers(attribution[2])[0]
                match, flipped = _matches(value, decimals, unit, float(fact.value))
                status = "supported" if match and not flipped else "contradicted"
                note = "Value checked against the uniquely identified fact label."
            else:
                note = "Fact label is unknown or ambiguous."
        elif dimensions and section == "summary":
            facts = [f for desc in ("Number of rows", "Number of columns")
                     for f in ledger.numeric() if f.source == "profile" and f.description == desc]
            if len(facts) == 2 and len({f.description for f in facts}) == 2:
                correct = all(f.value == int(raw.replace(",", ""))
                              for f, raw in zip(facts, dimensions.groups(), strict=True))
                status = "supported" if correct else "contradicted"
                note = "Dataset dimensions checked against profile facts."
        if cited is not None and facts and any(f.id not in cited for f in facts):
            status, note = "uncertain", "The identified evidence is not fully cited."
        checks.append(SemanticCheck(section, clause, status, [f.id for f in facts], note))
    return checks


def _explicit_semantic_claim(text: str, ledger: FactLedger) -> bool:
    """Triage supplementary text; detection alone never certifies a claim."""
    return bool(extract_numbers(text) or re.search(r"\b(?:higher|lower)\b", text, re.I)
                or any(re.search(r"(?<!\w)" + re.escape(f.entity) + r"(?!\w)", text)
                       for f in ledger if f.entity))


def verify_narrative(narrative: dict, ledger: FactLedger) -> VerificationReport:
    rep = VerificationReport()
    rep.checks += check_text(narrative.get("summary", ""), "summary", ledger)
    rep.semantic_checks += check_semantics(narrative.get("summary", ""), "summary", ledger)
    for i, f in enumerate(narrative.get("findings", []), 1):
        ids = [str(x) for x in f.get("fact_ids", [])]
        for fid in ids:
            if ledger.get(fid) is None:
                rep.bad_refs.append(f"finding {i}: {fid}")
        rep.checks += check_text(f"{f.get('headline', '')}. {f.get('text', '')}", f"finding {i}", ledger, ids)
        rep.semantic_checks += check_semantics(f.get("text", ""), f"finding {i}", ledger, ids)
        # Generic headings are labels, but explicit comparisons/entities in headings are claims.
        headline = f.get("headline", "")
        if _explicit_semantic_claim(headline, ledger):
            rep.semantic_checks += check_semantics(headline, f"finding {i} headline", ledger, ids)
    for key in ("caveats", "next_steps"):
        for j, t in enumerate(narrative.get(key, []), 1):
            rep.checks += check_text(str(t), f"{key} {j}", ledger)
            if _explicit_semantic_claim(str(t), ledger):
                rep.semantic_checks += check_semantics(str(t), f"{key} {j}", ledger)
    return rep
