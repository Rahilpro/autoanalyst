"""Prompt templates. Each carries a <task> tag so tests and the offline mock can route them."""

from __future__ import annotations

import json

PLAN_SYSTEM = (
    "You are a careful senior data analyst. You plan analyses as small pandas programs that run in a "
    "sandbox. You never state results yourself; you only write code that computes them."
)

NARRATE_SYSTEM = (
    "You are a precise analytics writer. You write executive-ready findings using ONLY the numbered facts "
    "provided. You never invent, estimate, or compute numbers that are not in the facts."
)

REPAIR_CODE_SYSTEM = "You fix broken pandas analysis code. Reply with ONLY JSON."


def plan_prompt(profile: dict, issues: list[dict], goal: str, max_steps: int) -> str:
    return f"""<task>plan</task>
Goal: {goal}
<profile>{json.dumps(profile, default=str)}</profile>
<validation>{json.dumps(issues)}</validation>
Write up to {max_steps} analysis steps that answer the goal and surface the most decision-relevant patterns
(group comparisons, relationships between variables, trends over time, outliers, data-quality effects).

Rules for each step's code:
- A DataFrame `df` is already loaded; its columns are snake_case exactly as in the profile. `pd`, `np`, `math`
  and `stats` (scipy.stats) are preloaded. Imports are limited to pandas, numpy, scipy, math, statistics,
  datetime, collections, itertools, functools.
- No file or network access, no plotting, no printing. Do not use eval, query, format, getattr or dunder attributes.
- End by assigning RESULT: a non-empty dict whose values are numbers, strings, dicts of numbers, or short lists.
  At most 40 values in total. Round floats to 4 decimals and convert NumPy/pandas scalars with float()/int().
  Use .dropna() where needed. Columns flagged redacted_pii must not be used.
- Optionally assign CHART = {{"kind": "bar" or "line", "title": str, "labels": [...], "values": [...]}}
  (at most 30 points) built from the same values as RESULT.

Reply with ONLY JSON: {{"steps": [{{"id": "S1", "title": "...", "rationale": "...", "code": "..."}}]}}"""


def repair_code_prompt(code: str, error: str, profile: dict) -> str:
    cols = [c["name"] for c in profile["columns"] if c.get("kind") != "redacted_pii"]
    return f"""<task>repair_code</task>
The following analysis code failed in the sandbox.
Error: {error}
Available columns: {cols}
<code>
{code}
</code>
Fix it, keeping the same intent and the same rules (df/pd/np/stats preloaded, assign RESULT, no I/O).
Reply with ONLY JSON: {{"code": "..."}}"""


def narrate_prompt(ledger_text: str, issues: list[dict], goal: str) -> str:
    return f"""<task>narrate</task>
Goal: {goal}
<facts>
{ledger_text}
</facts>
<validation>{json.dumps(issues)}</validation>
Write the report narrative strictly from the facts above.

Rules:
- Every number you write must be copied from a fact above (sensible rounding is fine; keep the same units).
  Never compute new numbers (no sums, differences, ratios or percent changes) and never use outside numbers.
- List the supporting fact ids for each finding in fact_ids.
- For checkable attribution, copy the exact fact label: "metric [entity] was value".
  For comparisons, use "metric [entity A] is higher/lower than metric [entity B]" and cite both facts.
  Comparisons require the same metric and analysis step; do not infer units, periods or synonyms.
- Describe associations, not causes. State direction (higher/lower, rising/falling) only if the facts show it.
- Mention data-quality caveats and the limits of the analysis.
- 3 to 6 findings, most important first.

Reply with ONLY JSON:
{{"summary": "...", "findings": [{{"headline": "...", "text": "...", "fact_ids": ["F001"]}}],
  "caveats": ["..."], "next_steps": ["..."]}}"""


def repair_narrative_prompt(ledger_text: str, narrative: dict, problems: list[str]) -> str:
    return f"""<task>repair_narrative</task>
Your previous narrative contained claims that could not be traced to the facts.
<facts>
{ledger_text}
</facts>
<previous>{json.dumps(narrative)}</previous>
Problems:
{chr(10).join('- ' + p for p in problems)}

Rewrite the narrative so every number comes from the facts. Remove any claim you cannot support.
Reply with ONLY JSON in the same schema as before."""
