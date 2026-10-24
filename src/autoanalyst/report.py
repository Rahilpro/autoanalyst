"""Render the verified report as self-contained HTML and Markdown."""

from __future__ import annotations

import html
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


def _banner(run: dict, review: dict | None) -> tuple[str, str]:
    st = run["status"]
    if st == "approved" and review:
        when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(review.get("updated_at") or 0))
        return "b-ok", f"APPROVED by {review.get('reviewer')} on {when}" + (f": {review.get('comment')}" if review.get("comment") else "")
    if st == "rejected" and review:
        return "b-bad", f"REJECTED by {review.get('reviewer')}: {review.get('comment') or 'no comment'}"
    if st == "pending_review":
        return "b-warn", "DRAFT, pending human review. Reasons: " + "; ".join(run.get("review_reasons", []))
    return "b-ok", "Auto-approved: every number in the narrative was traced to computed results."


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


def render_html(run: dict, review: dict | None, run_dir: Path) -> str:
    e = html.escape
    cls, msg = _banner(run, review)
    nar, ver, prof = run["narrative"], run["verification"], run["profile"]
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
    for i, f in enumerate(nar["findings"], 1):
        n, bad = _section_stats(run, f"finding {i}")
        badge = (f"<span class='badge ok'>✓ {n} numbers verified</span>" if bad == 0
                 else f"<span class='badge bad'>⚠ {bad} of {n} numbers unsupported</span>")
        chips = "".join(f"<span class='chip'>{e(x)}</span>" for x in f.get("fact_ids", []))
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
            png = (run_dir / ch["file"]).read_bytes() if (run_dir / ch["file"]).exists() else b""
            if png:
                parts.append(f"<div class='card'><img alt='{e(ch['title'])}' src='{to_data_uri(png)}'></div>")
    if nar.get("caveats"):
        parts.append("<h2>Caveats</h2><ul>" + "".join(f"<li>{e(c)}</li>" for c in nar["caveats"]) + "</ul>")
    if run.get("issues"):
        parts.append("<h2>Data quality notes</h2><ul>" + "".join(f"<li>{e(i['message'])}</li>" for i in run["issues"]) + "</ul>")
    if nar.get("next_steps"):
        parts.append("<h2>Suggested next steps</h2><ul>" + "".join(f"<li>{e(c)}</li>" for c in nar["next_steps"]) + "</ul>")
    parts.append("<h2>Appendix A: analysis steps and code</h2>")
    for s in run["steps"]:
        state = "ok" if s["ok"] else f"FAILED: {e(s['error'])}"
        parts.append(f"<details><summary>{e(s['id'])}: {e(s['title'])} ({state})</summary>"
                     f"<p>{e(s['rationale'])}</p><pre>{e(s['code'])}</pre></details>")
    parts.append("<h2>Appendix B: fact ledger</h2><div class='scroll'><table><tr><th>ID</th><th>Source</th><th>Description</th><th>Value</th></tr>")
    for f in run["facts"]:
        parts.append(f"<tr><td>{e(f['id'])}</td><td>{e(f['source'])}</td><td>{e(f['description'])}</td><td>{e(format_value(f['value']))}</td></tr>")
    parts.append("</table></div>")
    u = run["usage"]
    parts.append(f"<h2>Appendix C: run metadata</h2><p class='meta'>Rows: {prof['rows']:,}, columns: {prof['cols']}. "
                 f"LLM calls: {u['calls']}, tokens in/out: {u['input_tokens']:,}/{u['output_tokens']:,}, "
                 f"cost: ${u['cost_usd']:.4f}, LLM latency: {u['latency_s']}s. Stage timings (s): "
                 f"{e(', '.join(f'{k}={v}' for k, v in run['stage_timings'].items()))}</p></body></html>")
    return "".join(parts)


def render_markdown(run: dict, review: dict | None) -> str:
    _, msg = _banner(run, review)
    nar, ver = run["narrative"], run["verification"]
    L = ["# Automated analysis report", f"*Dataset:* {run['dataset']} · *Run:* {run['run_id']} · *Model:* {run['provider']}/{run['model']}",
         "", f"> **{msg}**", "",
         f"Verification: {ver['grounded']} grounded, {ver['weak']} weak, {ver['unsupported']} unsupported of {ver['total']} (score {ver['score']:.0%}).",
         "", "## Summary", nar["summary"], "", "## Findings"]
    for i, f in enumerate(nar["findings"], 1):
        n, bad = _section_stats(run, f"finding {i}")
        flag = "numbers verified" if bad == 0 else f"{bad} unsupported numbers"
        L += [f"### {i}. {f.get('headline', '')}", f["text"], f"*Facts: {', '.join(f.get('fact_ids', []))} ({flag})*", ""]
    if "semantic_checks" in ver:
        L += ["## Semantic verification", "",
              "Separate from the numeric score; only explicit fact labels and same-result comparisons "
              "are checked. Uncertain claims require human review.", ""]
        for check in ver["semantic_checks"]:
            L.append(f"- {check['section']}: {check['status']} — {check['text']} "
                     f"({check['note']}; facts: {', '.join(check['fact_ids'])})")
        L.append("")
    for ch in run.get("charts", []):
        L.append(f"![{ch['title']}]({ch['file']})")
    L += ["", "## Caveats"] + [f"- {c}" for c in nar.get("caveats", [])]
    L += ["", "## Next steps"] + [f"- {c}" for c in nar.get("next_steps", [])]
    return "\n".join(L) + "\n"
