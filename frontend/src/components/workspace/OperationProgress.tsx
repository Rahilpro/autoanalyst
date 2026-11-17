"use client";

import { Activity, X } from "lucide-react";

function describeStage(stage: string) {
  if (stage === "Profiling rows") return { title: "Checking missing values and duplicate rows", detail: "Scanning rows in the active dataset" };
  const column = stage.match(/^Profiling (.+) \((\d+)\/(\d+)\)$/);
  if (column) return { title: `Profiling ${column[1]}`, detail: `Column ${column[2]} of ${column[3]}` };
  const correlation = stage.match(/^Calculating pairwise correlations(?: \((\d+)\/(\d+)\))?$/);
  if (correlation) return { title: "Calculating pairwise correlations", detail: correlation[1] ? `Pair ${correlation[1]} of ${correlation[2]}` : "Using pairwise valid numeric values" };
  if (stage.startsWith("Building ") && stage.endsWith(" histogram")) return { title: stage, detail: "Counting values across the full dataset" };
  if (stage === "Sampling scatter plot points") return { title: "Selecting scatter plot observations", detail: "Applying the systematic sample limit" };
  if (stage === "Applying chart filter") return { title: "Applying chart filter", detail: "Matching the selected value" };
  if (stage === "Aggregating chart data") return { title: "Aggregating chart data", detail: "Summarizing matching rows" };
  return { title: stage || "Preparing your analysis", detail: "Working locally in this browser tab" };
}

export default function OperationProgress({
  stage,
  rowsRead,
  onCancel,
  cancelLabel = "Cancel operation",
}: {
  stage: string;
  rowsRead?: number | null;
  onCancel: () => void;
  cancelLabel?: string;
}) {
  const description = describeStage(stage);
  return (
    <section className="operation-progress" role="status" aria-live="polite" aria-label={description.title}>
      <span className="operation-progress-icon"><Activity size={17} /></span>
      <div className="operation-progress-copy">
        <strong>{description.title}</strong>
        <span>{rowsRead !== null && rowsRead !== undefined ? `${rowsRead.toLocaleString()} rows processed in this pass` : description.detail}</span>
        <span className="operation-progress-track" aria-hidden="true"><i /></span>
      </div>
      <button className="operation-cancel" type="button" onClick={onCancel} aria-label={cancelLabel} title={cancelLabel}><X size={16} /><span>{cancelLabel}</span></button>
    </section>
  );
}
