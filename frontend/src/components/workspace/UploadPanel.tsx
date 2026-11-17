"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { ClipboardPaste, FileSpreadsheet, FileUp, LoaderCircle, RotateCcw, Upload } from "lucide-react";
import type { DatasetWorkspaceState } from "@/lib/datasets/types";
import { MAX_FILE_BYTES, MAX_ROWS, MAX_XLS_FILE_BYTES } from "@/lib/datasets/types";

type UploadPanelProps = {
  state: DatasetWorkspaceState;
  focusOnMount: boolean;
  onChooseFile: (file: File) => void;
  onPasteText: (text: string) => void;
  onUseSample: () => void;
  onCancel: () => void;
  onClear: () => void;
};

const accepted = ".csv,.tsv,.xlsx,.xls,.json,.ndjson,.jsonl,.parquet";

export default function UploadPanel({ state, focusOnMount, onChooseFile, onPasteText, onUseSample, onCancel, onClear }: UploadPanelProps) {
  const [tab, setTab] = useState<"file" | "paste">("file");
  const [dragActive, setDragActive] = useState(false);
  const [pastedText, setPastedText] = useState("");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const isProcessing = state.status === "processing";
  const pastedBytes = useMemo(() => new TextEncoder().encode(pastedText).byteLength, [pastedText]);

  useEffect(() => {
    if (!focusOnMount) return;
    const frame = requestAnimationFrame(() => headingRef.current?.focus({ preventScroll: true }));
    return () => cancelAnimationFrame(frame);
  }, [focusOnMount]);

  const acceptFile = (file?: File) => {
    if (!file) return;
    onChooseFile(file);
  };

  const handleTabKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const nextTab = tab === "file" ? "paste" : "file";
    setTab(nextTab);
    document.getElementById(nextTab === "file" ? "file-tab" : "paste-tab")?.focus();
  };

  return (
    <section className="upload-panel workspace-card" aria-labelledby="upload-panel-title">
      <div className="upload-panel-heading">
        <div>
          <span className="eyebrow eyebrow-blue">LOCAL DATA WORKSPACE</span>
          <h2 id="upload-panel-title" ref={headingRef} tabIndex={-1}>Bring in a dataset</h2>
          <p>Your dataset is processed in this browser tab.</p>
        </div>
        {state.status === "ready" && <button className="button button-secondary button-small clear-data-button" type="button" onClick={onClear}><RotateCcw size={15} /> Clear data</button>}
      </div>

      <div className="upload-tabs" role="tablist" aria-label="Choose a data source">
        <button type="button" role="tab" id="file-tab" aria-selected={tab === "file"} aria-controls="file-panel" tabIndex={tab === "file" ? 0 : -1} className={tab === "file" ? "active" : ""} onKeyDown={handleTabKeyDown} onClick={() => setTab("file")}><FileUp size={16} /> Choose a file</button>
        <button type="button" role="tab" id="paste-tab" aria-selected={tab === "paste"} aria-controls="paste-panel" tabIndex={tab === "paste" ? 0 : -1} className={tab === "paste" ? "active" : ""} onKeyDown={handleTabKeyDown} onClick={() => setTab("paste")}><ClipboardPaste size={16} /> Paste data</button>
      </div>

      {tab === "file" ? (
        <div id="file-panel" role="tabpanel" aria-labelledby="file-tab">
          <div className={`drop-zone${dragActive ? " drag-active" : ""}${isProcessing ? " is-processing" : ""}`} onDragEnter={(event) => { event.preventDefault(); setDragActive(true); }} onDragOver={(event) => event.preventDefault()} onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragActive(false); }} onDrop={(event) => { event.preventDefault(); setDragActive(false); if (!isProcessing) acceptFile(event.dataTransfer.files[0]); }}>
            <span className="drop-zone-icon"><Upload size={21} /></span>
            <strong>Drop a data file here</strong>
            <span>or choose a file from your device</span>
            <input ref={fileInputRef} className="sr-only" type="file" accept={accepted} aria-label="Choose a dataset file" disabled={isProcessing} onChange={(event) => { acceptFile(event.target.files?.[0]); event.target.value = ""; }} />
            <button className="button button-secondary choose-file-button" type="button" disabled={isProcessing} onClick={() => fileInputRef.current?.click()}>Choose file</button>
          </div>
          <p className="upload-format-hint"><FileSpreadsheet size={15} /> CSV, TSV, Excel (.xlsx; .xls up to {MAX_XLS_FILE_BYTES / (1024 * 1024)} MB), JSON, NDJSON, and uncompressed Parquet · Up to {MAX_FILE_BYTES / (1024 * 1024)} MB and {MAX_ROWS.toLocaleString()} rows</p>
        </div>
      ) : (
        <div id="paste-panel" role="tabpanel" aria-labelledby="paste-tab" className="paste-panel">
          <label htmlFor="pasted-dataset">Paste comma or tab-separated rows, including a header row.</label>
          <textarea id="pasted-dataset" value={pastedText} onChange={(event) => setPastedText(event.target.value)} placeholder={"order_id\tregion\trevenue\nAA-1001\tWest\t125.50"} disabled={isProcessing} />
          <div className="paste-actions"><span>{pastedBytes.toLocaleString()} bytes · {MAX_FILE_BYTES / (1024 * 1024)} MB maximum</span><button className="button button-primary button-small" type="button" disabled={isProcessing || !pastedText.trim() || pastedBytes > MAX_FILE_BYTES} onClick={() => { onPasteText(pastedText); setPastedText(""); }}>Preview pasted data <span aria-hidden="true">→</span></button></div>
        </div>
      )}

      <div className="upload-panel-bottom"><button className="sample-load-button" type="button" disabled={isProcessing} onClick={onUseSample}>Use sample dataset <span aria-hidden="true">→</span></button><span>Only one dataset is kept in this workspace at a time.</span></div>

      <div className="upload-status" aria-live="polite" aria-atomic="true">
        {isProcessing && <div className="processing-row"><LoaderCircle size={16} className="processing-spinner" /><span>{state.stage || "Preparing your data"}{state.rowsRead !== undefined ? ` · ${state.rowsRead.toLocaleString()} rows read` : ""}</span><button type="button" className="cancel-processing" onClick={onCancel}>Cancel processing</button></div>}
        {!isProcessing && state.message && <p className={state.status === "error" ? "upload-error" : "upload-message"} role={state.status === "error" ? "alert" : undefined}>{state.message}</p>}
      </div>
    </section>
  );
}
