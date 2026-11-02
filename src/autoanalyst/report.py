"""Render the verified report as self-contained HTML and Markdown."""

from __future__ import annotations

import html
import re
import time
from pathlib import Path

from .charts import to_data_uri
from .facts import format_value

CSS = """
:root{--bg:#fff;--fg:#1c2430;--mut:#5b6678;--line:#e3e8ef;--card:#f7f9fc;--ok:#1a7f4b;--warn:#a15c00;--bad:#b3261e}
@media(prefers-color-scheme:dark){:root{--bg:#10151c;--fg:#e6ebf2;--mut:#98a3b5;--line:#263040;--card:#161d27;--ok:#4cc38a;--warn:#f0b04a;--bad:#ff8a80}}
body{font:16px/1.55 system-ui,sans-serif;background:var(--bg);color:var(--fg);max-width:880px;margin:2rem auto;padding:0 1rem}
h1{font-size:1.7rem;margin-bottom:.2rem}h2{margin-top:2rem;border-bottom:1px solid var(--line);padding-bottom:.3rem}
.meta{color:var(--mut);font-size:.9rem}.banner{padding:.7rem 1rem;border-radius:8px;margin:1rem 0;font-weight:600}
.b-ok{background:color-mix(in srgb,var(--ok) 15%,transparent);color:var(--ok)}.b-warn{background:color-mix(in srgb,var(--warn) 15%,transparent);color:var(--warn)}
.b-bad{background:color-mix(in srgb,var(--bad) 15%,transparent);color:var(--bad)}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:1rem;margin:1rem 0}
.chip{font:12px ui-monospace,monospace;background:var(--line);border-radius:4px;padding:1px 6px;margin-right:4px}
.badge{font-size:.82rem;font-weight:600}.badge.ok{color:var(--ok)}.badge.bad{color:var(--bad)}
mark.bad{background:color-mix(in srgb,var(--bad) 25%,transparent);color:inherit;border-radius:3px;padding:0 2px}
table{border-collapse:collapse;width:100%;font-size:.85rem}td,th{border-bottom:1px solid var(--line);padding:.3rem .5rem;text-align:left;vertical-align:top}
pre{background:var(--card);padding:.7rem;border-radius:8px;overflow-x:auto;font-size:.8rem}img{max-width:100%}
.scroll{overflow-x:auto}details{margin:.5rem 0}
"""

FACT_ID = re.compile(r"^F\d{3,}$")
STEP_ID = re.compile(r"^S\d+$")


def _banner(run: dict, review: dict | None) -> tuple[str, str]:
    st = run["status"]
    if st == "approved" and review:
        when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(review.get("updated_at") or 0))
        return "b-ok", f"APPROVED by {review.get('reviewer')} on {when}" + (f": {review.get('comment')}" if review.get("comment") else "")
    if st == "rejected" and review:
        return "b-bad", f"REJECTED by {review.get('reviewer')}: {review.get('comment') or 'no comment'}"
    if st == "pending_review":
        return "b-warn", "DRAFT, pending human review. Reasons: " + "; ".join(run.get("review_reasons", []))
    if st in ("approved", "rejected"):
        return "b-warn", "Review record unavailable; human review cannot be confirmed."
    if st == "completed":
        return "b-ok", "Completed without human review; no configured check required review."
    return "b-bad", f"Not approved; run status is {st}."


def _section_stats(run: dict, section: str) -> tuple[int, int]:
    checks = [c for c in run["verification"]["checks"] if c["section"] == section and c["status"] != "ignored"]
    return len(checks), sum(1 for c in checks if c["status"] == "unsupported")


def _mark(text: str, section: str, run: dict) -> str:
    out = html.escape(text)
    for c in run["verification"]["checks"]:
        if c["section"] == section and c["status"] == "unsupported":
            raw = html.escape(c["text"])
            out = out.replace(raw, f'<mark class="bad" title="no matching fact">{raw}</mark>', 1)
    return out


def _verification_warnings(run: dict) -> list[str]:
    ver = run["verification"]
    warnings = []
    for check in ver.get("checks", []):
        if check["status"] in ("weak", "unsupported"):
            detail = f" ({check['note']})" if check.get("note") else ""
            fact = f"; fact {check['fact_id']}" if check.get("fact_id") else ""
            warnings.append(f"{check['status']} number in {check['section']}: {check['text']}{fact}{detail}")
    warnings.extend(f"Invalid fact reference: {ref}" for ref in ver.get("bad_refs", []))
    return warnings


def _md_cell(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def _unique_items(items: list[dict], key: str) -> dict[str, dict]:
    counts: dict[str, int] = {}
    for item in items:
        value = str(item.get(key, ""))
        counts[value] = counts.get(value, 0) + 1
    return {str(item[key]): item for item in items
            if item.get(key) is not None and counts[str(item[key])] == 1}


def _html_fact_refs(ids: list, facts: dict[str, dict]) -> str:
    e = html.escape
    if not ids:
        return '<span class="chip missing">No fact IDs cited</span>'
    refs = []
    for value in ids:
        fid = str(value)
        if FACT_ID.fullmatch(fid) and fid in facts:
            refs.append(f'<a class="chip" href="#fact-{e(fid, quote=True)}">{e(fid)}</a>')
        else:
            refs.append(f'<span class="chip missing" title="Evidence is unavailable">{e(fid)} (evidence unavailable)</span>')
    return "".join(refs)


def _html_fact_source(source: object, steps: dict[str, dict]) -> str:
    e = html.escape
    value = str(source or "")
    if value == "profile":
        return "profile"
    step = steps.get(value) if STEP_ID.fullmatch(value) else None
    if step is None:
        return f"{e(value or 'unknown')} (step details unavailable)"
    label = f'<a href="#step-{e(value, quote=True)}">{e(value)}</a>'
    return label + (" (source step failed; computed output unavailable)" if not step.get("ok") else "")


def _md_fact_ref(value: object, facts: dict[str, dict]) -> str:
    fid = str(value)
    safe = fid.replace("`", "\\`")
    if FACT_ID.fullmatch(fid) and fid in facts:
        return f"[{safe}](#fact-{fid})"
    return f"`{safe}` (evidence unavailable)"


def _md_fact_source(source: object, steps: dict[str, dict]) -> str:
    value = str(source or "")
    if value == "profile":
        return value
    step = steps.get(value) if STEP_ID.fullmatch(value) else None
    if step is None:
        return f"{_md_cell(value or 'unknown')} (step details unavailable)"
    label = f"[{value}](#step-{value})"
    return label + (" (source step failed; computed output unavailable)" if not step.get("ok") else "")


def _fact_refs_markdown(ids: list, facts: dict[str, dict]) -> str:
    if not ids:
        return "No fact IDs cited"
    return ", ".join(_md_fact_ref(value, facts) for value in ids)


def _evidence_notes(run: dict) -> list[str]:
    narrative_source = "a deterministic fallback template" if run.get("fallback") else "model-generated"
    return [
        f"Narrative text is {narrative_source}.",
        "Analysis code is model-generated and sandbox-executed; profile facts are computed deterministically.",
        "Fact IDs identify ledger values and their recorded source steps. row-level provenance is not recorded.",
        "Human approval records a reviewer decision; it does not prove mathematical or factual correctness.",
        "Numeric grounding does not establish complete factual correctness. Semantic checks cover only explicit claim rules.",
    ]


def render_html(run: dict, review: dict | None, run_dir: Path) -> str:
    e = html.escape
    cls, msg = _banner(run, review)
    nar, ver, prof = run["narrative"], run["verification"], run["profile"]
    facts = _unique_items(run.get("facts", []), "id")
    steps = _unique_items(run.get("steps", []), "id")
    parts = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
             f"<title>Analysis report {e(run['run_id'])}</title><style>{CSS}</style></head><body>",
             f"<h1>Automated analysis report</h1><div class='meta'>Dataset: {e(run['dataset'])} · Run {e(run['run_id'])} · "
             f"Model: {e(run['provider'])}/{e(run['model'])} · Goal: {e(run['goal'])}</div>",
             f"<div class='banner {cls}'>{e(msg)}</div>",
             f"<div class='meta'>Verification: {ver['grounded']} grounded, {ver['weak']} weakly grounded, "
             f"{ver['unsupported']} unsupported of {ver['total']} checked numbers (score {ver['score']:.0%}). "
             f"Repairs used: {run['repairs']}.</div>",
             "<h2>Summary</h2><div class='card'>" + _mark(nar["summary"], "summary", run) + "</div>",
             "<h2>Findings</h2>"]
    parts.append("<h2>Evidence and limitations</h2><ul>" + "".join(
        f"<li>{e(note)}</li>" for note in _evidence_notes(run)) + "</ul>")
    warnings = _verification_warnings(run)
    if warnings:
        parts.append("<h2>Verification warnings</h2><ul>" + "".join(f"<li>{e(w)}</li>" for w in warnings) + "</ul>")
    if not nar.get("findings"):
        parts.append("<p>No narrative findings were produced.</p>")
    for i, f in enumerate(nar["findings"], 1):
        n, bad = _section_stats(run, f"finding {i}")
        badge = (f"<span class='badge ok'>✓ {n} numbers verified</span>" if bad == 0
                 else f"<span class='badge bad'>⚠ {bad} of {n} numbers unsupported</span>")
        chips = _html_fact_refs(f.get("fact_ids", []), facts)
        parts.append(f"<div class='card'><strong>{i}. {e(f.get('headline', ''))}</strong><p>"
                     f"{_mark(f['text'], f'finding {i}', run)}</p>{chips} {badge}</div>")
    if "semantic_checks" in ver:
        parts.append("<h2>Semantic verification</h2><p>Separate from the numeric score; "
                     "only explicit fact labels and same-result comparisons are checked. "
                     "Uncertain claims require human review.</p><ul>")
        for check in ver["semantic_checks"]:
            parts.append(f"<li>{e(check['section'])}: {e(check['status'])} — {e(check['text'])} "
                         f"({e(check['note'])}; facts: {e(', '.join(check['fact_ids']))})</li>")
        parts.append("</ul>")
    charts = run.get("charts", [])
    if charts:
        parts.append("<h2>Charts</h2>")
        for ch in charts:
            chart_path = run_dir / ch["file"]
            try:
                png = chart_path.read_bytes() if chart_path.is_file() else b""
            except OSError:
                png = b""
            if png:
                parts.append(f"<div class='card'><img alt='{e(ch['title'])}' src='{to_data_uri(png)}'></div>")
            else:
                parts.append(f"<p class='meta'>Chart unavailable: {e(ch['title'])} (missing or unreadable file: {e(ch['file'])}).</p>")
    if nar.get("caveats"):
        parts.append("<h2>Caveats</h2><ul>" + "".join(f"<li>{e(c)}</li>" for c in nar["caveats"]) + "</ul>")
    if run.get("issues"):
        parts.append("<h2>Data quality notes</h2><ul>" + "".join(f"<li>{e(i['message'])}</li>" for i in run["issues"]) + "</ul>")
    if nar.get("next_steps"):
        parts.append("<h2>Suggested next steps</h2><ul>" + "".join(f"<li>{e(c)}</li>" for c in nar["next_steps"]) + "</ul>")
    parts.append("<h2>Appendix A: analysis steps and code</h2>")
    for s in run["steps"]:
        state = "ok" if s["ok"] else f"FAILED: {e(s['error'])}"
        anchor = f' id="step-{e(str(s["id"]), quote=True)}"' if STEP_ID.fullmatch(str(s["id"])) and steps.get(str(s["id"])) is s else ""
        parts.append(f"<details{anchor}><summary>{e(s['id'])}: {e(s['title'])} ({state})</summary>"
                     f"<p>{e(s['rationale'])}</p><pre>{e(s['code'])}</pre></details>")
    parts.append("<h2>Appendix B: fact ledger</h2><div class='scroll'><table><tr><th>ID</th><th>Source</th><th>Description</th><th>Value</th></tr>")
    for f in run["facts"]:
        anchor = f' id="fact-{e(str(f["id"]), quote=True)}"' if FACT_ID.fullmatch(str(f["id"])) and facts.get(str(f["id"])) is f else ""
        parts.append(f"<tr{anchor}><td>{e(f['id'])}</td><td>{_html_fact_source(f.get('source'), steps)}</td>"
                     f"<td>{e(f['description'])}</td><td>{e(format_value(f['value']))}</td></tr>")
    parts.append("</table></div>")
    u = run["usage"]
    usage_status = u.get("usage_status", "complete")
    input_tokens = f"{u['input_tokens']:,}" if u.get("input_tokens") is not None else "unknown"
    output_tokens = f"{u['output_tokens']:,}" if u.get("output_tokens") is not None else "unknown"
    cost = f"${u['cost_usd']:.4f}" if u.get("cost_usd") is not None else "unknown"
    parts.append(f"<h2>Appendix C: run metadata</h2><p class='meta'>Rows: {prof['rows']:,}, columns: {prof['cols']}. "
                 f"LLM calls: {u['calls']}, tokens in/out: {input_tokens}/{output_tokens}, "
                 f"cost: {cost}, usage status: {e(str(usage_status))}, LLM latency: {u['latency_s']}s. Stage timings (s): "
                 f"{e(', '.join(f'{k}={v}' for k, v in run['stage_timings'].items()))}</p></body></html>")
    return "".join(parts)


def render_markdown(run: dict, review: dict | None, run_dir: Path | None = None) -> str:
    _, msg = _banner(run, review)
    nar, ver = run["narrative"], run["verification"]
    facts = _unique_items(run.get("facts", []), "id")
    steps = _unique_items(run.get("steps", []), "id")
    L = ["# Automated analysis report", f"*Dataset:* {run['dataset']} · *Run:* {run['run_id']} · *Model:* {run['provider']}/{run['model']}",
         f"*Goal:* {run.get('goal', 'Not recorded.')}",
         "", f"> **{html.escape(msg)}**", "",
         f"Verification: {ver['grounded']} grounded, {ver['weak']} weak, {ver['unsupported']} unsupported of {ver['total']} (score {ver['score']:.0%}).",
         "", "## Summary", nar["summary"], "", "## Findings"]
    L += ["", "## Evidence and limitations"] + [f"- {note}" for note in _evidence_notes(run)]
    warnings = _verification_warnings(run)
    if warnings:
        L += ["", "## Verification warnings"] + [f"- {warning}" for warning in warnings]
    if not nar.get("findings"):
        L += ["", "No narrative findings were produced."]
    for i, f in enumerate(nar["findings"], 1):
        n, bad = _section_stats(run, f"finding {i}")
        flag = "numbers verified" if bad == 0 else f"{bad} unsupported numbers"
        L += [f"### {i}. {f.get('headline', '')}", f["text"],
              f"*Facts: {_fact_refs_markdown(f.get('fact_ids', []), facts)} ({flag})*", ""]
    if "semantic_checks" in ver:
        L += ["## Semantic verification", "",
              "Separate from the numeric score; only explicit fact labels and same-result comparisons "
              "are checked. Uncertain claims require human review.", ""]
        for check in ver["semantic_checks"]:
            L.append(f"- {check['section']}: {check['status']} — {check['text']} "
                     f"({check['note']}; facts: {', '.join(check['fact_ids'])})")
        L.append("")
    for ch in run.get("charts", []):
        chart_path = run_dir / ch["file"] if run_dir is not None else None
        if chart_path is not None and not chart_path.is_file():
            L.append(f"> Chart unavailable: {ch['title']} (missing file: `{ch['file']}`).")
        else:
            L.append(f"![{ch['title']}]({ch['file']})")
    if run.get("issues"):
        L += ["", "## Data quality notes"] + [f"- {issue['message']}" for issue in run["issues"]]
    if run.get("steps"):
        L += ["", "## Analysis steps"]
        for step in run["steps"]:
            state = "completed" if step["ok"] else f"FAILED: {step.get('error') or 'unknown error'}"
            if STEP_ID.fullmatch(str(step["id"])) and steps.get(str(step["id"])) is step:
                L.append(f'<a id="step-{step["id"]}"></a>')
            L += [f"### {step['id']}: {step['title']} ({state})", step.get("rationale", "")]
            if step.get("code"):
                L += ["", "```python", step["code"], "```"]
    if run.get("facts"):
        L += ["", "## Fact ledger", "", "| Fact ID | Source | Description | Value |", "|---|---|---|---|"]
        for fact in run["facts"]:
            fact_id = str(fact["id"])
            fact_cell = (f'<a id="fact-{fact_id}"></a>{fact_id}'
                         if FACT_ID.fullmatch(fact_id) and facts.get(fact_id) is fact else _md_cell(fact_id))
            L.append("| " + fact_cell + " | " + _md_fact_source(fact.get("source"), steps)
                     + " | " + _md_cell(fact["description"])
                     + f" | {_md_cell(format_value(fact['value']))} |")
    prof, usage = run.get("profile", {}), run.get("usage", {})
    if prof or usage:
        cost = f"${usage['cost_usd']:.4f}" if usage.get("cost_usd") is not None else "unknown"
        L += ["", "## Run metadata", "",
              f"Rows: {prof.get('rows', 'n/a')}, columns: {prof.get('cols', 'n/a')}. "
              f"LLM calls: {usage.get('calls', 'n/a')}, tokens in/out: "
              f"{usage.get('input_tokens', 'unknown') if usage.get('input_tokens') is not None else 'unknown'}/"
              f"{usage.get('output_tokens', 'unknown') if usage.get('output_tokens') is not None else 'unknown'}, "
              f"cost: {cost}, usage status: {usage.get('usage_status', 'unknown')}, "
              f"LLM latency: {usage.get('latency_s', 'n/a')}s.",
              f"Stage timings (s): {', '.join(f'{k}={v}' for k, v in run.get('stage_timings', {}).items())}"]
    L += ["", "## Caveats"] + [f"- {c}" for c in nar.get("caveats", [])]
    L += ["", "## Next steps"] + [f"- {c}" for c in nar.get("next_steps", [])]
    return "\n".join(L) + "\n"
