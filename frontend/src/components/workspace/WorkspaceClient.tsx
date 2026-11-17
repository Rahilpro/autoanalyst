"use client";

import Link from "next/link";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, LockKeyhole } from "lucide-react";
import Brand from "@/components/Brand";
import DatasetPreview from "@/components/workspace/DatasetPreview";
import UploadPanel from "@/components/workspace/UploadPanel";
import WorkspaceNavigation, { type WorkspaceView } from "@/components/workspace/WorkspaceNavigation";
import AnalysisView from "@/components/workspace/AnalysisView";
import VisualizeView from "@/components/workspace/VisualizeView";
import ExperimentView from "@/components/workspace/ExperimentView";
import CleaningView from "@/components/workspace/CleaningView";
import ExportView from "@/components/workspace/ExportView";
import { analysisUIReducer, initialAnalysisUIState } from "@/lib/datasets/analysis-state";
import { sampleDatasetName, sampleSalesData } from "@/lib/sample-data";
import type { ExperimentColumnOptions, ExperimentConfig, ExperimentResult } from "@/lib/datasets/experiments";
import type { ChartConfiguration, ChartRecommendation, CleaningOperation, CleaningState, ColumnType, DatasetRow, DatasetWorkspaceState, WorkerRequest, WorkerResponse } from "@/lib/datasets/types";

const emptyState: DatasetWorkspaceState = { status: "empty", stage: "", message: "", metadata: null, previewRows: [] };
const emptyCleaning: CleaningState = { active: false, rows: 0, originalRows: 0, originalMissing: 0, excludedColumns: [], audit: [] };
type LoadRequest = { type: "LOAD_FILE"; file: File } | { type: "LOAD_PASTED_TEXT"; text: string } | { type: "LOAD_SAMPLE"; rows: DatasetRow[]; filename: string };

function browserDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a"); anchor.href = url; anchor.download = filename; anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function WorkspaceClient({ uploadIntent }: { uploadIntent: boolean }) {
  const workerRef = useRef<Worker | null>(null);
  const jobIdRef = useRef(0);
  const requestRef = useRef(0);
  const analysisRequestRef = useRef(0);
  const optionsRequestRef = useRef(0);
  const experimentRequestRef = useRef(0);
  const cleaningRequestRef = useRef(0);
  const exportRequestRef = useRef(0);
  const [analysisState, dispatchAnalysis] = useReducer(analysisUIReducer, initialAnalysisUIState);
  const [activeView, setActiveView] = useState<WorkspaceView>("upload");
  const [cleaningOpen, setCleaningOpen] = useState(false);
  const [state, setState] = useState<DatasetWorkspaceState>(() => uploadIntent ? emptyState : { ...emptyState, status: "processing", stage: "Loading the bundled sample…" });
  const [panelResetKey, setPanelResetKey] = useState(0);
  const [cleaning, setCleaning] = useState<CleaningState>(emptyCleaning);
  const [cleaningBusy, setCleaningBusy] = useState(false);
  const [cleaningStage, setCleaningStage] = useState("");
  const [cleaningRowsRead, setCleaningRowsRead] = useState<number | null>(null);
  const [cleaningError, setCleaningError] = useState("");
  const [cleaningImpact, setCleaningImpact] = useState<Extract<WorkerResponse, { type: "CLEANING_PREVIEW" }> ["impact"] | null>(null);
  const [experimentOptions, setExperimentOptions] = useState<ExperimentColumnOptions | null>(null);
  const [experimentResult, setExperimentResult] = useState<ExperimentResult | null>(null);
  const [experimentBusy, setExperimentBusy] = useState(false);
  const [experimentStage, setExperimentStage] = useState("");
  const [experimentRowsRead, setExperimentRowsRead] = useState<number | null>(null);
  const [experimentError, setExperimentError] = useState("");
  const [chartSvgs, setChartSvgs] = useState<Record<string, { title: string; svg: string }>>({});
  const [lastChartId, setLastChartId] = useState("");
  const [csvBusy, setCsvBusy] = useState(false);
  const [csvNotice, setCsvNotice] = useState("");
  const [cleaningTab, setCleaningTab] = useState(false);

  const handleWorkerMessage = useCallback((message: WorkerResponse) => {
    if ("jobId" in message && message.jobId !== jobIdRef.current) return;
    if (message.type === "PARSE_PROGRESS") {
      setState((current) => ({ ...current, status: "processing", stage: message.stage, rowsRead: message.rowsRead }));
    } else if (message.type === "PARSE_SUCCESS") {
      dispatchAnalysis({ type: "reset" }); setActiveView("upload"); setCleaningOpen(false); setCleaningTab(false);
      setState({ status: "ready", stage: "", message: `${message.metadata.rowCount.toLocaleString()} rows ready to explore.`, metadata: message.metadata, previewRows: message.previewRows });
      setCleaning({ ...emptyCleaning, rows: message.metadata.rowCount, originalRows: message.metadata.rowCount, originalMissing: message.metadata.columns.reduce((sum, column) => sum + column.missingCount, 0) });
      setExperimentOptions(null); setExperimentResult(null); setExperimentBusy(false); setExperimentStage(""); setExperimentRowsRead(null); setExperimentError(""); setChartSvgs({}); setLastChartId(""); setCleaningImpact(null);
    } else if (message.type === "PARSE_ERROR") {
      dispatchAnalysis({ type: "reset" }); setState({ ...emptyState, status: "error", message: message.message }); setCleaning(emptyCleaning); setExperimentOptions(null); setExperimentResult(null); setExperimentBusy(false); setExperimentStage(""); setExperimentRowsRead(null); setChartSvgs({});
    } else if (message.type === "SCHEMA_UPDATED") {
      setState((current) => ({ ...current, metadata: message.metadata })); dispatchAnalysis({ type: "reset" }); setExperimentOptions(null); setExperimentResult(null); setExperimentBusy(false); setExperimentStage(""); setExperimentRowsRead(null); setExperimentError(""); setChartSvgs({}); setLastChartId("");
    } else if (message.type === "CLEARED") {
      dispatchAnalysis({ type: "reset" }); setState(emptyState); setCleaning(emptyCleaning); setExperimentOptions(null); setExperimentResult(null); setExperimentBusy(false); setExperimentStage(""); setExperimentRowsRead(null); setExperimentError(""); setChartSvgs({}); setLastChartId("");
    } else if (message.type === "ANALYSIS_PROGRESS") {
      if (message.requestId === analysisRequestRef.current) dispatchAnalysis({ type: "progress", stage: message.stage, rowsRead: message.rowsRead });
    } else if (message.type === "ANALYSIS_SUCCESS") {
      if (message.requestId === analysisRequestRef.current) dispatchAnalysis({ type: "analysis-success", analysis: message.analysis });
    } else if (message.type === "ANALYSIS_ERROR") {
      if (message.requestId === analysisRequestRef.current) dispatchAnalysis({ type: "analysis-error", message: message.message });
    } else if (message.type === "ANALYSIS_CANCELLED") {
      if (message.requestId === analysisRequestRef.current) dispatchAnalysis({ type: "analysis-cancel" });
    } else if (message.type === "CHART_SUCCESS") {
      if (message.requestId === analysisRequestRef.current) dispatchAnalysis({ type: "chart-success", chart: message.chart });
    } else if (message.type === "CHART_ERROR") {
      if (message.requestId === analysisRequestRef.current) dispatchAnalysis({ type: "chart-error", message: message.message });
    } else if (message.type === "EXPERIMENT_OPTIONS") {
      if (message.requestId === optionsRequestRef.current) setExperimentOptions(message.options);
    } else if (message.type === "EXPERIMENT_SUCCESS") {
      if (message.requestId === experimentRequestRef.current) { setExperimentResult(message.result); setExperimentBusy(false); setExperimentStage(""); setExperimentRowsRead(null); setExperimentError(""); }
    } else if (message.type === "EXPERIMENT_ERROR") {
      if (message.requestId === experimentRequestRef.current) { setExperimentBusy(false); setExperimentStage(""); setExperimentRowsRead(null); setExperimentError(message.message); }
    } else if (message.type === "EXPERIMENT_PROGRESS") {
      if (message.requestId === experimentRequestRef.current) { setExperimentStage(message.stage); setExperimentRowsRead(message.rowsRead ?? null); }
    } else if (message.type === "EXPERIMENT_CANCELLED") {
      if (message.requestId === experimentRequestRef.current) { setExperimentBusy(false); setExperimentStage(""); setExperimentRowsRead(null); setExperimentError("Comparison cancelled. No result was produced."); }
    } else if (message.type === "CLEANING_PROGRESS") {
      if (message.requestId === cleaningRequestRef.current || message.requestId === exportRequestRef.current) { setCleaningStage(message.stage); setCleaningRowsRead(message.rowsRead ?? null); }
    } else if (message.type === "CLEANING_PREVIEW") {
      if (message.requestId === cleaningRequestRef.current) { setCleaningImpact(message.impact); setCleaningBusy(false); setCleaningError(""); }
    } else if (message.type === "CLEANING_SUCCESS") {
      if (message.requestId === cleaningRequestRef.current) {
        setState((current) => ({ ...current, status: "ready", metadata: message.metadata, previewRows: message.previewRows })); setCleaning(message.cleaning); setCleaningBusy(false); setCleaningImpact(null); setCleaningError("");
        dispatchAnalysis({ type: "reset" }); setExperimentResult(null); setExperimentOptions(null); setExperimentError(""); setChartSvgs({}); setLastChartId("");
      }
    } else if (message.type === "CLEANING_RESET") {
      if (message.requestId === cleaningRequestRef.current) {
        setState((current) => ({ ...current, status: "ready", metadata: message.metadata, previewRows: message.previewRows })); setCleaning(message.cleaning); setCleaningBusy(false); setCleaningImpact(null); setCleaningError("");
        dispatchAnalysis({ type: "reset" }); setExperimentResult(null); setExperimentOptions(null); setChartSvgs({}); setLastChartId("");
      }
    } else if (message.type === "CLEANING_ERROR") {
      if (message.requestId === cleaningRequestRef.current || message.requestId === exportRequestRef.current) { setCleaningBusy(false); setCsvBusy(false); setCleaningError(message.message); }
    } else if (message.type === "CLEANING_CANCELLED") {
      if (message.requestId === cleaningRequestRef.current) { setCleaningBusy(false); setCleaningStage(""); setCleaningError("Cleaning operation cancelled. No changes were applied."); }
      if (message.requestId === exportRequestRef.current) { setCsvBusy(false); setCleaningStage(""); setCleaningError("CSV export cancelled."); }
    } else if (message.type === "CLEANED_CSV_SUCCESS") {
      if (message.requestId === exportRequestRef.current) { browserDownload(message.blob, message.filename); setCsvBusy(false); setCleaningError(""); setCsvNotice(`CSV download started: ${message.filename}`); }
    }
  }, []);

  const createWorker = useCallback(() => {
    const worker = new Worker(new URL("../../workers/dataset.worker.ts", import.meta.url), { type: "module", name: "autoanalyst-dataset-worker" });
    worker.addEventListener("message", (event: MessageEvent<WorkerResponse>) => handleWorkerMessage(event.data));
    worker.addEventListener("error", () => {
      worker.terminate(); if (workerRef.current === worker) workerRef.current = null;
      setState({ ...emptyState, status: "error", message: "The local dataset worker stopped unexpectedly. Choose a different file or try again." });
      setCleaningBusy(false); setCsvBusy(false); setExperimentBusy(false);
    });
    workerRef.current = worker; return worker;
  }, [handleWorkerMessage]);

  const postLoad = useCallback((message: LoadRequest) => {
    const worker = workerRef.current ?? createWorker(); const jobId = ++jobIdRef.current;
    requestRef.current += 1; analysisRequestRef.current = requestRef.current; optionsRequestRef.current = requestRef.current; cleaningRequestRef.current = requestRef.current; experimentRequestRef.current = requestRef.current; exportRequestRef.current = requestRef.current; setCsvNotice("");
    dispatchAnalysis({ type: "reset" }); setCleaning(emptyCleaning); setExperimentResult(null); setExperimentOptions(null); setExperimentBusy(false); setExperimentStage(""); setExperimentRowsRead(null); setExperimentError(""); setCleaningImpact(null); setCleaningBusy(false); setCsvBusy(false); setChartSvgs({}); setLastChartId("");
    setState({ ...emptyState, status: "processing", stage: "Starting local parser…" });
    worker.postMessage({ ...message, jobId } satisfies WorkerRequest);
  }, [createWorker]);

  useEffect(() => {
    if (!uploadIntent) {
      const worker = createWorker(); const jobId = ++jobIdRef.current;
      worker.postMessage({ type: "LOAD_SAMPLE", rows: sampleSalesData.map((row) => ({ ...row })), filename: sampleDatasetName, jobId } satisfies WorkerRequest);
    }
    return () => { workerRef.current?.terminate(); workerRef.current = null; };
  }, [createWorker, uploadIntent]);

  useEffect(() => {
    if (activeView === "experiment" && state.metadata && workerRef.current && !experimentOptions) {
      const requestId = ++requestRef.current; optionsRequestRef.current = requestId;
      workerRef.current.postMessage({ type: "GET_EXPERIMENT_OPTIONS", requestId } satisfies WorkerRequest);
    }
  }, [activeView, state.metadata, experimentOptions]);

  const cancelProcessing = () => {
    analysisRequestRef.current += 1; workerRef.current?.terminate(); workerRef.current = null;
    setPanelResetKey((key) => key + 1); setState({ ...emptyState, message: "Processing cancelled. No dataset is active." });
    setCleaning(emptyCleaning); setExperimentOptions(null); setExperimentResult(null); setExperimentBusy(false); setExperimentStage(""); setExperimentRowsRead(null); setChartSvgs({}); dispatchAnalysis({ type: "reset" });
  };
  const clearData = () => {
    const requestId = ++requestRef.current; analysisRequestRef.current = requestId; optionsRequestRef.current = requestId; cleaningRequestRef.current = requestId; experimentRequestRef.current = requestId; exportRequestRef.current = requestId;
    workerRef.current?.postMessage({ type: "CLEAR" } satisfies WorkerRequest); setPanelResetKey((key) => key + 1); setState(emptyState); setCleaning(emptyCleaning);
    setCleaningBusy(false); setCsvBusy(false); setCsvNotice(""); setCleaningImpact(null); setExperimentOptions(null); setExperimentResult(null); setExperimentBusy(false); setExperimentStage(""); setExperimentRowsRead(null); setChartSvgs({}); setLastChartId(""); dispatchAnalysis({ type: "reset" }); setActiveView("upload"); setCleaningOpen(false); setCleaningTab(false);
  };
  const setColumnType = (name: string, type: ColumnType) => {
    const requestId = ++requestRef.current; analysisRequestRef.current = requestId; experimentRequestRef.current = requestId; optionsRequestRef.current = requestId;
    workerRef.current?.postMessage({ type: "SET_COLUMN_TYPE", columnName: name, columnType: type } satisfies WorkerRequest);
    dispatchAnalysis({ type: "reset" }); setExperimentOptions(null); setExperimentResult(null); setExperimentBusy(false); setExperimentStage(""); setExperimentRowsRead(null); setExperimentError(""); setChartSvgs({}); setLastChartId("");
  };
  const runAnalysis = () => {
    if (!state.metadata || !workerRef.current) return;
    const requestId = ++requestRef.current; analysisRequestRef.current = requestId; dispatchAnalysis({ type: "analysis-start" });
    workerRef.current.postMessage({ type: "ANALYZE_DATASET", requestId } satisfies WorkerRequest);
  };
  const generateChart = (config: ChartConfiguration, preferredId?: string) => {
    if (!workerRef.current) return;
    const requestId = ++requestRef.current; analysisRequestRef.current = requestId;
    const chartId = preferredId ?? `${config.type}:${config.xColumn}:${config.yColumn ?? "count"}:${Date.now()}`;
    dispatchAnalysis({ type: "chart-start" }); workerRef.current.postMessage({ type: "GENERATE_CHART", requestId, chartId, config } satisfies WorkerRequest);
  };
  const openRecommendation = (recommendation: ChartRecommendation) => { setActiveView("visualize"); generateChart(recommendation.config, recommendation.id); };
  const cancelAnalysis = () => {
    const requestId = ++requestRef.current; analysisRequestRef.current = requestId;
    workerRef.current?.postMessage({ type: "CANCEL_ANALYSIS", requestId } satisfies WorkerRequest);
  };
  const requestOptions = () => {
    if (!workerRef.current) return;
    const requestId = ++requestRef.current; optionsRequestRef.current = requestId; setExperimentOptions(null);
    workerRef.current.postMessage({ type: "GET_EXPERIMENT_OPTIONS", requestId } satisfies WorkerRequest);
  };
  const runExperiment = (config: ExperimentConfig) => {
    if (!workerRef.current) return;
    const requestId = ++requestRef.current; experimentRequestRef.current = requestId; setExperimentBusy(true); setExperimentStage("Starting comparison"); setExperimentRowsRead(null); setExperimentError(""); setExperimentResult(null);
    workerRef.current.postMessage({ type: "RUN_EXPERIMENT", requestId, config } satisfies WorkerRequest);
  };
  const cancelExperiment = () => {
    const requestId = ++requestRef.current; experimentRequestRef.current = requestId; setExperimentBusy(false); setExperimentStage(""); setExperimentRowsRead(null);
    workerRef.current?.postMessage({ type: "CANCEL_EXPERIMENT", requestId } satisfies WorkerRequest);
  };
  const sendCleaning = (type: "PREVIEW_CLEANING" | "APPLY_CLEANING", operation: CleaningOperation) => {
    if (!workerRef.current) return;
    const requestId = ++requestRef.current; cleaningRequestRef.current = requestId; setCleaningBusy(true); setCleaningStage(type === "PREVIEW_CLEANING" ? "Previewing expected changes" : "Applying the selected operation"); setCleaningRowsRead(null); setCleaningError("");
    workerRef.current.postMessage({ type, requestId, operation } satisfies WorkerRequest);
  };
  const resetCleaning = () => {
    if (!workerRef.current) return;
    const requestId = ++requestRef.current; cleaningRequestRef.current = requestId; setCleaningBusy(true); setCleaningStage("Restoring original dataset"); setCleaningError("");
    workerRef.current.postMessage({ type: "RESET_CLEANING", requestId } satisfies WorkerRequest);
  };
  const cancelCleaning = () => {
    const requestId = ++requestRef.current; cleaningRequestRef.current = requestId; setCleaningBusy(false);
    workerRef.current?.postMessage({ type: "CANCEL_CLEANING", requestId } satisfies WorkerRequest);
  };
  const requestCsv = () => {
    if (!workerRef.current) return;
    setCsvNotice("");
    const requestId = ++requestRef.current; exportRequestRef.current = requestId; setCsvBusy(true); setCleaningStage("Preparing spreadsheet-safe CSV"); setCleaningRowsRead(null); setCleaningError("");
    workerRef.current.postMessage({ type: "EXPORT_CLEANED_CSV", requestId } satisfies WorkerRequest);
  };
  const cancelCsv = () => {
    const requestId = ++requestRef.current; exportRequestRef.current = requestId; setCsvBusy(false);
    workerRef.current?.postMessage({ type: "CANCEL_EXPORT", requestId } satisfies WorkerRequest);
  };
  const captureChart = useCallback((id: string, title: string, svg: string) => {
    setChartSvgs((current) => current[id]?.svg === svg ? current : { ...current, [id]: { title, svg } }); setLastChartId(id);
  }, []);
  const selectedChart = chartSvgs[lastChartId] ?? Object.values(chartSvgs).at(-1) ?? null;

  const dataReady = Boolean(state.metadata);
  const cleaningBusyAny = cleaningBusy || csvBusy;
  return <main className="workspace-page">
    <header className="workspace-header"><Link className="workspace-back" href="/"><ArrowLeft size={16} /> Back to home</Link><Brand /><span className="workspace-phase"><i /> LOCAL WORKSPACE</span></header>
    <div className="workspace-content">
      <div className="workspace-title-row"><div><div className="eyebrow eyebrow-blue">YOUR WORKSPACE</div><h1>{uploadIntent ? "Upload a dataset" : "Explore a dataset"}</h1><p>{uploadIntent ? "Choose a file or paste rows. Parsing stays in this browser tab." : "Start with the bundled sample or bring in a file to preview."}</p></div><span className="local-pill"><LockKeyhole size={14} /> Processed in this tab</span></div>
      <WorkspaceNavigation active={activeView} datasetReady={dataReady} onChange={(view) => { setActiveView(view); setCleaningOpen(false); setCleaningTab(false); }} />
      {activeView !== "upload" && state.metadata && <div className="workspace-active-version"><strong>{cleaning.active ? "Cleaned working dataset" : "Original dataset"}</strong><span>{state.metadata.filename} · {state.metadata.rowCount.toLocaleString()} rows · {state.metadata.columnCount} columns</span></div>}
      {activeView === "upload" && <UploadPanel key={panelResetKey} state={state} focusOnMount={uploadIntent} onChooseFile={(file) => postLoad({ type: "LOAD_FILE", file })} onPasteText={(text) => postLoad({ type: "LOAD_PASTED_TEXT", text })} onUseSample={() => postLoad({ type: "LOAD_SAMPLE", rows: sampleSalesData.map((row) => ({ ...row })), filename: sampleDatasetName })} onCancel={cancelProcessing} onClear={clearData} />}
      {activeView === "upload" && state.metadata && <DatasetPreview metadata={state.metadata} rows={state.previewRows} onTypeChange={setColumnType} />}
      {activeView === "upload" && !state.metadata && state.status !== "processing" && <div className="workspace-empty"><span><LockKeyhole size={18} /></span><div><strong>No dataset is active</strong><p>Choose a file, paste data, or load the local sample dataset.</p></div></div>}
      {activeView === "analyze" && state.metadata && cleaningOpen && <CleaningView metadata={state.metadata} cleaning={cleaning} analysis={analysisState.analysis} busy={cleaningBusyAny} stage={cleaningStage} rowsRead={cleaningRowsRead} error={cleaningError} impact={cleaningImpact} onPreview={(operation) => sendCleaning("PREVIEW_CLEANING", operation)} onApply={(operation) => sendCleaning("APPLY_CLEANING", operation)} onReset={resetCleaning} onCancel={cancelCleaning} onClearData={clearData} onBackToAnalysis={() => { setCleaningOpen(false); setCleaningTab(false); }} />}
      {activeView === "analyze" && state.metadata && !cleaningOpen && <AnalysisView metadata={state.metadata} state={analysisState} onRun={runAnalysis} onCancel={cancelAnalysis} onOpenChart={openRecommendation} onOpenCleaning={() => { setCleaningOpen(true); setCleaningTab(true); setCleaningImpact(null); }} />}
      {activeView === "visualize" && state.metadata && <VisualizeView metadata={state.metadata} analysisState={analysisState} onGenerate={generateChart} onCancel={cancelAnalysis} onAnalyze={() => setActiveView("analyze")} onExportCapture={captureChart} />}
      {activeView === "experiment" && state.metadata && <ExperimentView metadata={state.metadata} options={experimentOptions} result={experimentResult} busy={experimentBusy} stage={experimentStage} rowsRead={experimentRowsRead} error={experimentError} onLoadOptions={requestOptions} onRun={runExperiment} onCancel={cancelExperiment} onClearResult={() => { setExperimentResult(null); setExperimentError(""); }} />}
      {activeView === "export" && state.metadata && <ExportView metadata={state.metadata} cleaning={cleaning} analysisState={analysisState} experiment={experimentResult} chartSvg={selectedChart} onDownloadCsv={requestCsv} csvBusy={csvBusy} csvNotice={csvNotice} onOpenVisualize={() => setActiveView("visualize")} onOpenAnalyze={() => setActiveView("analyze")} />}
      {activeView !== "upload" && !state.metadata && <div className="workspace-empty"><span><LockKeyhole size={18} /></span><div><strong>Load a dataset to continue</strong><p>Choose a file or use the bundled sample in the Upload step.</p></div><button className="button button-secondary" type="button" onClick={() => setActiveView("upload")}>Go to Upload</button></div>}
      {cleaningBusyAny && activeView === "export" && <div className="analysis-progress" role="status"><span className="analysis-progress-indicator" aria-hidden="true" /><span>{cleaningStage || "Preparing local CSV download"}{cleaningRowsRead !== null ? ` · ${cleaningRowsRead.toLocaleString()} rows processed` : ""}</span><button type="button" className="text-button" onClick={cancelCsv}>Cancel</button></div>}
      {activeView === "export" && cleaningError && <p className="analysis-error" role="alert">{cleaningError}</p>}
      {dataReady && cleaning.active && <p className="workspace-data-version"><strong>Active dataset:</strong> cleaned working data · original {cleaning.originalRows?.toLocaleString()} rows · {state.metadata?.rowCount.toLocaleString()} current rows. Analysis, charts, and experiments use this version.</p>}
      {cleaningTab && <span className="sr-only" role="status">Cleaning workspace opened</span>}
      <div className="workspace-footnote"><span>Your dataset is processed in this browser tab. It isn’t sent to AutoAnalyst’s server.</span><Link href="/">Learn about AutoAnalyst <ArrowRight size={14} /></Link></div>
    </div>
  </main>;
}
