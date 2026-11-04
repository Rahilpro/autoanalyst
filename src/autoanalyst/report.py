"""Render the verified report as self-contained HTML and Markdown."""

from __future__ import annotations

import html
import json
import re
import time
from pathlib import Path

from .charts import to_data_uri
from .facts import format_value

CSS = """
:root{color-scheme:light;--bg:#F8FAFC;--surface:#FFFFFF;--text:#0F172A;--muted:#64748B;--accent:#2563EB;--success:#15803D;--review:#B45309;--error:#DC2626;--border:#E2E8F0;--teal:#0F766E;--violet:#6D28D9;--shadow:0 8px 24px rgba(15,23,42,.06)}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:6.5rem}body{margin:0;background:var(--bg);color:var(--text);font:16px/1.6 Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
a{color:var(--accent);text-underline-offset:3px}a:focus-visible,button:focus-visible,input:focus-visible,summary:focus-visible{outline:3px solid #93C5FD;outline-offset:3px}
.skip-link{position:absolute;left:-9999px;top:1rem;background:#fff;padding:.6rem;border:2px solid var(--accent);border-radius:8px;z-index:20}.skip-link:focus{left:1rem}
.page{max-width:1280px;margin:auto;padding:2rem clamp(1rem,4vw,3rem) 5rem}.hero{padding:clamp(1.5rem,4vw,3rem);border:1px solid var(--border);border-radius:24px;background:var(--surface);box-shadow:var(--shadow)}
.brand{font-size:.8rem;letter-spacing:.12em;text-transform:uppercase;color:var(--accent);font-weight:800}.hero h1{font-size:clamp(2rem,5vw,3.25rem);line-height:1.1;margin:.35rem 0}.subtitle{font-size:1.15rem;color:var(--muted);margin:.35rem 0 1rem}.hero-meta{display:flex;flex-wrap:wrap;gap:.55rem;margin:1.1rem 0}.pill{display:inline-flex;align-items:center;gap:.35rem;padding:.35rem .7rem;border:1px solid var(--border);border-radius:999px;background:#F8FAFC;font-size:.88rem}.objective{max-width:72ch;margin:.75rem 0 0;color:#334155}
.banner{padding:.9rem 1.1rem;border:1px solid transparent;border-radius:14px;margin:1.25rem 0;font-weight:650}.b-ok{background:#F0FDF4;border-color:#BBF7D0;color:var(--success)}.b-warn{background:#FFFBEB;border-color:#FDE68A;color:var(--review)}.b-bad{background:#FEF2F2;border-color:#FECACA;color:var(--error)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:1rem;margin:1.25rem 0}.kpi,.card{background:var(--surface);border:1px solid var(--border);border-radius:16px;padding:1.15rem;box-shadow:var(--shadow)}.kpi-label{display:block;color:var(--muted);font-size:.86rem;font-weight:650}.kpi-value{display:block;margin:.25rem 0;font-size:1.45rem;font-weight:760;letter-spacing:-.025em}.kpi-note,.meta{color:var(--muted);font-size:.88rem}
.nav-wrap{position:sticky;top:0;z-index:10;margin:1rem 0;padding:.65rem 0;background:rgba(248,250,252,.96);backdrop-filter:blur(10px);border-bottom:1px solid var(--border)}.nav{display:flex;gap:.35rem;overflow-x:auto;white-space:nowrap}.nav a{padding:.55rem .75rem;border-radius:9px;color:#334155;text-decoration:none;font-size:.9rem;font-weight:620}.nav a:hover,.nav a:focus-visible{background:#EFF6FF;color:var(--accent)}
.toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:.8rem;margin:1.25rem 0}.search-label{font-weight:650}.search{width:min(100%,32rem);padding:.7rem .85rem;border:1px solid #CBD5E1;border-radius:10px;background:#fff;color:var(--text);font:inherit}.button{border:1px solid var(--border);border-radius:10px;background:#fff;color:var(--text);font:inherit;font-weight:650;padding:.65rem .9rem;cursor:pointer}.button:hover{background:#F1F5F9}.search-status{min-height:1.4em;color:var(--muted);font-size:.88rem}
main section{scroll-margin-top:6.5rem;margin:2.25rem 0}h2{font-size:1.55rem;line-height:1.25;margin:0 0 1rem;letter-spacing:-.02em}h3{font-size:1.08rem;margin:.15rem 0 .45rem}p{margin:.5rem 0 1rem}.section-intro{color:var(--muted);margin-top:-.5rem}.summary-card{font-size:1.05rem}.finding{margin:.8rem 0}.finding summary,.step summary,.diagnostics summary{cursor:pointer;font-weight:700;padding:.2rem 0}.finding-body{padding:.7rem 0 .2rem}.chip{display:inline-block;font:12px ui-monospace,SFMono-Regular,Menlo,monospace;background:#EFF6FF;border:1px solid #BFDBFE;color:#1D4ED8;border-radius:999px;padding:2px 8px;margin:.2rem .2rem .2rem 0;text-decoration:none}.chip.missing{background:#FFF7ED;border-color:#FED7AA;color:#9A3412}.badge{font-size:.84rem;font-weight:700}.badge.ok{color:var(--success)}.badge.bad{color:var(--error)}mark.bad{background:#FEE2E2;color:#991B1B;border-radius:4px;padding:0 3px}
.grid-two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,350px),1fr));gap:1rem}.scroll{overflow-x:auto;border:1px solid var(--border);border-radius:12px;background:#fff}table{border-collapse:collapse;width:100%;font-size:.9rem}td,th{border-bottom:1px solid var(--border);padding:.7rem .8rem;text-align:left;vertical-align:top}th{background:#F1F5F9;color:#334155;font-weight:700}tr:last-child td{border-bottom:0}tbody tr:nth-child(even){background:#FAFCFE}.status-positive{color:var(--success);font-weight:700}.status-negative{color:var(--error);font-weight:700}.status-caution{color:var(--review);font-weight:700}
.chart{margin:0}.chart img{display:block;width:100%;height:auto;max-height:520px;object-fit:contain;border-radius:10px;background:#fff}.chart figcaption{padding:.65rem .1rem 0;color:var(--muted);font-size:.9rem}.chart-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,380px),1fr));gap:1rem}.code{background:#F1F5F9;border:1px solid var(--border);padding:1rem;border-radius:12px;overflow:auto;font: .82rem/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre-wrap;overflow-wrap:anywhere}.diagnostics{margin:.75rem 0}.diagnostics summary{color:#334155}dl.details-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr));gap:.65rem;margin:.5rem 0}dl.details-grid div{padding:.7rem;border:1px solid var(--border);border-radius:10px;background:#fff}dt{font-size:.8rem;color:var(--muted);font-weight:650}dd{margin:.15rem 0 0;overflow-wrap:anywhere}.notice{border-left:4px solid var(--review);background:#FFFBEB;padding:.9rem 1rem;border-radius:0 10px 10px 0}.limitation-list{padding-left:1.25rem}.limitation-list li{margin:.35rem 0}.back-top{position:fixed;right:1rem;bottom:1rem;z-index:12;box-shadow:var(--shadow)}[hidden]{display:none!important}
@media(max-width:640px){.page{padding:1rem .85rem 4rem}.hero{border-radius:16px}.nav-wrap{margin:.5rem -.85rem;padding:.5rem .6rem}.nav a{font-size:.82rem;padding:.5rem .6rem}.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.kpi{padding:.85rem}.kpi-value{font-size:1.15rem}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}*,*::before,*::after{animation-duration:.01ms!important;animation-iteration-count:1!important;transition-duration:.01ms!important}}
@media print{body{background:#fff;color:#111;font-size:10.5pt}.page{max-width:none;margin:0;padding:0}.hero,.kpi,.card{box-shadow:none;border-color:#bbb;break-inside:avoid}.nav-wrap,.toolbar,.back-top{display:none!important}main section{margin:1.2rem 0;break-inside:avoid}a{color:inherit;text-decoration:none}.finding,.step,.diagnostics{break-inside:avoid}details:not([open])>*:not(summary){display:block!important}summary{list-style:none}.chart img{max-height:360px}.scroll{overflow:visible}table{font-size:8.5pt}pre{white-space:pre-wrap}.banner{print-color-adjust:exact;-webkit-print-color-adjust:exact}}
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


def _display(value: object) -> str:
    if value is None:
        return "Unknown"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _details_grid(items: list[tuple[str, object]]) -> str:
    return "<dl class='details-grid'>" + "".join(
        f"<div><dt>{html.escape(label)}</dt><dd>{html.escape(_display(value))}</dd></div>"
        for label, value in items
    ) + "</dl>"


def _status_class(status: object) -> str:
    return {
        "supported": "positive", "grounded": "positive",
        "contradicted": "negative", "unsupported": "negative",
        "uncertain": "caution", "weak": "caution",
    }.get(str(status), "")


def render_html(run: dict, review: dict | None, run_dir: Path) -> str:
    """Render a self-contained, accessible light-theme report from saved run data."""
    e = html.escape
    cls, msg = _banner(run, review)
    nar, ver, prof = run["narrative"], run["verification"], run["profile"]
    facts = _unique_items(run.get("facts", []), "id")
    steps = _unique_items(run.get("steps", []), "id")
    all_steps = run.get("steps", [])
    completed_steps = sum(1 for step in all_steps if step.get("ok"))
    score = ver.get("score")
    score_text = f"{score:.0%}" if isinstance(score, (int, float)) else "Not recorded"
    coverage = ver.get("grounded_ratio")
    coverage_text = f"{coverage:.0%}" if isinstance(coverage, (int, float)) else "Not recorded"
    stage_timings = run.get("stage_timings", {})
    elapsed = stage_timings.get("total")
    elapsed_text = f"{elapsed:.2f} s" if isinstance(elapsed, (int, float)) else "Not recorded"
    created = run.get("created_at")
    run_date = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(created)) if isinstance(created, (int, float)) else _display(created)
    status_label = str(run.get("status", "unknown")).replace("_", " ").title()
    if run.get("status") in ("approved", "rejected") and review is None:
        status_label = "Review record unavailable"
    findings = nar.get("findings", [])
    numeric_checks = ver.get("checks", [])
    semantic_checks = ver.get("semantic_checks", [])
    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<meta name='color-scheme' content='light'><meta name='description' content='AutoAnalyst verified sales analytics report'>"
        f"<title>AutoAnalyst sales report · {e(run['run_id'])}</title><style>{CSS}</style></head><body>",
        "<a class='skip-link' href='#main-content'>Skip to report</a><div class='page'>",
        "<header class='hero' id='top'><div class='brand'>AutoAnalyst</div><h1>AI-Powered Sales Analytics</h1>",
        "<p class='meta'>Automated analysis report</p>",
        f"<p class='subtitle'>Analysis report for {e(run['dataset'])}</p><div class='hero-meta'>",
        f"<span class='pill'>Dataset: {e(run['dataset'])}</span><span class='pill'>Provider/model: {e(run['provider'])}/{e(run['model'])}</span>",
        f"<span class='pill'>Run date: {e(run_date)}</span><span class='pill'>Status: {e(status_label)}</span></div>",
        f"<p class='objective'><strong>Objective:</strong> {e(run.get('goal', 'Not recorded.'))}</p></header>",
        f"<div class='banner {cls}' role='status'><strong>Review status:</strong> {e(msg)}</div>",
        "<div class='kpis' aria-label='Run summary metrics'>",
        f"<article class='kpi'><span class='kpi-label'>Analysis steps</span><span class='kpi-value'>{completed_steps}/{len(all_steps)}</span><span class='kpi-note'>completed</span></article>",
        f"<article class='kpi'><span class='kpi-label'>Execution duration</span><span class='kpi-value'>{e(elapsed_text)}</span><span class='kpi-note'>recorded pipeline total</span></article>",
        f"<article class='kpi'><span class='kpi-label'>Numeric grounding</span><span class='kpi-value'>{e(score_text)}</span><span class='kpi-note'>Fact-ledger verification; not independent factual accuracy</span></article>",
        f"<article class='kpi'><span class='kpi-label'>Numeric coverage</span><span class='kpi-value'>{e(coverage_text)}</span><span class='kpi-note'>grounded ratio recorded by verifier</span></article>",
        f"<article class='kpi'><span class='kpi-label'>Human review</span><span class='kpi-value'>{e(status_label)}</span><span class='kpi-note'>approval is a reviewer decision, not proof</span></article></div>",
        "<div class='toolbar'><label class='search-label' for='report-search'>Search report sections</label>",
        "<input class='search' type='search' id='report-search' placeholder='Filter by a term…' aria-describedby='search-status'>",
        "<button class='button' type='button' id='print-report'>Print / Save PDF</button><span class='search-status' id='search-status' aria-live='polite'></span></div>",
        "<div class='nav-wrap'><nav class='nav' aria-label='Report sections'>",
    ]
    nav = [
        ("overview", "Overview"), ("key-findings", "Key Findings"), ("data-quality", "Data Quality"),
        ("analysis-steps", "Analysis Steps"), ("visualizations", "Visualizations"),
        ("verification", "Verification"), ("review-limitations", "Review &amp; Limitations"),
        ("run-details", "Run Details"),
    ]
    parts.extend(f"<a href='#{anchor}'>{label}</a>" for anchor, label in nav)
    parts.extend(["</nav></div>", "<main id='main-content'>"])

    parts.append('<section id="overview" data-report-section><h2>Overview</h2><div class="card summary-card">'
                 f"{_mark(nar.get('summary', ''), 'summary', run) or '<p>No summary was produced.</p>'}</div></section>")

    parts.append('<section id="key-findings" data-report-section><h2>Key Findings</h2>')
    if not findings:
        parts.append("<p>No narrative findings were produced.</p>")
    for i, finding in enumerate(findings, 1):
        count, bad = _section_stats(run, f"finding {i}")
        badge = (f"<span class='badge ok'>✓ {count} numbers supported by ledger checks</span>" if bad == 0
                 else f"<span class='badge bad'>⚠ {bad} of {count} numbers unsupported</span>")
        refs = _html_fact_refs(finding.get("fact_ids", []), facts)
        parts.append(f"<details class='card finding' data-searchable><summary>{i}. {e(finding.get('headline', 'Finding'))}</summary>"
                     f"<div class='finding-body'><p>{_mark(finding.get('text', ''), f'finding {i}', run)}</p>"
                     f"<div>{refs}</div><p>{badge}</p></div></details>")
    parts.append("</section>")

    parts.append('<section id="data-quality" data-report-section><h2>Data Quality</h2>')
    parts.append("<div class='card'><h3>Profile summary</h3>" + _details_grid([
        ("Rows", prof.get("rows")), ("Columns", prof.get("cols")),
        ("Duplicates dropped", prof.get("duplicates_dropped", "Not recorded")),
    ]) + "</div>")
    columns = prof.get("columns", [])
    if columns:
        parts.append("<h3>Column profile</h3><div class='scroll'><table><thead><tr><th>Column</th><th>Type</th><th>Kind</th><th>Missing</th><th>Unique values</th><th>PII flag</th></tr></thead><tbody>")
        for column in columns:
            missing = column.get("missing_pct")
            missing_text = f"{missing}%" if isinstance(missing, (int, float)) else _display(missing)
            parts.append("<tr data-searchable>" + "".join(
                f"<td>{e(value)}</td>" for value in (
                    column.get("name", ""), column.get("dtype", ""), column.get("kind", ""),
                    missing_text, _display(column.get("n_unique")),
                    "Yes" if column.get("pii_suspected") else "No",
                )
            ) + "</tr>")
        parts.append("</tbody></table></div>")
    if run.get("issues"):
        parts.append("<h3>Data quality warnings</h3><ul class='card'>" + "".join(
            f"<li data-searchable>{e(issue.get('message', 'Unspecified issue'))}</li>" for issue in run["issues"]
        ) + "</ul>")
    if run.get("cleaning_log"):
        parts.append("<details class='card diagnostics'><summary>Cleaning and validation actions</summary><ul>" + "".join(
            f"<li>{e(item)}</li>" for item in run["cleaning_log"]
        ) + "</ul></details>")
    correlations = prof.get("top_correlations", [])
    if correlations:
        parts.append("<details class='card diagnostics'><summary>Profile correlations</summary><ul>" + "".join(
            f"<li>{e(_display(item))}</li>" for item in correlations
        ) + "</ul></details>")
    parts.append("</section>")

    parts.append('<section id="analysis-steps" data-report-section><h2>Analysis Steps</h2><p class="section-intro">Appendix A · Generated code and execution details are available below each step.</p>')
    if not all_steps:
        parts.append("<p>No analysis-step records were saved.</p>")
    for step in all_steps:
        step_id = str(step.get("id", "unknown"))
        anchor = f' id="step-{e(step_id, quote=True)}"' if STEP_ID.fullmatch(step_id) and steps.get(step_id) is step else ""
        state = "Completed" if step.get("ok") else f"Failed: {_display(step.get('error'))}"
        parts.append(f"<details class='card step' data-searchable{anchor}><summary>{e(step_id)} · {e(step.get('title', 'Untitled step'))} — {e(state)}</summary>"
                     f"<p><strong>Rationale:</strong> {e(step.get('rationale', 'Not recorded.'))}</p>")
        if not step.get("ok"):
            parts.append(f"<p class='notice'><strong>Step failure:</strong> {e(step.get('error') or 'Error details unavailable.')}</p>")
        if step.get("code"):
            parts.append(f"<h3>Executed code</h3><pre class='code'><code>{e(step['code'])}</code></pre>")
        parts.append("</details>")
    parts.append("</section>")

    parts.append('<section id="visualizations" data-report-section><h2>Visualizations</h2><div class="chart-grid">')
    charts = run.get("charts", [])
    if not charts:
        parts.append("<p>No charts were recorded for this run.</p>")
    for chart in charts:
        title = chart.get("title", "Analysis chart")
        chart_path = run_dir / chart.get("file", "")
        try:
            png = chart_path.read_bytes() if chart_path.is_file() else b""
        except OSError:
            png = b""
        if png:
            step_id = chart.get("step_id")
            step_link = (f" · <a href='#step-{e(step_id, quote=True)}'>{e(step_id)}</a>"
                         if step_id and STEP_ID.fullmatch(str(step_id)) and str(step_id) in steps else "")
            parts.append(f"<figure class='card chart' data-searchable><img loading='lazy' alt='{e(title, quote=True)}' title='{e(title, quote=True)}' src='{to_data_uri(png)}'>"
                         f"<figcaption><strong>{e(title)}</strong>{step_link}<br><span>Original saved chart image; its plotted values are unchanged.</span></figcaption></figure>")
        else:
            parts.append(f"<p class='card meta' data-searchable>Chart unavailable: {e(title)} (missing or unreadable file: {e(chart.get('file', 'unknown'))}).</p>")
    parts.append("</div></section>")

    parts.append('<section id="verification" data-report-section><h2>Verification</h2><div class="grid-two">')
    parts.append("<article class='card'><h3>Numeric grounding</h3>" + _details_grid([
        ("Score", score_text), ("Grounded", ver.get("grounded")), ("Weak", ver.get("weak")),
        ("Unsupported", ver.get("unsupported")), ("Ignored", ver.get("ignored")), ("Checked total", ver.get("total")),
    ]) + "<p>Numeric grounding compares narrative claims with the internal fact ledger. It is not independent factual accuracy.</p></article>")
    semantic_counts = {name: sum(1 for item in semantic_checks if item.get("status") == name)
                       for name in ("supported", "contradicted", "uncertain")}
    semantic_present = [(label.title(), count) for label, count in semantic_counts.items() if count]
    if semantic_counts["uncertain"]:
        semantic_note = "Semantic checks are separate from numeric grounding. Uncertain claims are not confirmed contradictions and remain reviewable."
    elif semantic_counts["contradicted"]:
        semantic_note = "Semantic checks are separate from numeric grounding; contradicted claims require review."
    else:
        semantic_note = "Semantic checks are separate from numeric grounding."
    parts.append("<article class='card'><h3>Semantic verification</h3>"
                 f"<p>{e(semantic_note)}</p>" + (_details_grid(semantic_present) if semantic_present else "<p>No semantic classifications were recorded.</p>")
                 + "</article></div>")
    if numeric_checks:
        parts.append("<h3>Numeric claim checks</h3><div class='scroll'><table><thead><tr><th>Section</th><th>Status</th><th>Claim</th><th>Fact</th><th>Verifier note</th></tr></thead><tbody>")
        for check in numeric_checks:
            fact_id = check.get("fact_id")
            fact_html = _html_fact_refs([fact_id], facts) if fact_id else "—"
            parts.append(f"<tr data-searchable><td>{e(check.get('section', ''))}</td>"
                         f"<td class='status-{_status_class(check.get('status'))}'>{e(check.get('status', 'unknown'))}</td>"
                         f"<td>{e(check.get('text', ''))}</td><td>{fact_html}</td><td>{e(check.get('note') or '—')}</td></tr>")
        parts.append("</tbody></table></div>")
    if semantic_checks:
        parts.append("<h3>Semantic claim checks</h3><div class='grid-two'>")
        for check in semantic_checks:
            refs = _html_fact_refs(check.get("fact_ids", []), facts)
            parts.append(f"<article class='card' data-searchable><p><strong>{e(check.get('section', ''))}</strong> · "
                         f"<span class='status-{_status_class(check.get('status'))}'>{e(check.get('status', 'unknown'))}</span></p>"
                         f"<p>{e(check.get('text', ''))}</p><p>{e(check.get('note', ''))}</p>{refs}</article>")
        parts.append("</div>")
    warnings = _verification_warnings(run)
    if warnings:
        parts.append("<details class='card diagnostics' open><summary>Verification warnings and invalid references</summary><ul>" + "".join(
            f"<li data-searchable>{e(warning)}</li>" for warning in warnings
        ) + "</ul></details>")
    if run.get("bad_refs") or ver.get("bad_refs"):
        parts.append("<p class='notice'>Invalid fact references are listed above; unavailable evidence is not inferred.</p>")
    raw = run.get("raw_verification")
    if raw:
        parts.append("<details class='card diagnostics'><summary>Pre-repair verification detail</summary>" + _details_grid([
            ("Score", raw.get("score")), ("Grounded", raw.get("grounded")), ("Weak", raw.get("weak")),
            ("Unsupported", raw.get("unsupported")), ("Total", raw.get("total")),
        ]) + "<p>Raw checks are preserved in the saved run; current verified checks above remain separate.</p></details>")
    parts.append("</section>")

    parts.append('<section id="review-limitations" data-report-section><h2>Review &amp; Limitations</h2>')
    parts.append(f"<div class='banner {cls}'><strong>{e(status_label)}:</strong> {e(msg)}</div>")
    if run.get("review_reasons"):
        parts.append("<div class='notice'><strong>Why review is required</strong><ul>" + "".join(
            f"<li>{e(reason)}</li>" for reason in run["review_reasons"]
        ) + "</ul></div>")
    if nar.get("caveats"):
        parts.append("<h3>Report caveats</h3><ul class='card'>" + "".join(
            f"<li data-searchable>{e(caveat)}</li>" for caveat in nar["caveats"]
        ) + "</ul>")
    if nar.get("next_steps"):
        parts.append("<h3>Suggested next steps</h3><ul class='card'>" + "".join(
            f"<li data-searchable>{e(step)}</li>" for step in nar["next_steps"]
        ) + "</ul>")
    parts.append("<h3>Evidence limitations</h3><ul class='limitation-list'>" + "".join(
        f"<li>{e(note)}</li>" for note in _evidence_notes(run)
    ) + "</ul><p class='meta'>No independent factual accuracy score is recorded for this run.</p></section>")

    parts.append('<section id="run-details" data-report-section><h2>Run Details</h2><p class="section-intro">Appendix C · Run metadata</p><div class="card"><h3>Run metadata</h3>' + _details_grid([
        ("Run ID", run.get("run_id")), ("Dataset", run.get("dataset")), ("Created", run_date),
        ("Provider", run.get("provider")), ("Model", run.get("model")), ("Status", status_label),
        ("Goal", run.get("goal")), ("Rows", prof.get("rows")), ("Columns", prof.get("cols")),
        ("Repairs", run.get("repairs")), ("Fallback narrative", run.get("fallback")),
    ]) + "</div>")
    usage = run.get("usage", {})
    usage_fields = [
        ("LLM calls", usage.get("calls")), ("Provider request attempts", usage.get("provider_request_attempts")),
        ("Unknown-usage calls", usage.get("unknown_usage_calls")), ("Usage status", usage.get("usage_status")),
        ("Usage complete", usage.get("usage_complete")), ("Input tokens (total)", usage.get("input_tokens")),
        ("Output tokens (total)", usage.get("output_tokens")),
        ("Measured input tokens (partial if incomplete)", usage.get("measured_input_tokens")),
        ("Measured output tokens (partial if incomplete)", usage.get("measured_output_tokens")),
        ("Saved cost field", usage.get("cost_usd")), ("Estimated cost", usage.get("estimated_cost_usd")),
        ("Measured cost (partial if incomplete)", usage.get("measured_cost_usd")),
        ("Cost estimate status", usage.get("cost_estimate_status")),
        ("Paid-tier-equivalent cost", usage.get("paid_tier_equivalent_cost_usd")),
        ("Measured paid-tier-equivalent cost", usage.get("measured_paid_tier_equivalent_cost_usd")),
        ("Billable cost", usage.get("billable_cost_usd")),
        ("Billable-cost status", usage.get("billable_cost_status")),
        ("Confirmed billable cost", usage.get("confirmed_billable_cost_usd")),
        ("Provider invoice cost", usage.get("provider_invoice_cost_usd")),
        ("LLM latency (seconds)", usage.get("latency_s")),
    ]
    parts.append("<div class='card'><h3>Usage and cost accounting</h3>" + _details_grid(usage_fields)
                 + "<p>Unknown usage remains unknown. Partial measured tokens and paid-tier-equivalent estimates are not provider invoice totals.</p></div>")
    if usage.get("provider_retry_events"):
        parts.append("<details class='card diagnostics'><summary>Sanitized provider retry events</summary><pre class='code'>" +
                     e(_display(usage["provider_retry_events"])) + "</pre></details>")
    call_rows = run.get("llm_calls", [])
    if call_rows:
        parts.append("<details class='card diagnostics'><summary>Per-call metadata</summary><div class='scroll'><table><thead><tr><th>Stage</th><th>Model</th><th>Input</th><th>Output</th><th>Latency</th><th>Cost field</th><th>Paid-equivalent estimate</th><th>Billable cost</th></tr></thead><tbody>")
        for call in call_rows:
            parts.append("<tr>" + "".join(f"<td>{e(_display(call.get(key)))}</td>" for key in (
                "stage", "model", "input_tokens", "output_tokens", "latency_s", "cost_usd",
                "paid_tier_equivalent_cost_usd", "billable_cost_usd",
            )) + "</tr>")
        parts.append("</tbody></table></div></details>")
    if stage_timings:
        parts.append("<details class='card diagnostics'><summary>Pipeline stage timings</summary><div class='scroll'><table><thead><tr><th>Stage</th><th>Seconds</th></tr></thead><tbody>" + "".join(
            f"<tr><td>{e(stage)}</td><td>{e(_display(duration))}</td></tr>" for stage, duration in stage_timings.items()
        ) + "</tbody></table></div></details>")
    parts.append("<h3>Appendix B · Fact ledger</h3><div class='scroll'><table><thead><tr><th>Fact ID</th><th>Source step</th><th>Description</th><th>Computed value</th></tr></thead><tbody>")
    for fact in run.get("facts", []):
        fid = str(fact.get("id", ""))
        anchor = f' id="fact-{e(fid, quote=True)}"' if FACT_ID.fullmatch(fid) and facts.get(fid) is fact else ""
        parts.append(f"<tr{anchor} data-searchable><td>{e(fid)}</td><td>{_html_fact_source(fact.get('source'), steps)}</td>"
                     f"<td>{e(fact.get('description', ''))}</td><td>{e(format_value(fact.get('value')))}</td></tr>")
    parts.append("</tbody></table></div></section></main>")
    parts.append("<button class='button back-top' id='back-to-top' type='button' aria-label='Back to top'>Back to top ↑</button>")
    parts.append("""<script>
(() => {
  const search = document.getElementById('report-search');
  const status = document.getElementById('search-status');
  const sections = [...document.querySelectorAll('[data-report-section]')];
  search.addEventListener('input', () => {
    const query = search.value.trim().toLocaleLowerCase();
    let visible = 0;
    sections.forEach(section => {
      const match = !query || section.textContent.toLocaleLowerCase().includes(query);
      section.hidden = !match;
      if (match) visible += 1;
    });
    status.textContent = query ? `${visible} matching section${visible === 1 ? '' : 's'}` : '';
  });
  document.getElementById('print-report').addEventListener('click', () => window.print());
  document.getElementById('back-to-top').addEventListener('click', () => {
    document.getElementById('top').scrollIntoView({behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
  });
  document.querySelectorAll('.nav a').forEach(link => link.addEventListener('click', event => {
    const target = document.querySelector(link.getAttribute('href'));
    if (!target) return;
    event.preventDefault();
    target.scrollIntoView({behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
    target.setAttribute('tabindex', '-1');
    target.focus({preventScroll: true});
  }));
})();
</script></div></body></html>""")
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
