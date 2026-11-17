"use client";

import { Check, Database, Download, FileSpreadsheet, Rows3 } from "lucide-react";
import { sampleDatasetName, sampleSalesData } from "@/lib/sample-data";
import type { ColumnType, DatasetMetadata, DatasetRow } from "@/lib/datasets/types";

const columnTypes: ColumnType[] = ["Numeric", "Categorical", "Date/time", "Boolean", "Text", "ID-like"];

function downloadSampleCsv() {
  const columns = Object.keys(sampleSalesData[0]);
  const quote = (value: unknown) => {
    const text = value === null || value === undefined ? "" : String(value);
    return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  };
  const csv = [columns, ...sampleSalesData.map((row) => columns.map((column) => row[column as keyof typeof row]))]
    .map((values) => values.map(quote).join(","))
    .join("\r\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = sampleDatasetName;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function formatFileSize(bytes: number) {
  if (bytes === 0) return "Bundled sample";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function displayCell(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (value instanceof Date) return value.toLocaleString();
  return String(value);
}

export default function DatasetPreview({ metadata, rows, onTypeChange }: { metadata: DatasetMetadata; rows: DatasetRow[]; onTypeChange: (name: string, type: ColumnType) => void }) {
  return (
    <div className="dataset-preview" aria-label="Loaded dataset preview">
      <section className="dataset-banner">
        <div className="dataset-file-icon"><FileSpreadsheet size={22} /></div>
        <div className="dataset-file-copy"><span className="dataset-eyebrow"><Check size={13} /> PROCESSED IN THIS TAB</span><h2 title={metadata.filename}>{metadata.filename}</h2><p>{metadata.format} · {formatFileSize(metadata.fileSizeBytes)}</p></div>
        <div className="dataset-size"><strong>{metadata.rowCount.toLocaleString()}</strong><span>rows</span></div>
        <div className="dataset-size"><strong>{metadata.columnCount.toLocaleString()}</strong><span>columns</span></div>
      </section>

      <div className="workspace-grid">
        <section className="workspace-card schema-card">
          <div className="workspace-card-heading"><div><h2>Columns &amp; types</h2><p>Choose a type to use in future analysis</p></div><span className="small-count">{metadata.columnCount} fields</span></div>
          <div className="schema-list schema-list-uploaded">{metadata.columns.map((column) => <div className="schema-row schema-row-editable" key={column.name}><code title={column.name}>{column.name}</code><div className="schema-row-controls"><span className="missing-count">{column.missingCount.toLocaleString()} missing</span><select aria-label={`Detected type for ${column.name}`} value={column.type} onChange={(event) => onTypeChange(column.name, event.target.value as ColumnType)}><option value={column.type}>{column.type}{column.overridden ? " · custom" : ""}</option>{columnTypes.filter((type) => type !== column.type).map((type) => <option value={type} key={type}>{type}</option>)}</select></div></div>)}</div>
        </section>
        <section className="workspace-card quality-card">
          <div className="workspace-card-heading"><div><h2>Dataset details</h2><p>Basic file information</p></div><Database size={17} className="help-icon" /></div>
          <div className="details-list"><div><span>File format</span><strong>{metadata.format}</strong></div><div><span>File size</span><strong>{formatFileSize(metadata.fileSizeBytes)}</strong></div>{metadata.delimiter && <div><span>Delimiter</span><strong>{metadata.delimiter === "Tab" ? "Tab (TSV)" : metadata.delimiter}</strong></div>}{metadata.encoding && <div><span>Encoding</span><strong>{metadata.encoding}</strong></div>}<div><span>Preview</span><strong>First {rows.length.toLocaleString()} rows</strong></div></div>
        </section>
      </div>

      <section className="workspace-card table-card">
        <div className="workspace-card-heading"><div><h2><Rows3 size={15} /> Data preview</h2><p>Showing {rows.length.toLocaleString()} of {metadata.rowCount.toLocaleString()} rows</p></div><div className="preview-header-actions">{metadata.filename === sampleDatasetName && <button type="button" className="button button-secondary button-small download-sample" onClick={downloadSampleCsv}><Download size={14} /> Download sample CSV</button>}<span className="preview-count">{metadata.columnCount.toLocaleString()} columns</span></div></div>
        <div className="table-scroll" role="region" aria-label={`Dataset preview table for ${metadata.filename}; scroll horizontally to see all columns`} tabIndex={0}><table><caption className="sr-only">First {rows.length} rows of {metadata.filename}</caption><thead><tr>{metadata.columns.map((column) => <th scope="col" key={column.name}><span>{column.name}</span><small>{column.type}</small></th>)}</tr></thead><tbody>{rows.map((row, rowIndex) => <tr key={rowIndex}>{metadata.columns.map((column) => <td key={column.name} title={displayCell(row[column.name])}>{displayCell(row[column.name])}</td>)}</tr>)}</tbody></table></div>
      </section>
    </div>
  );
}
