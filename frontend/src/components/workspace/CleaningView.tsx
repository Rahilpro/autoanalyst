"use client";

import { useMemo, useState } from "react";
import { AlertTriangle, BrushCleaning, Trash2 } from "lucide-react";
import type { CleaningKind, CleaningOperation, CleaningState, DatasetAnalysis, DatasetMetadata } from "@/lib/datasets/types";

const operations: Array<{ value: CleaningKind; label: string; help: string }> = [
  { value: "remove-duplicates", label: "Remove exact duplicate rows", help: "Keeps the first exact row and removes later matches across all columns." },
  { value: "drop-missing", label: "Drop rows with selected missing values", help: "Removes a row when any selected column is missing. Preview the row impact first." },
  { value: "fill-mean", label: "Fill numeric missing values with mean", help: "Replaces missing cells in selected numeric columns with each column’s mean of valid values." },
  { value: "fill-median", label: "Fill numeric missing values with median", help: "Replaces missing cells in selected numeric columns with each column’s median of valid values." },
  { value: "fill-mode", label: "Fill categorical missing values with mode", help: "Uses the most frequent present value per selected column; ties resolve lexicographically." },
  { value: "fill-constant", label: "Fill missing values with a constant", help: "Uses the constant after validating it against each selected column’s detected type." },
  { value: "exclude-columns", label: "Exclude columns from cleaned CSV export", help: "Keeps the dataset unchanged and toggles selected columns in the cleaned export." },
];
const labels: Record<CleaningKind, string> = Object.fromEntries(operations.map((item) => [item.value, item.label])) as Record<CleaningKind, string>;

export default function CleaningView({ metadata, cleaning, analysis, busy, stage, rowsRead, error, impact, onPreview, onApply, onReset, onCancel, onClearData, onBackToAnalysis }: {
  metadata: DatasetMetadata;
  cleaning: CleaningState;
  analysis: DatasetAnalysis | null;
  busy: boolean;
  stage: string;
  rowsRead: number | null;
  error: string;
  impact: { rowsAffected: number; rowsBefore: number; rowsAfter: number; missingBefore: number; missingAfter: number; columns: string[] } | null;
  onPreview: (operation: CleaningOperation) => void;
  onApply: (operation: CleaningOperation) => void;
  onReset: () => void;
  onCancel: () => void;
  onClearData: () => void;
  onBackToAnalysis: () => void;
}) {
  const [kind, setKind] = useState<CleaningKind>("remove-duplicates");
  const [selectedColumns, setSelectedColumns] = useState<string[]>([]);
  const [constant, setConstant] = useState("");
  const [previewKey, setPreviewKey] = useState("");
  const definition = operations.find((item) => item.value === kind)!;
  const compatibleColumns = useMemo(() => metadata.columns.filter((column) => {
    if (kind === "fill-mean" || kind === "fill-median") return column.type === "Numeric";
    if (kind === "fill-mode") return ["Categorical", "Text", "Boolean"].includes(column.type);
    return true;
  }), [kind, metadata.columns]);
  const selected = kind === "remove-duplicates" ? [] : selectedColumns.filter((name) => compatibleColumns.some((column) => column.name === name));
  const operation = (id = ""): CleaningOperation => ({ id, kind, columns: kind === "remove-duplicates" ? [] : selected, ...(kind === "fill-constant" ? { constant } : {}) });
  const keyFor = (value: CleaningOperation) => `${value.kind}|${value.columns.join(",")}|${value.constant ?? ""}|${metadata.rowCount}`;
  const previewMatches = impact !== null && previewKey === keyFor({ ...operation(), id: "" });
  const toggleColumn = (name: string) => {
    setSelectedColumns((current) => current.includes(name) ? current.filter((item) => item !== name) : [...current, name]);
    setPreviewKey("");
  };
  const preview = () => { const value = operation(crypto.randomUUID()); setPreviewKey(keyFor(value)); onPreview(value); };
  const apply = () => { if (previewMatches) onApply(operation(crypto.randomUUID())); };

  return <main className="workspace-view" aria-labelledby="cleaning-title">
    <div className="workspace-view-heading"><div><span className="eyebrow eyebrow-blue">REVERSIBLE IN-MEMORY TRANSFORMS</span><h2 id="cleaning-title">Clean your data</h2><p>Each applied step creates a working version. Original rows stay unchanged and can be restored.</p></div><div className="cleaning-heading-actions"><span className={`dataset-version-pill${cleaning.active ? " cleaned" : ""}`}>{cleaning.active ? "Cleaned working data" : "Original data"}</span><button type="button" className="button button-secondary" onClick={onBackToAnalysis}>Back to Analyze</button></div></div>
    <section className="workspace-card cleaning-overview" aria-label="Dataset quality overview">
      <article><span>Original rows</span><strong>{(cleaning.originalRows ?? metadata.rowCount).toLocaleString()}</strong></article>
      <article><span>Rows in working version</span><strong>{metadata.rowCount.toLocaleString()}</strong></article>
      <article><span>Missing values in current version</span><strong>{metadata.columns.reduce((sum, column) => sum + column.missingCount, 0).toLocaleString()}</strong></article>
      <article><span>{cleaning.active ? "Current exact duplicates" : "Exact duplicate rows"}</span><strong>{analysis ? analysis.duplicateRows.toLocaleString() : "Run Analyze"}</strong></article>
      <article><span>Columns with missing values</span><strong>{metadata.columns.filter((column) => column.missingCount > 0).length.toLocaleString()}</strong></article>
    </section>
    {!analysis && <p className="cleaning-note"><AlertTriangle size={14} /> For an exact original duplicate count, run analysis on the original dataset before applying cleaning. The duplicate-removal preview below remains exact.</p>}
    <section className="workspace-card cleaning-builder" aria-labelledby="cleaning-operation-title"><div className="workspace-card-heading"><div><h3 id="cleaning-operation-title"><BrushCleaning size={16} /> Select an operation</h3><p>Operations run in order and are recorded in this session’s audit trail.</p></div></div>
      <label className="cleaning-operation-select">Cleaning operation<select value={kind} onChange={(event) => { setKind(event.target.value as CleaningKind); setSelectedColumns([]); setPreviewKey(""); }} disabled={busy}>{operations.map((item) => <option value={item.value} key={item.value}>{item.label}</option>)}</select></label>
      <p className="cleaning-operation-help">{definition.help}</p>
      {kind !== "remove-duplicates" && <fieldset className="cleaning-column-picks"><legend>{kind === "exclude-columns" ? "Columns to toggle in export" : "Columns affected"}</legend>{compatibleColumns.length ? compatibleColumns.map((column) => <label key={column.name}><input type="checkbox" checked={selected.includes(column.name)} onChange={() => toggleColumn(column.name)} disabled={busy} /><code>{column.name}</code><small>{column.type} · {column.missingCount.toLocaleString()} missing</small></label>) : <p>No columns match this operation’s type requirements.</p>}</fieldset>}
      {kind === "fill-constant" && <label className="cleaning-operation-select">Replacement value<input type="text" value={constant} onChange={(event) => { setConstant(event.target.value); setPreviewKey(""); }} placeholder="For example, 0 or unknown" disabled={busy} /></label>}
      <div className="cleaning-action-row"><button type="button" className="button button-secondary" onClick={preview} disabled={busy || (kind !== "remove-duplicates" && selected.length === 0) || (kind === "fill-constant" && !constant.trim())}>Preview impact</button><button type="button" className="button button-primary" onClick={apply} disabled={busy || !previewMatches}>Apply operation</button></div>
      <p className="cleaning-policy">No changes are applied until you select <strong>Apply operation</strong>. Numeric and date constants are validated; existing non-missing values are preserved.</p>
    </section>
    {busy && <div className="analysis-progress" role="status"><span className="analysis-progress-indicator" aria-hidden="true" /><span>{stage || "Preparing cleaning operation"}{rowsRead !== null ? ` · ${rowsRead.toLocaleString()} rows checked` : ""}</span><button className="text-button" type="button" onClick={onCancel}>Cancel</button></div>}
    {error && <p className="analysis-error" role="alert">{error}</p>}
    {impact && previewMatches && <section className="workspace-card cleaning-impact" aria-live="polite"><div><span className="eyebrow eyebrow-blue">PREVIEW · {impact.columns.length ? impact.columns.join(", ") : "all columns"}</span><h3>Expected impact</h3></div><div className="cleaning-impact-stats"><span><b>{impact.rowsAffected.toLocaleString()}</b> rows/cells affected</span><span><b>{impact.rowsBefore.toLocaleString()} → {impact.rowsAfter.toLocaleString()}</b> rows</span><span><b>{impact.missingBefore.toLocaleString()} → {impact.missingAfter.toLocaleString()}</b> selected missing cells</span></div></section>}
    <section className="workspace-card cleaning-audit" aria-labelledby="cleaning-audit-title"><div className="workspace-card-heading"><div><h3 id="cleaning-audit-title">Cleaning audit trail</h3><p>Ordered actions and row/missing-value counts for the active session.</p></div><span className="small-count">{cleaning.audit.length} operations</span></div>{cleaning.audit.length ? <ol>{cleaning.audit.map((entry, index) => <li key={entry.id}><span className="audit-index">{String(index + 1).padStart(2, "0")}</span><div><strong>{labels[entry.kind]}</strong><p>{entry.columns.length ? entry.columns.join(", ") : "All columns"}{entry.constant !== undefined ? ` · value: ${entry.constant}` : ""}</p><small>{new Date(entry.timestamp).toLocaleTimeString()} · {entry.rowsBefore.toLocaleString()} → {entry.rowsAfter.toLocaleString()} rows · {entry.rowsAffected.toLocaleString()} affected</small></div></li>)}</ol> : <p className="muted-note">No operations applied. Previewing an operation does not change the data.</p>}</section>
    <div className="cleaning-footer-actions"><button type="button" className="button button-secondary" onClick={onReset} disabled={busy || !cleaning.active}>Reset to original data</button><button type="button" className="button button-danger" onClick={onClearData} disabled={busy}><Trash2 size={14} /> Clear dataset</button><span>Reset restores original data, clears the audit and export exclusions, and invalidates derived results.</span></div>
  </main>;
}
