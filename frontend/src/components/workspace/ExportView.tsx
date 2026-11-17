"use client";

import { useMemo, useState } from "react";
import { CheckCircle2, Download, FileCode2, FileImage, FileText, ShieldCheck } from "lucide-react";
import type { ExperimentResult } from "@/lib/datasets/experiments";
import type { AnalysisUIState } from "@/lib/datasets/analysis-state";
import type { CleaningState, DatasetAnalysis, DatasetMetadata } from "@/lib/datasets/types";

function escapeHtml(value: unknown): string {
  return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
}

function escapeMarkdown(value: unknown): string {
  return String(value ?? "").replaceAll("\n", " ").replace(/[\\`*_{}\[\]()#+\-.!|>]/g, "\\$&").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}

function dataUri(svg: string): string {
  const bytes = new TextEncoder().encode(svg);
  let binary = "";
  for (let index = 0; index < bytes.length; index += 0x8000) binary += String.fromCharCode(...bytes.subarray(index, index + 0x8000));
  return `data:image/svg+xml;base64,${btoa(binary)}`;
}

function downloadBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url; anchor.download = name; anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function createStandaloneHtmlReport(metadata: DatasetMetadata, analysis: DatasetAnalysis, cleaning: CleaningState, experiment: ExperimentResult | null, chart: { title: string; svg: string } | null) {
  const columns = analysis.columns.map((column) => {
    let details = "";
    if (column.kind === "numeric") details = `Valid n=${column.validCount}; mean=${column.mean ?? "n/a"}; median=${column.median ?? "n/a"}; SD=${column.standardDeviation ?? "n/a"}; range=${column.min ?? "n/a"}–${column.max ?? "n/a"}; Q1=${column.q1 ?? "n/a"}; Q3=${column.q3 ?? "n/a"}; IQR outliers=${column.outlierCount}.`;
    else if (column.kind === "date") details = `Valid=${column.validCount}; earliest=${column.earliest ?? "n/a"}; latest=${column.latest ?? "n/a"}; invalid=${column.invalidCount}.`;
    else details = `Valid=${column.validCount}; distinct=${column.uniqueCount}; top values=${column.topValues.map((item) => `${item.value} (${item.count})`).join(", ") || "none"}.`;
    return `<tr><th scope="row">${escapeHtml(column.name)}</th><td>${escapeHtml(column.kind)}</td><td>${column.missingCount}</td><td>${column.invalidCount}</td><td>${escapeHtml(details)}</td></tr>`;
  }).join("");
  const findings = analysis.findings.map((finding) => `<li><h3>${escapeHtml(finding.title)}</h3><p>${escapeHtml(finding.explanation)}</p><p><strong>Columns:</strong> ${escapeHtml(finding.columns.join(", ") || "Dataset")}</p><dl>${finding.evidence.map((entry) => `<dt>${escapeHtml(entry.label)}</dt><dd>${escapeHtml(entry.value)}</dd>`).join("")}</dl><p><strong>Method:</strong> ${escapeHtml(finding.method ?? "Deterministic rule-based observation")}</p></li>`).join("");
  const audit = cleaning.audit.map((entry, index) => `<li><strong>${index + 1}. ${escapeHtml(entry.kind)}</strong> — ${escapeHtml(entry.columns.join(", ") || "all columns")}${entry.constant === undefined ? "" : `; replacement value ${escapeHtml(entry.constant)}`}; ${escapeHtml(new Date(entry.timestamp).toLocaleString())}; rows ${entry.rowsBefore} → ${entry.rowsAfter}; affected ${entry.rowsAffected}; selected missing ${entry.missingBefore} → ${entry.missingAfter}.</li>`).join("");
  const experimentSection = experiment ? `<section><h2>Two-group comparison</h2><p>${escapeHtml(experiment.verdict)}</p><p>Method: ${escapeHtml(experiment.method)} · randomized assignment: ${experiment.config.randomized ? "user-declared" : "no; observational"}.</p><p>Group column ${escapeHtml(experiment.config.groupColumn)} · metric ${escapeHtml(experiment.config.metricColumn)} (${escapeHtml(experiment.config.metricKind)}).</p><table><thead><tr><th>Group</th><th>Valid n</th><th>Missing/invalid excluded</th><th>Observed metric</th></tr></thead><tbody><tr><th>Control · ${escapeHtml(experiment.config.controlValue)}</th><td>${experiment.control.n}</td><td>${experiment.control.excluded}</td><td>${experiment.config.metricKind === "binary" ? `${experiment.control.successes} successes (${experiment.control.rate}%)` : `mean ${experiment.control.mean}; SD ${experiment.control.standardDeviation}`}</td></tr><tr><th>Treatment · ${escapeHtml(experiment.config.treatmentValue)}</th><td>${experiment.treatment.n}</td><td>${experiment.treatment.excluded}</td><td>${experiment.config.metricKind === "binary" ? `${experiment.treatment.successes} successes (${experiment.treatment.rate}%)` : `mean ${experiment.treatment.mean}; SD ${experiment.treatment.standardDeviation}`}</td></tr></tbody></table><p>Difference (treatment − control): ${escapeHtml(experiment.difference)}${experiment.config.metricKind === "binary" ? " percentage points" : ""} · relative lift: ${escapeHtml(experiment.relativeLift ?? "undefined; control value is zero")} · test statistic: ${escapeHtml(experiment.statistic ?? "undefined")} · df: ${escapeHtml(experiment.degreesOfFreedom ?? "n/a")} · two-sided p: ${escapeHtml(experiment.pValue ?? "not reported")} · 95% CI: ${escapeHtml(experiment.confidenceInterval?.join(" to ") ?? "not available")} · ${escapeHtml(experiment.effectSizeName)}: ${escapeHtml(experiment.effectSize ?? "undefined")}.</p><p>${escapeHtml(experiment.warning)}</p><p>${escapeHtml(experiment.config.randomized ? "The user marked assignment randomized; this report does not verify the design." : "Observational association; causal conclusions are not established.")}</p></section>` : "";
  const image = chart ? `<figure><figcaption>${escapeHtml(chart.title)}</figcaption><img alt="${escapeHtml(chart.title)}" src="${dataUri(chart.svg)}"></figure>` : "";
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AutoAnalyst report — ${escapeHtml(metadata.filename)}</title><style>
    :root{color-scheme:light;font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#17243a;background:#fff}body{max-width:1050px;margin:0 auto;padding:42px 28px}h1,h2,h3{line-height:1.2}h1{font-size:32px;color:#10244a}h2{margin-top:36px;padding-bottom:8px;border-bottom:1px solid #dce5f2;color:#163b78}h3{font-size:18px}p,li,td,th,dd,dt{overflow-wrap:anywhere}.meta,.summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:12px}.meta div,.summary div{padding:13px;border:1px solid #dce5f2;border-radius:10px;background:#f7f9fc}.meta small,.summary small{display:block;color:#52637c}.meta strong,.summary strong{display:block;font-size:19px;color:#173e80}table{width:100%;border-collapse:collapse}th,td{text-align:left;vertical-align:top;padding:9px;border-bottom:1px solid #e2e8f0}thead th{background:#f0f5fb}ul{padding-left:22px}li{margin:0 0 15px}dl{display:grid;grid-template-columns:minmax(140px,auto) 1fr;gap:4px 12px}dt{font-weight:650}dd{margin:0}figure{margin:20px 0;padding:15px;border:1px solid #dce5f2;border-radius:12px}figure img{display:block;width:100%;height:auto}figcaption{font-weight:700;margin-bottom:12px}.notice{padding:12px;background:#eef5ff;border-left:3px solid #2563eb}@media print{body{max-width:none;padding:0;font-size:11pt}h2{break-after:avoid}li,figure,table{break-inside:avoid}.meta div,.summary div{background:#fff}}
  </style></head><body><header><p>AutoAnalyst · Browser-generated analysis</p><h1>Analysis report</h1><p>Generated ${escapeHtml(new Date().toLocaleString())}</p></header><section><h2>Dataset overview</h2><p class="notice">This report summarizes the ${cleaning.active ? "cleaned working dataset" : "original dataset"}. It does not contain the complete raw dataset.</p><div class="meta"><div><small>Filename</small><strong>${escapeHtml(metadata.filename)}</strong></div><div><small>Format</small><strong>${escapeHtml(metadata.format)}</strong></div><div><small>File size</small><strong>${(metadata.fileSizeBytes / 1024 / 1024).toFixed(2)} MB</strong></div><div><small>Rows × columns</small><strong>${analysis.totalRows.toLocaleString()} × ${analysis.totalColumns}</strong></div></div></section><section><h2>Data quality</h2><div class="summary"><div><small>Completeness</small><strong>${analysis.completenessPercent.toFixed(2)}%</strong></div><div><small>Missing cells</small><strong>${analysis.totalMissing.toLocaleString()} (${analysis.missingPercent.toFixed(2)}%)</strong></div><div><small>Complete rows</small><strong>${analysis.completeRows.toLocaleString()}</strong></div><div><small>Exact duplicate rows</small><strong>${analysis.duplicateRows.toLocaleString()} (${analysis.duplicatePercent.toFixed(2)}%)</strong></div><div><small>Detectable invalid values</small><strong>${analysis.invalidValueCount.toLocaleString()}</strong></div><div><small>IQR outlier flags</small><strong>${analysis.totalOutliers.toLocaleString()}</strong></div></div><p>Completeness is non-missing cells divided by all cells. Duplicate rate is repeated exact rows divided by row count. Numeric/date invalid counts include non-missing values that fail their selected type interpretation. Outlier flags use Q1 − 1.5×IQR and Q3 + 1.5×IQR.</p></section><section><h2>Column statistics</h2><div style="overflow-wrap:anywhere"><table><thead><tr><th>Column</th><th>Type</th><th>Missing</th><th>Invalid</th><th>Statistics</th></tr></thead><tbody>${columns}</tbody></table></div></section><section><h2>Evidence-backed findings</h2>${findings ? `<ul>${findings}</ul>` : "<p>No findings met the current deterministic rules.</p>"}</section>${image ? `<section><h2>Selected visualization</h2>${image}</section>` : ""}${experimentSection}<section><h2>Cleaning audit</h2><p>State: ${cleaning.active ? "cleaned working data" : "original data"}; rows now ${cleaning.rows.toLocaleString()}. Excluded export columns: ${escapeHtml(cleaning.excludedColumns.join(", ") || "none")}.</p>${audit ? `<ol>${audit}</ol>` : "<p>No cleaning operations applied.</p>"}</section><section><h2>Statistical assumptions and limitations</h2><ul><li>Numeric summaries use valid values only; standard deviation in the existing EDA is the population standard deviation.</li><li>Quartiles use linear interpolation at (n−1)×p; outlier labels are screening flags, not proof of error.</li><li>Pearson correlations use pairwise complete observations and describe association, not causation. Large analyses may use the documented systematic sampling shown in the findings.</li><li>Any experiment test requires independent observations and a valid group/metric definition. Observational comparisons do not establish causality; randomized status is user-declared.</li><li>This offline report contains aggregate results and the selected chart. It does not include all source rows.</li></ul></section><footer><p>AutoAnalyst · Generated entirely in the visitor’s browser.</p></footer></body></html>`;
}

export function reportMarkdown(metadata: DatasetMetadata, analysis: DatasetAnalysis, cleaning: CleaningState, experiment: ExperimentResult | null) {
  const md = escapeMarkdown;
  const columnSummaries = analysis.columns.map((column) => {
    const statistics = column.kind === "numeric"
      ? `valid ${column.validCount}; mean ${column.mean ?? "n/a"}; median ${column.median ?? "n/a"}; SD ${column.standardDeviation ?? "n/a"}; min ${column.min ?? "n/a"}; max ${column.max ?? "n/a"}; Q1 ${column.q1 ?? "n/a"}; Q3 ${column.q3 ?? "n/a"}; IQR ${column.iqr ?? "n/a"}; IQR outliers ${column.outlierCount}`
      : column.kind === "date"
        ? `valid dates ${column.validCount}; earliest ${column.earliest ?? "n/a"}; latest ${column.latest ?? "n/a"}; invalid dates ${column.invalidCount}`
        : `valid ${column.validCount}; distinct ${column.uniqueCount}; top values ${column.topValues.map((item) => `${item.value} (${item.count})`).join(", ") || "none"}`;
    return `- **${md(column.name)} (${md(column.kind)})** — missing ${column.missingCount} (${column.missingPercent.toFixed(2)}%); invalid ${column.invalidCount}; ${md(statistics)}.`;
  }).join("\n");
  const findings = analysis.findings.map((item) => `- **${md(item.title)}** — ${md(item.explanation)}\n  - Columns: ${md(item.columns.join(", ") || "Dataset")}\n  - Evidence: ${item.evidence.map((entry) => `${md(entry.label)} = ${md(entry.value)}`).join("; ") || "none"}\n  - Method: ${md(item.method ?? "Deterministic rule-based observation")}`).join("\n");
  const audit = cleaning.audit.map((item, index) => `${index + 1}\\. ${md(item.kind)} (${md(item.columns.join(", ") || "all columns")})${item.constant === undefined ? "" : `; replacement ${md(item.constant)}`}; ${md(new Date(item.timestamp).toLocaleString())}; rows ${item.rowsBefore} → ${item.rowsAfter}; ${item.rowsAffected} affected; selected missing ${item.missingBefore} → ${item.missingAfter}.`).join("\n");
  const observed = (group: ExperimentResult["control"]) => experiment?.config.metricKind === "binary"
    ? `${group.successes} successes / ${group.n} valid (${group.rate}%); ${group.excluded} missing/invalid excluded`
    : `mean ${group.mean}; SD ${group.standardDeviation}; n=${group.n}; ${group.excluded} missing/invalid excluded`;
  const experimentSummary = experiment ? `${md(experiment.verdict)}\n\nMethod: ${md(experiment.method)}. Metric ${md(experiment.config.metricColumn)} (${md(experiment.config.metricKind)}); group column ${md(experiment.config.groupColumn)}.\n\n- Control ${md(experiment.config.controlValue)}: ${md(observed(experiment.control))}\n- Treatment ${md(experiment.config.treatmentValue)}: ${md(observed(experiment.treatment))}\n- Difference (treatment − control): ${md(experiment.difference)}${experiment.config.metricKind === "binary" ? " percentage points" : ""}\n- Relative lift: ${md(experiment.relativeLift ?? "undefined; control value is zero")}\n- Test statistic: ${md(experiment.statistic ?? "undefined")}; degrees of freedom: ${md(experiment.degreesOfFreedom ?? "not applicable")}; two-sided p-value: ${md(experiment.pValue ?? "not reported")}\n- 95% CI: ${md(experiment.confidenceInterval?.join(" to ") ?? "not available")}\n- ${md(experiment.effectSizeName)}: ${md(experiment.effectSize ?? "undefined")}\n- Randomized assignment: ${experiment.config.randomized ? "user-declared, not independently verified" : "not declared; observational comparison"}\n\n${md(experiment.warning)}\n` : "No experiment result included.";
  return `# AutoAnalyst analysis report\n\nGenerated: ${new Date().toISOString()}\n\n- Dataset: ${md(metadata.filename)}\n- Format: ${md(metadata.format)}\n- State: ${cleaning.active ? "cleaned working data" : "original data"}\n- Rows × columns: ${analysis.totalRows} × ${analysis.totalColumns}\n- Completeness: ${analysis.completenessPercent.toFixed(2)}%\n- Missing values: ${analysis.totalMissing} (${analysis.missingPercent.toFixed(2)}%)\n- Exact duplicates: ${analysis.duplicateRows} (${analysis.duplicatePercent.toFixed(2)}%)\n- Invalid typed values: ${analysis.invalidValueCount}\n- IQR outlier flags: ${analysis.totalOutliers}\n\n## Column statistics\n\n${columnSummaries}\n\n## Findings\n\n${findings || "No findings met the current rules."}\n\n## Experiment\n\n${experimentSummary}\n\n## Cleaning audit\n\n${audit || "No operations applied."}\n\n## Limitations\n\nDescriptive statistics use the detected/overridden types; correlations are associations, not causes. Randomized status is user-declared and not verified. This report omits complete raw rows.\n`;
}

export default function ExportView({ metadata, cleaning, analysisState, experiment, chartSvg, onDownloadCsv, csvBusy, csvNotice, onOpenVisualize, onOpenAnalyze }: {
  metadata: DatasetMetadata;
  cleaning: CleaningState;
  analysisState: AnalysisUIState;
  experiment: ExperimentResult | null;
  chartSvg: { title: string; svg: string } | null;
  onDownloadCsv: () => void;
  csvBusy: boolean;
  csvNotice: string;
  onOpenVisualize: () => void;
  onOpenAnalyze: () => void;
}) {
  const analysis = analysisState.analysis;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [downloadNotice, setDownloadNotice] = useState("");
  const summary = useMemo(() => analysis ? reportMarkdown(metadata, analysis, cleaning, experiment) : "", [analysis, metadata, cleaning, experiment]);
  const filename = metadata.filename.replace(/\.[^.]+$/, "") || "autoanalyst";
  const exportPng = async () => {
    if (!chartSvg) { setError("No chart is available. Open Visualize, create a chart, then return here to export it."); return; }
    setBusy(true); setError("");
    let svgUrl: string | null = null;
    try {
      const svgBlob = new Blob([chartSvg.svg], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(svgBlob); svgUrl = url;
      const image = new Image();
      image.decoding = "async";
      await new Promise<void>((resolve, reject) => { image.onload = () => resolve(); image.onerror = () => reject(new Error("The selected chart could not be rendered as an image.")); image.src = url; });
      const canvas = document.createElement("canvas"); canvas.width = 1600; canvas.height = 900;
      const context = canvas.getContext("2d"); if (!context) throw new Error("Canvas export is unavailable in this browser.");
      const rootStyle = getComputedStyle(document.documentElement);
      context.fillStyle = rootStyle.getPropertyValue("--surface").trim() || "#ffffff"; context.fillRect(0, 0, canvas.width, canvas.height);
      context.fillStyle = rootStyle.getPropertyValue("--foreground").trim() || "#17243a"; context.font = "650 28px system-ui, sans-serif"; context.textBaseline = "top"; context.fillText(chartSvg.title, 56, 36, canvas.width - 112);
      const contentY = 92; const contentHeight = canvas.height - contentY - 25;
      const scale = Math.min((canvas.width - 40) / image.width, contentHeight / image.height);
      const width = image.width * scale; const height = image.height * scale;
      context.drawImage(image, (canvas.width - width) / 2, contentY + (contentHeight - height) / 2, width, height);
      const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/png"));
      if (!blob || !blob.size) throw new Error("The browser returned an empty PNG.");
      downloadBlob(blob, `${filename}-chart.png`);
      setDownloadNotice("PNG download started.");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "PNG export failed."); }
    finally { if (svgUrl) URL.revokeObjectURL(svgUrl); setBusy(false); }
  };
  const exportHtml = () => {
    if (!analysis) return;
    downloadBlob(new Blob([createStandaloneHtmlReport(metadata, analysis, cleaning, experiment, chartSvg)], { type: "text/html;charset=utf-8" }), `${filename}-report.html`); setDownloadNotice("HTML report download started.");
  };
  const exportMd = () => { if (summary) { downloadBlob(new Blob([summary], { type: "text/markdown;charset=utf-8" }), `${filename}-report.md`); setDownloadNotice("Markdown report download started."); } };
  const exportCsv = () => { setDownloadNotice(""); onDownloadCsv(); };

  return <main className="workspace-view" aria-labelledby="export-title"><div className="workspace-view-heading"><div><span className="eyebrow eyebrow-blue">LOCAL DOWNLOADS · NO SERVER TRANSFER</span><h2 id="export-title">Export your work</h2><p>Files are generated in this browser from the active dataset version and saved directly to your device.</p></div></div>
    <div className="workspace-card export-version-banner"><ShieldCheck size={16} /><span>Dataset version: <strong>{cleaning.active ? "Cleaned working dataset" : "Original dataset"}</strong> · {metadata.filename} · {metadata.rowCount.toLocaleString()} rows · {metadata.columnCount.toLocaleString()} columns · {cleaning.audit.length ? `${cleaning.audit.length} cleaning operations applied` : "No cleaning operations applied"}</span></div>
    <div className="export-grid">
      <article className="workspace-card export-card"><span className="export-card-icon"><Download size={18} /></span><div><span className="export-availability">Available now</span><h3>Dataset CSV</h3><p>{cleaning.active ? "Exports the approved cleaned working rows and selected columns." : "Exports the original dataset rows and columns without applying cleaning."} Text that could trigger spreadsheet formulas is safely prefixed in the exported text only; legitimate negative numeric values remain numeric.</p></div><div className="export-card-actions"><button type="button" className="button button-primary" disabled={csvBusy} onClick={exportCsv}>{csvBusy ? "Preparing CSV…" : "Download CSV"}</button></div></article>
      <article className="workspace-card export-card"><span className="export-card-icon"><FileImage size={18} /></span><div><span className={`export-availability${chartSvg ? "" : " unavailable"}`}>{chartSvg ? "Available now" : "Requires a chart"}</span><h3>Current chart PNG</h3><p>Save the selected chart at 1600 × 900 with a theme-aware background and labels.</p><small id="png-prerequisite">{chartSvg ? `Selected: ${chartSvg.title}` : "Build or select a chart in Visualize first."}</small></div><div className="export-card-actions">{chartSvg ? <button type="button" className="button button-secondary" disabled={busy} onClick={() => void exportPng()}>{busy ? "Preparing PNG…" : "Download PNG"}</button> : <><button type="button" className="button button-secondary" disabled aria-describedby="png-prerequisite">Download PNG</button><button type="button" className="export-route-action" onClick={onOpenVisualize}>Go to Visualize <span aria-hidden="true">→</span></button></>}</div></article>
      <article className="workspace-card export-card"><span className="export-card-icon"><FileCode2 size={18} /></span><div><span className={`export-availability${analysis ? "" : " unavailable"}`}>{analysis ? "Available now" : "Requires analysis"}</span><h3>Standalone HTML report</h3><p>Offline report with dataset overview, quality, column statistics, evidence findings, and any current chart, experiment, and cleaning audit.</p>{!analysis && <small>Run analysis to include the actual calculated findings and statistics.</small>}</div><div className="export-card-actions">{analysis ? <button type="button" className="button button-primary" onClick={exportHtml}>Download HTML</button> : <><button type="button" className="button button-primary" disabled>Download HTML</button><button type="button" className="export-route-action" onClick={onOpenAnalyze}>Go to Analyze <span aria-hidden="true">→</span></button></>}</div></article>
      <article className="workspace-card export-card"><span className="export-card-icon"><FileText size={18} /></span><div><span className={`export-availability${analysis ? "" : " unavailable"}`}>{analysis ? "Available now" : "Requires analysis"}</span><h3>Markdown report</h3><p>Compact report with dataset overview, evidence findings, experiment interpretation, cleaning audit, and limitations.</p>{!analysis && <small>Run analysis to generate the report from calculated results.</small>}</div><div className="export-card-actions">{analysis ? <button type="button" className="button button-secondary" onClick={exportMd}>Download Markdown</button> : <><button type="button" className="button button-secondary" disabled>Download Markdown</button><button type="button" className="export-route-action" onClick={onOpenAnalyze}>Go to Analyze <span aria-hidden="true">→</span></button></>}</div></article>
    </div>
    {error && <p role="alert" className="analysis-error">{error}</p>}
    {(downloadNotice || csvNotice) && !error && <p className="export-download-status" role="status"><CheckCircle2 size={15} /> {downloadNotice || csvNotice}</p>}
    <p className="export-privacy-note"><ShieldCheck size={14} /> Reports include aggregate findings and chart labels, not all source rows. Dataset values are not uploaded or saved to browser storage.</p>
    {chartSvg && <details className="workspace-card report-preview"><summary>Preview report sections</summary><p>Dataset overview · data quality · column statistics · {analysis?.findings.length ?? 0} evidence findings · {chartSvg.title} · {experiment ? "experiment results" : "no experiment result"} · {cleaning.audit.length} cleaning operations.</p></details>}
  </main>;
}
