"""Deterministic offline 'LLM' used for tests, CI and harness validation.

It is NOT a language model. It reads the same prompts a real model would see and answers with
rule-based plans and narratives. `noise` > 0 makes it fabricate numbers so the verifier and the
repair loop can be exercised. Results obtained with it measure the harness, never real model quality."""

from __future__ import annotations

import hashlib
import json
import random
import re

from .facts import Fact, FactLedger, format_value
from .llm import BaseLLM, LLMResponse
from .verifier import check_text

FACT_LINE = re.compile(r"^(F\d+) \[(.+?)\] (.*): (.*)$")


def _fmt(v: float) -> str:
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"


def _parse_facts(block: str) -> list[tuple[Fact, str]]:
    out = []
    for line in block.strip().splitlines():
        m = FACT_LINE.match(line.strip())
        if not m:
            continue
        fid, src, desc, raw = m.groups()
        try:
            val = float(raw.replace(",", ""))
            val = int(val) if "." not in raw else val
        except ValueError:
            val = raw
        out.append((Fact(fid, src, desc, val), raw))
    return out


class MockLLM(BaseLLM):
    name = "mock"

    def __init__(self, model, settings=None, use_cache=False, noise: float = 0.0):
        super().__init__(model, settings, use_cache)
        self.noise = noise

    def _call(self, system, user, max_tokens, temperature):
        m = re.search(r"<task>(\w+)</task>", user)
        if m is None:  # connectivity check or other free-form prompt
            text = json.dumps({"ok": True, "word": "ready"})
            return LLMResponse(text, len(user) // 4, len(text) // 4)
        task = m.group(1)
        rng = random.Random(int(hashlib.md5(user.encode()).hexdigest()[:8], 16))
        if task == "plan":
            out = self._plan(user)
        elif task == "narrate":
            out = self._narrate(user, rng, noise=self.noise)
        elif task == "repair_narrative":
            out = self._narrate(user, rng, noise=0.0)
        elif task == "repair_code":
            out = {"code": "RESULT = {'rows': int(len(df))}"}
        else:
            raise ValueError(f"unknown task {task}")
        text = json.dumps(out)
        return LLMResponse(text, len(user) // 4, len(text) // 4)

    # -- planning ---------------------------------------------------------------------------
    def _plan(self, user: str) -> dict:
        prof = json.loads(re.search(r"<profile>(.*?)</profile>", user, re.S).group(1))
        cols = prof["columns"]
        nums = [c["name"] for c in cols if c["kind"] == "numeric" and not c["pii_suspected"] and c["n_unique"] > 1][:3]
        cats = [c["name"] for c in cols if c["kind"] == "categorical" and not c["pii_suspected"]
                and 2 <= c["n_unique"] <= 12][:2]
        dts = [c["name"] for c in cols if c["kind"] == "datetime"]
        steps = []
        for cat in cats:
            if not nums:
                break
            code = (
                f"cat = {cat!r}\nnums = {nums!r}\n"
                "RESULT = {f'mean_{n}_by_{cat}': df.groupby(cat)[n].mean().round(4).to_dict() for n in nums}\n"
                "RESULT[f'rows_by_{cat}'] = df[cat].value_counts().to_dict()\n"
                "g = df.groupby(cat)[nums[0]].mean().round(4)\n"
                "CHART = {'kind': 'bar', 'title': f'Mean {nums[0]} by {cat}', 'labels': [str(i) for i in g.index], "
                "'values': g.tolist(), 'x_label': cat, 'y_label': nums[0]}\n"
            )
            steps.append({"id": f"S{len(steps)+1}", "title": f"Segment comparison by {cat}",
                          "rationale": f"Compare average {', '.join(nums)} across {cat} groups.", "code": code})
        if prof["top_correlations"]:
            r = prof["top_correlations"][0]
            code = (
                f"a, b = {r['a']!r}, {r['b']!r}\nsub = df[[a, b]].dropna()\n"
                "RESULT = {'pearson_r': round(float(sub[a].corr(sub[b])), 4), "
                "'spearman_rho': round(float(sub[a].corr(sub[b], method='spearman')), 4), 'n_pairs': int(len(sub))}\n"
            )
            steps.append({"id": f"S{len(steps)+1}", "title": f"Relationship between {r['a']} and {r['b']}",
                          "rationale": "Quantify the strongest linear relationship found in profiling.", "code": code})
        if dts and nums:
            code = (
                f"s = df.set_index({dts[0]!r})[{nums[0]!r}].resample('MS').mean().dropna()\n"
                "RESULT = {'months_covered': int(len(s))}\n"
                "if len(s) >= 2:\n"
                "    RESULT['first_month_mean'] = round(float(s.iloc[0]), 4)\n"
                "    RESULT['last_month_mean'] = round(float(s.iloc[-1]), 4)\n"
                "    RESULT['pct_change_first_to_last'] = round(float((s.iloc[-1] / s.iloc[0] - 1) * 100), 2)\n"
                f"CHART = {{'kind': 'line', 'title': 'Monthly mean {nums[0]}', 'labels': [str(i.date()) for i in s.index][-36:], "
                "'values': [round(float(v), 4) for v in s.tolist()][-36:]}\n"
            )
            steps.append({"id": f"S{len(steps)+1}", "title": f"Monthly trend of {nums[0]}",
                          "rationale": "Check direction and size of change over time.", "code": code})
        return {"steps": steps}

    # -- narration --------------------------------------------------------------------------
    def _narrate(self, user: str, rng: random.Random, noise: float) -> dict:
        block = re.search(r"<facts>(.*?)</facts>", user, re.S).group(1)
        parsed = _parse_facts(block)
        ledger = FactLedger()
        for f, _ in parsed:
            ledger._facts.append(f)
            ledger._by_id[f.id] = f
        by_src: dict[str, list[Fact]] = {}
        for f, _ in parsed:
            by_src.setdefault(f.source, []).append(f)

        def label(f: Fact) -> str:
            return f.description.split(" | ", 1)[-1]

        def line(f: Fact) -> str:
            return f"{label(f)} was {_fmt(f.value) if f.is_numeric else f.value}"

        find = lambda text: next((f for f in by_src.get("profile", []) if f.description == text), None)  # noqa: E731
        rows, cols = find("Number of rows"), find("Number of columns")
        summary = f"The dataset contains {_fmt(rows.value)} rows and {_fmt(cols.value)} columns."
        findings = []
        prof = by_src.get("profile", [])
        dq = [f for f in prof if f.description.startswith(("Missing percent", "Exact duplicate"))][:4]
        if dq:
            findings.append({"headline": "Data quality", "text": "; ".join(line(f) for f in dq) + ".",
                             "fact_ids": [f.id for f in dq]})
        for src, facts in by_src.items():
            if src == "profile":
                continue
            title = facts[0].description.split(" | ", 1)[0]
            top = facts[:8]
            findings.append({"headline": title, "text": "; ".join(line(f) for f in top) + ".",
                             "fact_ids": [f.id for f in top]})
        corr = [f for f in prof if f.description.startswith("Pearson correlation")][:3]
        if corr:
            findings.append({"headline": "Key relationships", "text": "; ".join(line(f) for f in corr) + ".",
                             "fact_ids": [f.id for f in corr]})
        if noise:
            for fd in findings:
                if rng.random() < noise:
                    nf = [ledger.get(i) for i in fd["fact_ids"]]
                    nf = [f for f in nf if f and f.is_numeric and not float(f.value).is_integer()]
                    if nf:
                        f = nf[0]
                        for mult in (1.37, 1.91, 0.63):
                            fake = float(f.value) * mult
                            if not [c for c in check_text(_fmt(fake), "x", ledger) if c.status != "unsupported"]:
                                fd["text"] = fd["text"].replace(_fmt(f.value), _fmt(fake), 1)
                                break
                if rng.random() < noise / 2:
                    x = round(rng.uniform(11, 97), 1)
                    fd["text"] += f" This is {x}% higher than the previous period."
        caveats = ["Findings describe associations in the supplied data and do not establish causes.",
                   "Figures come from automated analysis and should be reviewed before external use."]
        issues = re.search(r"<validation>(.*?)</validation>", user, re.S)
        if issues and json.loads(issues.group(1)):
            codes = sorted({i["code"] for i in json.loads(issues.group(1))})
            caveats.append("Data validation raised: " + ", ".join(codes) + ".")
        return {"summary": summary, "findings": findings, "caveats": caveats,
                "next_steps": ["Validate the largest segment differences with domain experts."]}


__all__ = ["MockLLM", "format_value"]
