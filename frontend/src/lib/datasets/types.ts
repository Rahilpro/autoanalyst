export const MAX_FILE_BYTES = 50 * 1024 * 1024;
export const MAX_XLS_FILE_BYTES = 5 * 1024 * 1024;
export const MAX_ROWS = 250_000;
export const MAX_COLUMNS = 500;
export const MAX_CELLS = 5_000_000;
export const MAX_EXPANDED_BYTES = 100 * 1024 * 1024;
export const PREVIEW_ROWS = 100;

export function getUploadSizeError(sizeBytes: number, dataLabel = "file"): string | null {
  if (sizeBytes <= MAX_FILE_BYTES) return null;
  const subject = dataLabel === "file" ? "This file" : "Pasted data";
  return `${subject} is larger than the ${MAX_FILE_BYTES / (1024 * 1024)} MB limit.`;
}

export type ColumnType = "Numeric" | "Categorical" | "Date/time" | "Boolean" | "Text" | "ID-like";
export type DatasetFormat = "CSV" | "TSV" | "XLSX" | "XLS" | "JSON" | "NDJSON" | "Parquet" | "Pasted text";
export type DatasetCell = string | number | bigint | boolean | Date | null;
export type DatasetRow = Record<string, DatasetCell>;

export type DatasetColumn = {
  name: string;
  type: ColumnType;
  missingCount: number;
  overridden: boolean;
};

export type DatasetMetadata = {
  filename: string;
  format: DatasetFormat;
  fileSizeBytes: number;
  rowCount: number;
  columnCount: number;
  columns: DatasetColumn[];
  delimiter?: string;
  encoding?: string;
};

export type FindingSeverity = "information" | "warning" | "high concern";
export type AnalysisFinding = {
  id: string;
  title: string;
  explanation: string;
  columns: string[];
  severity: FindingSeverity;
  evidence: Array<{ label: string; value: string | number }>;
  method?: string;
};

export type NumericColumnAnalysis = {
  kind: "numeric";
  name: string;
  validCount: number;
  missingCount: number;
  invalidCount: number;
  missingPercent: number;
  mean: number | null;
  median: number | null;
  min: number | null;
  max: number | null;
  standardDeviation: number | null;
  q1: number | null;
  q3: number | null;
  iqr: number | null;
  outlierCount: number;
};

export type CategoricalColumnAnalysis = {
  kind: "categorical" | "text";
  name: string;
  validCount: number;
  missingCount: number;
  invalidCount: number;
  missingPercent: number;
  uniqueCount: number;
  topValues: Array<{ value: string; count: number; percent: number }>;
};

export type DateColumnAnalysis = {
  kind: "date";
  name: string;
  validCount: number;
  missingCount: number;
  invalidCount: number;
  missingPercent: number;
  earliest: string | null;
  latest: string | null;
};

export type ColumnAnalysis = NumericColumnAnalysis | CategoricalColumnAnalysis | DateColumnAnalysis;
export type CorrelationResult = { left: string; right: string; coefficient: number; sampleSize: number; sampled: boolean };
export type ChartType = "histogram" | "bar" | "line" | "area" | "scatter";
export type ChartAggregation = "count" | "sum" | "mean" | "min" | "max";
export type ChartConfiguration = {
  type: ChartType;
  xColumn: string;
  yColumn?: string;
  aggregation: ChartAggregation;
  groupColumn?: string;
  filterColumn?: string;
  filterValue?: string;
};
export type ChartRecommendation = { id: string; title: string; description: string; config: ChartConfiguration };
export type ChartDataPoint = { x: string | number; y: number; series?: string };
export type ChartReadyData = {
  id: string;
  title: string;
  config: ChartConfiguration;
  points: ChartDataPoint[];
  series: string[];
  plottedRows: number;
  sourceRows: number;
  sampled: boolean;
  truncated: boolean;
  note: string;
};
export type DatasetAnalysis = {
  totalRows: number;
  totalColumns: number;
  totalMissing: number;
  missingPercent: number;
  completeRows: number;
  duplicateRows: number;
  duplicatePercent: number;
  invalidValueCount: number;
  completenessPercent: number;
  totalOutliers: number;
  columns: ColumnAnalysis[];
  correlations: CorrelationResult[];
  correlationCoverage: { totalNumericColumns: number; analyzedNumericColumns: number; sampled: boolean; rowStep: number };
  recommendations: ChartRecommendation[];
  findings: AnalysisFinding[];
};

export type CleaningKind = "remove-duplicates" | "drop-missing" | "fill-mean" | "fill-median" | "fill-mode" | "fill-constant" | "exclude-columns";
export type CleaningOperation = { id: string; kind: CleaningKind; columns: string[]; constant?: string };
export type CleaningAuditEntry = {
  id: string;
  kind: CleaningKind;
  columns: string[];
  constant?: string;
  timestamp: string;
  rowsAffected: number;
  rowsBefore: number;
  rowsAfter: number;
  missingBefore: number;
  missingAfter: number;
};
export type CleaningState = { active: boolean; rows: number; originalRows?: number; originalMissing?: number; excludedColumns: string[]; audit: CleaningAuditEntry[] };

export type WorkerRequest =
  | { type: "LOAD_FILE"; jobId: number; file: File }
  | { type: "LOAD_PASTED_TEXT"; jobId: number; text: string }
  | { type: "LOAD_SAMPLE"; jobId: number; rows: DatasetRow[]; filename: string }
  | { type: "SET_COLUMN_TYPE"; columnName: string; columnType: ColumnType }
  | { type: "ANALYZE_DATASET"; requestId: number }
  | { type: "GENERATE_CHART"; requestId: number; chartId: string; config: ChartConfiguration }
  | { type: "GET_EXPERIMENT_OPTIONS"; requestId: number }
  | { type: "RUN_EXPERIMENT"; requestId: number; config: import("@/lib/datasets/experiments").ExperimentConfig }
  | { type: "APPLY_CLEANING"; requestId: number; operation: CleaningOperation }
  | { type: "PREVIEW_CLEANING"; requestId: number; operation: CleaningOperation }
  | { type: "RESET_CLEANING"; requestId: number }
  | { type: "EXPORT_CLEANED_CSV"; requestId: number }
  | { type: "CANCEL_CLEANING"; requestId: number }
  | { type: "CANCEL_EXPORT"; requestId: number }
  | { type: "CANCEL_EXPERIMENT"; requestId: number }
  | { type: "CANCEL_ANALYSIS"; requestId: number }
  | { type: "CLEAR" };

export type WorkerResponse =
  | { type: "PARSE_PROGRESS"; jobId: number; stage: string; rowsRead?: number }
  | { type: "PARSE_SUCCESS"; jobId: number; metadata: DatasetMetadata; previewRows: DatasetRow[] }
  | { type: "PARSE_ERROR"; jobId: number; message: string }
  | { type: "SCHEMA_UPDATED"; metadata: DatasetMetadata }
  | { type: "ANALYSIS_PROGRESS"; requestId: number; stage: string; rowsRead?: number }
  | { type: "ANALYSIS_SUCCESS"; requestId: number; analysis: DatasetAnalysis }
  | { type: "ANALYSIS_ERROR"; requestId: number; message: string }
  | { type: "ANALYSIS_CANCELLED"; requestId: number }
  | { type: "CHART_SUCCESS"; requestId: number; chart: ChartReadyData }
  | { type: "CHART_ERROR"; requestId: number; message: string }
  | { type: "EXPERIMENT_OPTIONS"; requestId: number; options: import("@/lib/datasets/experiments").ExperimentColumnOptions }
  | { type: "EXPERIMENT_SUCCESS"; requestId: number; result: import("@/lib/datasets/experiments").ExperimentResult }
  | { type: "EXPERIMENT_ERROR"; requestId: number; message: string }
  | { type: "EXPERIMENT_PROGRESS"; requestId: number; stage: string; rowsRead?: number }
  | { type: "EXPERIMENT_CANCELLED"; requestId: number }
  | { type: "CLEANING_PROGRESS"; requestId: number; stage: string; rowsRead?: number }
  | { type: "CLEANING_CANCELLED"; requestId: number }
  | { type: "CLEANING_PREVIEW"; requestId: number; impact: { rowsAffected: number; rowsBefore: number; rowsAfter: number; missingBefore: number; missingAfter: number; columns: string[] } }
  | { type: "CLEANING_SUCCESS"; requestId: number; metadata: DatasetMetadata; previewRows: DatasetRow[]; cleaning: CleaningState }
  | { type: "CLEANING_ERROR"; requestId: number; message: string }
  | { type: "CLEANING_RESET"; requestId: number; metadata: DatasetMetadata; previewRows: DatasetRow[]; cleaning: CleaningState }
  | { type: "CLEANED_CSV_SUCCESS"; requestId: number; filename: string; blob: Blob }
  | { type: "CLEARED" };

export type ParsedDataset = {
  metadata: DatasetMetadata;
  rows: DatasetRow[];
};

export type DatasetWorkspaceState = {
  status: "empty" | "processing" | "ready" | "error";
  stage: string;
  rowsRead?: number;
  message: string;
  metadata: DatasetMetadata | null;
  previewRows: DatasetRow[];
};

export type ParsedInput = {
  rows: DatasetRow[];
  names: string[];
  delimiter?: string;
  encoding?: string;
};
