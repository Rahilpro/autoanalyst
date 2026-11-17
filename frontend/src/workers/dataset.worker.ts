/// <reference lib="webworker" />

import { applyColumnTypeOverride, buildDataset } from "@/lib/datasets/schema";
import { detectFileFormat, parseBytes, parseRecords } from "@/lib/datasets/parser";
import { getUploadSizeError, PREVIEW_ROWS } from "@/lib/datasets/types";
import { analyzeDataset, AnalysisCancelledError } from "@/lib/datasets/analysis";
import { generateChart } from "@/lib/datasets/charts";
import { runExperiment, getExperimentColumns, ExperimentCancelledError } from "@/lib/datasets/experiments";
import { applyCleaningOperation, CleaningCancelledError, createCsvBlob, previewCleaningOperation } from "@/lib/datasets/cleaning";
import type { CleaningState, ChartReadyData, DatasetAnalysis, DatasetMetadata, DatasetRow, WorkerRequest, WorkerResponse } from "@/lib/datasets/types";

const worker = self as DedicatedWorkerGlobalScope;
let originalRows: DatasetRow[] = [];
let originalMetadata: DatasetMetadata | null = null;
let cleanedRows: DatasetRow[] | null = null;
let cleanedMetadata: DatasetMetadata | null = null;
let activeRows: DatasetRow[] = [];
let activeMetadata: DatasetMetadata | null = null;
let activeAnalysis: DatasetAnalysis | null = null;
let cleaningState: CleaningState = { active: false, rows: 0, excludedColumns: [], audit: [] };
let datasetRevision = 0;
let analysisRun = 0;
let chartRun = 0;
let cleaningRun = 0;
let exportRun = 0;
let experimentRun = 0;

function invalidateDerived() { activeAnalysis = null; analysisRun += 1; chartRun += 1; }
function clearCleaning() {
  cleanedRows = null;
  cleanedMetadata = null;
  activeRows = originalRows;
  activeMetadata = originalMetadata;
  cleaningState = { active: false, rows: originalRows.length, originalRows: originalRows.length, originalMissing: originalMetadata?.columns.reduce((sum, column) => sum + column.missingCount, 0) ?? 0, excludedColumns: [], audit: [] };
}

function send(message: WorkerResponse) {
  worker.postMessage(message);
}

async function processRequest(request: Extract<WorkerRequest, { type: "LOAD_FILE" | "LOAD_PASTED_TEXT" | "LOAD_SAMPLE" }>) {
  const requestRevision = ++datasetRevision;
  invalidateDerived();
  cleaningRun += 1;
  exportRun += 1;
  experimentRun += 1;
  originalRows = [];
  originalMetadata = null;
  cleanedRows = null;
  cleanedMetadata = null;
  activeRows = [];
  activeMetadata = null;
  activeAnalysis = null;
  cleaningState = { active: false, rows: 0, originalRows: 0, originalMissing: 0, excludedColumns: [], audit: [] };
  const progress = (stage: string, rowsRead?: number) => send({ type: "PARSE_PROGRESS", jobId: request.jobId, stage, ...(rowsRead === undefined ? {} : { rowsRead }) });
  try {
    let parsed;
    let details: { filename: string; format: DatasetMetadata["format"]; fileSizeBytes: number };
    if (request.type === "LOAD_FILE") {
      const sizeError = getUploadSizeError(request.file.size);
      if (sizeError) throw new Error(sizeError);
      const format = detectFileFormat(request.file.name);
      details = { filename: request.file.name, format, fileSizeBytes: request.file.size };
      progress("Reading file");
      const buffer = await request.file.arrayBuffer();
      progress("Parsing file");
      parsed = await parseBytes(new Uint8Array(buffer), details, progress);
    } else if (request.type === "LOAD_PASTED_TEXT") {
      const bytes = new TextEncoder().encode(request.text);
      const sizeError = getUploadSizeError(bytes.byteLength, "pasted data");
      if (sizeError) throw new Error(sizeError);
      details = { filename: "Pasted data", format: "Pasted text", fileSizeBytes: bytes.byteLength };
      progress("Parsing pasted data");
      parsed = await parseBytes(bytes, details, progress);
    } else {
      details = {
        filename: request.filename,
        format: request.filename.toLowerCase().endsWith(".csv") ? "CSV" : "JSON",
        fileSizeBytes: 0,
      };
      progress("Preparing sample dataset");
      parsed = parseRecords(request.rows);
    }

    if (requestRevision !== datasetRevision) return;
    const dataset = buildDataset(parsed, details);
    if (requestRevision !== datasetRevision) return;
    originalRows = dataset.rows;
    originalMetadata = dataset.metadata;
    activeRows = originalRows;
    activeMetadata = originalMetadata;
    cleaningState = { active: false, rows: activeRows.length, originalRows: activeRows.length, originalMissing: activeMetadata.columns.reduce((sum, column) => sum + column.missingCount, 0), excludedColumns: [], audit: [] };
    send({ type: "PARSE_SUCCESS", jobId: request.jobId, metadata: activeMetadata, previewRows: activeRows.slice(0, PREVIEW_ROWS) });
  } catch (error) {
    if (requestRevision !== datasetRevision) return;
    activeRows = [];
    activeMetadata = null;
    originalRows = [];
    originalMetadata = null;
    cleanedRows = null;
    cleanedMetadata = null;
    activeAnalysis = null;
    cleaningState = { active: false, rows: 0, originalRows: 0, originalMissing: 0, excludedColumns: [], audit: [] };
    send({ type: "PARSE_ERROR", jobId: request.jobId, message: error instanceof Error ? error.message : "The dataset could not be read." });
  }
}

async function runAnalysis(requestId: number) {
  if (!activeRows.length || !activeMetadata) {
    send({ type: "ANALYSIS_ERROR", requestId, message: "Load a dataset before running analysis." });
    return;
  }
  const runId = ++analysisRun;
  const revision = datasetRevision;
  const rows = activeRows;
  const metadata = activeMetadata;
  activeAnalysis = null;
  chartRun += 1;
  const isCancelled = () => runId !== analysisRun || revision !== datasetRevision;
  try {
    const analysis = await analyzeDataset(rows, metadata, {
      isCancelled,
      onProgress: (stage, rowsRead) => send({ type: "ANALYSIS_PROGRESS", requestId, stage, rowsRead }),
    });
    if (isCancelled()) throw new AnalysisCancelledError();
    activeAnalysis = analysis;
    send({ type: "ANALYSIS_SUCCESS", requestId, analysis });
  } catch (error) {
    if (error instanceof AnalysisCancelledError || isCancelled()) send({ type: "ANALYSIS_CANCELLED", requestId });
    else send({ type: "ANALYSIS_ERROR", requestId, message: error instanceof Error ? error.message : "Analysis could not be completed." });
  }
}

async function runChart(requestId: number, chartId: string, config: Extract<WorkerRequest, { type: "GENERATE_CHART" }>["config"]) {
  if (!activeRows.length || !activeMetadata || !activeAnalysis) {
    send({ type: "CHART_ERROR", requestId, message: "Run dataset analysis before generating a chart." });
    return;
  }
  const runId = ++chartRun;
  const revision = datasetRevision;
  const rows = activeRows;
  const metadata = activeMetadata;
  const isCancelled = () => runId !== chartRun || revision !== datasetRevision;
  try {
    const chart: ChartReadyData = await generateChart(rows, metadata, config, chartId, {
      isCancelled,
      onProgress: (stage, rowsRead) => send({ type: "ANALYSIS_PROGRESS", requestId, stage, rowsRead }),
    });
    if (isCancelled()) throw new AnalysisCancelledError();
    send({ type: "CHART_SUCCESS", requestId, chart });
  } catch (error) {
    if (error instanceof AnalysisCancelledError || isCancelled()) send({ type: "ANALYSIS_CANCELLED", requestId });
    else send({ type: "CHART_ERROR", requestId, message: error instanceof Error ? error.message : "Chart data could not be generated." });
  }
}

worker.addEventListener("message", (event: MessageEvent<WorkerRequest>) => {
  const request = event.data;
  if (request.type === "LOAD_FILE" || request.type === "LOAD_PASTED_TEXT" || request.type === "LOAD_SAMPLE") {
    void processRequest(request);
    return;
  }
  if (request.type === "SET_COLUMN_TYPE" && activeMetadata && originalMetadata) {
    datasetRevision += 1;
    invalidateDerived();
    experimentRun += 1;
    originalMetadata = applyColumnTypeOverride(originalMetadata, request.columnName, request.columnType);
    if (cleanedMetadata) cleanedMetadata = applyColumnTypeOverride(cleanedMetadata, request.columnName, request.columnType);
    activeMetadata = cleanedMetadata ?? originalMetadata;
    send({ type: "SCHEMA_UPDATED", metadata: activeMetadata });
  } else if (request.type === "ANALYZE_DATASET") {
    void runAnalysis(request.requestId);
  } else if (request.type === "GENERATE_CHART") {
    void runChart(request.requestId, request.chartId, request.config);
  } else if (request.type === "GET_EXPERIMENT_OPTIONS") {
    if (!activeMetadata) send({ type: "EXPERIMENT_ERROR", requestId: request.requestId, message: "Load a dataset before choosing experiment columns." });
    else send({ type: "EXPERIMENT_OPTIONS", requestId: request.requestId, options: getExperimentColumns(activeMetadata, activeRows) });
  } else if (request.type === "RUN_EXPERIMENT") {
    if (!activeMetadata) { send({ type: "EXPERIMENT_ERROR", requestId: request.requestId, message: "Load a dataset before running an experiment." }); return; }
    const runId = ++experimentRun; const revision = datasetRevision;
    void runExperiment(activeRows, activeMetadata, request.config, {
      isCancelled: () => runId !== experimentRun || revision !== datasetRevision,
      onProgress: (stage, rowsRead) => send({ type: "EXPERIMENT_PROGRESS", requestId: request.requestId, stage, rowsRead }),
    }).then((result) => {
      if (runId === experimentRun && revision === datasetRevision) send({ type: "EXPERIMENT_SUCCESS", requestId: request.requestId, result });
    }).catch((error: unknown) => {
      if (error instanceof ExperimentCancelledError || runId !== experimentRun || revision !== datasetRevision) send({ type: "EXPERIMENT_CANCELLED", requestId: request.requestId });
      else send({ type: "EXPERIMENT_ERROR", requestId: request.requestId, message: error instanceof Error ? error.message : "The experiment could not be calculated." });
    });
  } else if (request.type === "APPLY_CLEANING") {
    if (!activeMetadata) { send({ type: "CLEANING_ERROR", requestId: request.requestId, message: "Load a dataset before cleaning." }); return; }
    const runId = ++cleaningRun;
    const revision = datasetRevision;
    const rows = activeRows;
    const metadata = activeMetadata;
    void applyCleaningOperation(rows, metadata, request.operation, cleaningState, {
      isCancelled: () => runId !== cleaningRun || revision !== datasetRevision,
      onProgress: (stage, rowsRead) => send({ type: "CLEANING_PROGRESS", requestId: request.requestId, stage, rowsRead }),
    }).then((result) => {
      if (runId !== cleaningRun || revision !== datasetRevision) return;
      cleanedRows = result.rows;
      cleanedMetadata = result.metadata;
      activeRows = cleanedRows;
      activeMetadata = cleanedMetadata;
      cleaningState = result.state;
      invalidateDerived();
      experimentRun += 1;
      send({ type: "CLEANING_SUCCESS", requestId: request.requestId, metadata: activeMetadata, previewRows: activeRows.slice(0, PREVIEW_ROWS), cleaning: cleaningState });
    }).catch((error: unknown) => {
      if (error instanceof CleaningCancelledError || runId !== cleaningRun || revision !== datasetRevision) send({ type: "CLEANING_CANCELLED", requestId: request.requestId });
      else send({ type: "CLEANING_ERROR", requestId: request.requestId, message: error instanceof Error ? error.message : "Cleaning could not be completed." });
    });
  } else if (request.type === "PREVIEW_CLEANING") {
    if (!activeMetadata) { send({ type: "CLEANING_ERROR", requestId: request.requestId, message: "Load a dataset before previewing cleaning." }); return; }
    const runId = ++cleaningRun;
    const revision = datasetRevision;
    void previewCleaningOperation(activeRows, activeMetadata, request.operation, {
      isCancelled: () => runId !== cleaningRun || revision !== datasetRevision,
      onProgress: (stage, rowsRead) => send({ type: "CLEANING_PROGRESS", requestId: request.requestId, stage, rowsRead }),
    }).then((impact) => { if (runId === cleaningRun && revision === datasetRevision) send({ type: "CLEANING_PREVIEW", requestId: request.requestId, impact }); }).catch((error: unknown) => {
      if (error instanceof CleaningCancelledError || runId !== cleaningRun || revision !== datasetRevision) send({ type: "CLEANING_CANCELLED", requestId: request.requestId });
      else send({ type: "CLEANING_ERROR", requestId: request.requestId, message: error instanceof Error ? error.message : "The cleaning preview could not be calculated." });
    });
  } else if (request.type === "RESET_CLEANING") {
    cleaningRun += 1;
    invalidateDerived();
    experimentRun += 1;
    clearCleaning();
    if (activeMetadata) send({ type: "CLEANING_RESET", requestId: request.requestId, metadata: activeMetadata, previewRows: activeRows.slice(0, PREVIEW_ROWS), cleaning: cleaningState });
  } else if (request.type === "EXPORT_CLEANED_CSV") {
    if (!activeMetadata) send({ type: "CLEANING_ERROR", requestId: request.requestId, message: "Load a dataset before exporting." });
    else {
      const runId = ++exportRun;
      const revision = datasetRevision;
      const columns = activeMetadata.columns.map(({ name }) => name).filter((name) => !cleaningState.excludedColumns.includes(name));
      if (!columns.length) { send({ type: "CLEANING_ERROR", requestId: request.requestId, message: "Select at least one column for the dataset CSV export." }); return; }
      const numericColumns = new Set(activeMetadata.columns.filter(({ type }) => type === "Numeric").map(({ name }) => name));
      void createCsvBlob(activeRows, columns, {
        numericColumns,
        isCancelled: () => runId !== exportRun || revision !== datasetRevision,
        onProgress: (rowsRead) => send({ type: "CLEANING_PROGRESS", requestId: request.requestId, stage: "Preparing spreadsheet-safe CSV", rowsRead }),
      }).then((blob) => {
        if (runId === exportRun && revision === datasetRevision) {
          const suffix = cleaningState.active || cleaningState.excludedColumns.length ? "-cleaned.csv" : "-dataset.csv";
          send({ type: "CLEANED_CSV_SUCCESS", requestId: request.requestId, filename: activeMetadata!.filename.replace(/\.[^.]+$/, "") + suffix, blob });
        }
      }).catch((error: unknown) => {
        if (error instanceof CleaningCancelledError || runId !== exportRun || revision !== datasetRevision) send({ type: "CLEANING_CANCELLED", requestId: request.requestId });
        else send({ type: "CLEANING_ERROR", requestId: request.requestId, message: error instanceof Error ? error.message : "CSV export could not be prepared." });
      });
    }
  } else if (request.type === "CANCEL_CLEANING") {
    cleaningRun += 1;
    send({ type: "CLEANING_CANCELLED", requestId: request.requestId });
  } else if (request.type === "CANCEL_EXPORT") {
    exportRun += 1;
    send({ type: "CLEANING_CANCELLED", requestId: request.requestId });
  } else if (request.type === "CANCEL_EXPERIMENT") {
    experimentRun += 1;
    send({ type: "EXPERIMENT_CANCELLED", requestId: request.requestId });
  } else if (request.type === "CANCEL_ANALYSIS") {
    invalidateDerived();
    send({ type: "ANALYSIS_CANCELLED", requestId: request.requestId });
  } else if (request.type === "CLEAR") {
    datasetRevision += 1;
    invalidateDerived();
    cleaningRun += 1;
    exportRun += 1;
    experimentRun += 1;
    originalRows = [];
    originalMetadata = null;
    cleanedRows = null;
    cleanedMetadata = null;
    activeRows = [];
    activeMetadata = null;
    activeAnalysis = null;
    cleaningState = { active: false, rows: 0, excludedColumns: [], audit: [] };
    send({ type: "CLEARED" });
  }
});

export {};
