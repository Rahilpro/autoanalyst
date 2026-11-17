import { isMissing } from "@/lib/datasets/schema";
import type {
  AnalysisFinding,
  CategoricalColumnAnalysis,
  ColumnAnalysis,
  CorrelationResult,
  DatasetAnalysis,
  DatasetMetadata,
  DatasetRow,
  DateColumnAnalysis,
  NumericColumnAnalysis,
} from "@/lib/datasets/types";

const MAX_CORRELATION_COLUMNS = 40;
const CORRELATION_WORK_BUDGET = 20_000_000;
const YIELD_EVERY = 8_192;

export class AnalysisCancelledError extends Error {
  constructor() {
    super("Analysis cancelled.");
    this.name = "AnalysisCancelledError";
  }
}

export type AnalysisOptions = {
  isCancelled?: () => boolean;
  onProgress?: (stage: string, rowsRead: number) => void;
};

function valueString(value: unknown): string {
  if (value instanceof Date) return value.toISOString();
  return String(value);
}

function compactLabel(value: string): string {
  if (value.length <= 180) return value;
  let hash = 0x811c9dc5;
  for (let index = 0; index < value.length; index += 1) hash = Math.imul(hash ^ value.charCodeAt(index), 0x01000193);
  return `${value.slice(0, 164)}…#${(hash >>> 0).toString(36)}`;
}

function numericValue(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "bigint") {
    const number = Number(value);
    return Number.isSafeInteger(number) ? number : null;
  }
  if (typeof value !== "string" || !value.trim()) return null;
  const number = Number(value.trim());
  return Number.isFinite(number) ? number : null;
}

function dateValue(value: unknown): number | null {
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value.getTime();
  if (typeof value !== "string" || !value.trim()) return null;
  const time = Date.parse(value);
  return Number.isNaN(time) ? null : time;
}

function quantile(sorted: number[], probability: number): number | null {
  if (!sorted.length) return null;
  const position = (sorted.length - 1) * probability;
  const lower = Math.floor(position);
  const upper = Math.ceil(position);
  if (lower === upper) return sorted[lower];
  const fraction = position - lower;
  return sorted[lower] + (sorted[upper] - sorted[lower]) * fraction;
}

function sameRow(left: DatasetRow, right: DatasetRow, columns: string[]): boolean {
  return columns.every((column) => {
    const a = left[column];
    const b = right[column];
    if (a instanceof Date || b instanceof Date) return a instanceof Date && b instanceof Date && a.getTime() === b.getTime();
    return typeof a === typeof b && a === b;
  });
}

function rowHash(row: DatasetRow, columns: string[]): string {
  let first = 0x811c9dc5;
  let second = 0x9e3779b9;
  for (const column of columns) {
    const value = row[column];
    const token = value === null || value === undefined
      ? "null:"
      : value instanceof Date
        ? `date:${value.getTime()}`
        : `${typeof value}:${String(value)}`;
    for (let index = 0; index < token.length; index += 1) {
      const code = token.charCodeAt(index);
      first = Math.imul(first ^ code, 0x01000193);
      second = Math.imul(second ^ (code + index), 0x85ebca6b);
    }
    first = Math.imul(first ^ 31, 0x01000193);
    second = Math.imul(second ^ 97, 0xc2b2ae35);
  }
  return `${first >>> 0}:${second >>> 0}`;
}

function finishColumn(column: ColumnAnalysis, totalRows: number): ColumnAnalysis {
  return { ...column, missingPercent: totalRows ? (column.missingCount / totalRows) * 100 : 0 };
}

function finding(
  id: string,
  title: string,
  explanation: string,
  columns: string[],
  severity: AnalysisFinding["severity"],
  evidence: AnalysisFinding["evidence"],
  method?: string,
): AnalysisFinding {
  return { id, title, explanation, columns, severity, evidence, ...(method ? { method } : {}) };
}

async function checkpoint(index: number, total: number, stage: string, options: AnalysisOptions) {
  if (index % YIELD_EVERY !== 0 && index !== total - 1) return;
  if (options.isCancelled?.()) throw new AnalysisCancelledError();
  options.onProgress?.(stage, Math.min(index + 1, total));
  await new Promise<void>((resolve) => setTimeout(resolve, 0));
  if (options.isCancelled?.()) throw new AnalysisCancelledError();
}

async function numericSummary(rows: DatasetRow[], name: string, options: AnalysisOptions, stage: string): Promise<NumericColumnAnalysis> {
  const values: number[] = [];
  let missingCount = 0;
  let invalidCount = 0;
  for (let index = 0; index < rows.length; index += 1) {
    const raw = rows[index][name];
    if (isMissing(raw)) missingCount += 1;
    else {
      const value = numericValue(raw);
      if (value === null) invalidCount += 1;
      else values.push(value);
    }
    await checkpoint(index, rows.length, stage, options);
  }
  values.sort((a, b) => a - b);
  let sum = 0;
  let squaredDeviation = 0;
  for (const value of values) sum += value;
  const mean = values.length ? sum / values.length : null;
  if (mean !== null) for (const value of values) squaredDeviation += (value - mean) ** 2;
  const q1 = quantile(values, 0.25);
  const median = quantile(values, 0.5);
  const q3 = quantile(values, 0.75);
  const iqr = q1 === null || q3 === null ? null : q3 - q1;
  let outlierCount = 0;
  if (q1 !== null && q3 !== null && iqr !== null) {
    const lowerFence = q1 - 1.5 * iqr;
    const upperFence = q3 + 1.5 * iqr;
    for (const value of values) if (value < lowerFence || value > upperFence) outlierCount += 1;
  }
  return {
    kind: "numeric",
    name,
    validCount: values.length,
    missingCount,
    invalidCount,
    missingPercent: rows.length ? (missingCount / rows.length) * 100 : 0,
    mean,
    median,
    min: values[0] ?? null,
    max: values.at(-1) ?? null,
    standardDeviation: values.length ? Math.sqrt(squaredDeviation / values.length) : null,
    q1,
    q3,
    iqr,
    outlierCount,
  };
}

async function categoricalSummary(
  rows: DatasetRow[],
  name: string,
  kind: "categorical" | "text",
  options: AnalysisOptions,
  stage: string,
): Promise<CategoricalColumnAnalysis> {
  const counts = new Map<string, number>();
  let missingCount = 0;
  for (let index = 0; index < rows.length; index += 1) {
    const raw = rows[index][name];
    if (isMissing(raw)) missingCount += 1;
    else {
      const value = valueString(raw);
      counts.set(value, (counts.get(value) ?? 0) + 1);
    }
    await checkpoint(index, rows.length, stage, options);
  }
  const topValues = [...counts.entries()]
    .map(([value, count]) => ({ value: compactLabel(value), count, percent: rows.length ? (count / rows.length) * 100 : 0 }))
    .sort((a, b) => b.count - a.count || a.value.localeCompare(b.value))
    .slice(0, 10);
  return {
    kind,
    name,
    validCount: rows.length - missingCount,
    missingCount,
    invalidCount: 0,
    missingPercent: rows.length ? (missingCount / rows.length) * 100 : 0,
    uniqueCount: counts.size,
    topValues,
  };
}

async function dateSummary(rows: DatasetRow[], name: string, options: AnalysisOptions, stage: string): Promise<DateColumnAnalysis> {
  let missingCount = 0;
  let invalidCount = 0;
  let earliest = Infinity;
  let latest = -Infinity;
  for (let index = 0; index < rows.length; index += 1) {
    const raw = rows[index][name];
    if (isMissing(raw)) missingCount += 1;
    else {
      const timestamp = dateValue(raw);
      if (timestamp === null) invalidCount += 1;
      else { earliest = Math.min(earliest, timestamp); latest = Math.max(latest, timestamp); }
    }
    await checkpoint(index, rows.length, stage, options);
  }
  return {
    kind: "date",
    name,
    validCount: rows.length - missingCount - invalidCount,
    missingCount,
    invalidCount,
    missingPercent: rows.length ? (missingCount / rows.length) * 100 : 0,
    earliest: Number.isFinite(earliest) ? new Date(earliest).toISOString() : null,
    latest: Number.isFinite(latest) ? new Date(latest).toISOString() : null,
  };
}

async function calculateCorrelations(
  rows: DatasetRow[],
  columns: NumericColumnAnalysis[],
  options: AnalysisOptions,
): Promise<{ correlations: CorrelationResult[]; coverage: DatasetAnalysis["correlationCoverage"] }> {
  const selected = [...columns]
    .filter((column) => column.validCount >= 3)
    .sort((a, b) => b.validCount - a.validCount || a.name.localeCompare(b.name))
    .slice(0, MAX_CORRELATION_COLUMNS);
  const totalNumericColumns = columns.filter((column) => column.validCount >= 3).length;
  const pairCount = selected.length * (selected.length - 1) / 2;
  const rowStep = pairCount && rows.length * pairCount > CORRELATION_WORK_BUDGET
    ? Math.ceil(rows.length * pairCount / CORRELATION_WORK_BUDGET)
    : 1;
  const correlations: CorrelationResult[] = [];
  let pairIndex = 0;
  for (let leftIndex = 0; leftIndex < selected.length; leftIndex += 1) {
    for (let rightIndex = leftIndex + 1; rightIndex < selected.length; rightIndex += 1) {
      const left = selected[leftIndex].name;
      const right = selected[rightIndex].name;
      let count = 0;
      let meanX = 0;
      let meanY = 0;
      let m2X = 0;
      let m2Y = 0;
      let covariance = 0;
      let visitedRows = 0;
      for (let rowIndex = 0; rowIndex < rows.length; rowIndex += rowStep) {
        const x = isMissing(rows[rowIndex][left]) ? null : numericValue(rows[rowIndex][left]);
        const y = isMissing(rows[rowIndex][right]) ? null : numericValue(rows[rowIndex][right]);
        if (x !== null && y !== null) {
          count += 1;
          const dx = x - meanX;
          const dy = y - meanY;
          meanX += dx / count;
          meanY += dy / count;
          m2X += dx * (x - meanX);
          m2Y += dy * (y - meanY);
          covariance += dx * (y - meanY);
        }
        visitedRows += 1;
        await checkpoint(visitedRows - 1, Math.ceil(rows.length / rowStep), "Calculating pairwise correlations", options);
      }
      if (count >= 3 && m2X > 0 && m2Y > 0) {
        correlations.push({
          left,
          right,
          coefficient: Math.max(-1, Math.min(1, covariance / Math.sqrt(m2X * m2Y))),
          sampleSize: count,
          sampled: rowStep > 1,
        });
      }
      pairIndex += 1;
      options.onProgress?.(`Calculating pairwise correlations (${pairIndex}/${pairCount})`, pairIndex);
    }
  }
  correlations.sort((a, b) => Math.abs(b.coefficient) - Math.abs(a.coefficient) || a.left.localeCompare(b.left) || a.right.localeCompare(b.right));
  return {
    correlations,
    coverage: {
      totalNumericColumns,
      analyzedNumericColumns: selected.length,
      sampled: rowStep > 1,
      rowStep,
    },
  };
}

function createFindings(
  totalRows: number,
  totalMissing: number,
  missingPercent: number,
  duplicateRows: number,
  duplicatePercent: number,
  columns: ColumnAnalysis[],
  correlations: CorrelationResult[],
  correlationCoverage: DatasetAnalysis["correlationCoverage"],
): AnalysisFinding[] {
  const findings: AnalysisFinding[] = [];
  if (totalMissing > 0) {
    findings.push(finding("dataset-missing", "Some values are missing", `${totalMissing.toLocaleString()} of ${totalRows.toLocaleString()} cells are missing (${missingPercent.toFixed(1)}%).`, [], missingPercent >= 20 ? "high concern" : "warning", [
      { label: "Missing cells", value: totalMissing }, { label: "Total cells", value: totalRows * columns.length }, { label: "Missing percentage", value: Number(missingPercent.toFixed(2)) },
    ]));
  }
  if (duplicateRows > 0) {
    findings.push(finding("duplicate-rows", "Duplicate rows found", `${duplicateRows.toLocaleString()} rows are exact duplicates of an earlier row (${duplicatePercent.toFixed(1)}% of records).`, [], duplicatePercent >= 10 ? "high concern" : "warning", [
      { label: "Duplicate rows", value: duplicateRows }, { label: "Duplicate rate", value: Number(duplicatePercent.toFixed(2)) },
    ], "Rows are duplicates only when every original cell value matches."));
  }
  for (const column of [...columns].filter((item) => item.missingCount > 0).sort((a, b) => b.missingCount - a.missingCount).slice(0, 3)) {
    findings.push(finding(`missing:${column.name}`, `${column.name} has missing values`, `Column ${column.name} contains ${column.missingPercent.toFixed(1)}% missing values (${column.missingCount.toLocaleString()} of ${totalRows.toLocaleString()} rows).`, [column.name], column.missingPercent >= 20 ? "high concern" : "warning", [
      { label: "Missing", value: column.missingCount }, { label: "Rows", value: totalRows }, { label: "Missing percentage", value: Number(column.missingPercent.toFixed(2)) },
    ]));
  }
  for (const column of [...columns].filter((item) => item.invalidCount > 0).sort((a, b) => b.invalidCount - a.invalidCount).slice(0, 3)) {
    findings.push(finding(`invalid:${column.name}`, `${column.name} contains invalid values`, `${column.invalidCount.toLocaleString()} non-missing values in ${column.name} could not be interpreted as ${column.kind === "numeric" ? "numbers" : "dates"}.`, [column.name], column.invalidCount / Math.max(1, totalRows) >= 0.1 ? "high concern" : "warning", [
      { label: "Invalid values", value: column.invalidCount }, { label: "Rows", value: totalRows },
    ]));
  }
  for (const column of [...columns].filter((item): item is NumericColumnAnalysis => item.kind === "numeric" && item.outlierCount > 0).sort((a, b) => b.outlierCount - a.outlierCount).slice(0, 3)) {
    findings.push(finding(`outliers:${column.name}`, `Potential outliers in ${column.name}`, `${column.name} has ${column.outlierCount.toLocaleString()} potential outliers using the 1.5 × IQR rule.`, [column.name], "warning", [
      { label: "Potential outliers", value: column.outlierCount }, { label: "Q1", value: column.q1 ?? "Not available" }, { label: "Q3", value: column.q3 ?? "Not available" },
    ], "Values below Q1 − 1.5 × IQR or above Q3 + 1.5 × IQR are flagged. This rule identifies unusual values; it does not establish an error."));
  }
  const positive = correlations.find((item) => item.coefficient > 0);
  const negative = correlations.find((item) => item.coefficient < 0);
  for (const correlation of [positive, negative]) {
    if (!correlation) continue;
    const direction = correlation.coefficient > 0 ? "positive" : "negative";
    findings.push(finding(`correlation:${correlation.left}:${correlation.right}`, `${direction[0].toUpperCase()}${direction.slice(1)} correlation`, `${correlation.left} and ${correlation.right} have a Pearson correlation of ${correlation.coefficient.toFixed(2)} across ${correlation.sampleSize.toLocaleString()} pairwise complete observations. Correlation describes association, not causation.`, [correlation.left, correlation.right], "information", [
      { label: "Pearson r", value: Number(correlation.coefficient.toFixed(4)) }, { label: "Pairwise observations", value: correlation.sampleSize }, { label: "Rows sampled", value: correlation.sampled ? "Systematic sample" : "Full dataset" },
    ], "Pearson correlation uses pairwise non-missing numeric values. Constant columns and pairs with fewer than three observations are omitted."));
  }
  if (correlationCoverage.totalNumericColumns > correlationCoverage.analyzedNumericColumns) {
    findings.push(finding("correlation-column-cap", "Correlation coverage was limited", `Correlations were calculated for the ${correlationCoverage.analyzedNumericColumns} numeric columns with the most valid values; ${correlationCoverage.totalNumericColumns - correlationCoverage.analyzedNumericColumns} additional numeric columns were omitted to keep analysis responsive.`, [], "information", [
      { label: "Numeric columns analyzed", value: correlationCoverage.analyzedNumericColumns }, { label: "Numeric columns omitted", value: correlationCoverage.totalNumericColumns - correlationCoverage.analyzedNumericColumns },
    ]));
  }
  return findings.slice(0, 12);
}

function recommendationsFor(columns: ColumnAnalysis[]) {
  const numeric = columns.filter((column): column is NumericColumnAnalysis => column.kind === "numeric" && column.validCount > 0);
  const categorical = columns.filter((column): column is CategoricalColumnAnalysis => column.kind === "categorical" && column.validCount > 0);
  const dates = columns.filter((column): column is DateColumnAnalysis => column.kind === "date" && column.validCount > 0);
  const recommendations: DatasetAnalysis["recommendations"] = [];
  if (numeric[0]) recommendations.push({
    id: `histogram:${numeric[0].name}`, title: `${numeric[0].name} distribution`, description: "A full-dataset histogram of numeric values.",
    config: { type: "histogram", xColumn: numeric[0].name, aggregation: "count" },
  });
  if (categorical[0]) recommendations.push({
    id: `category:${categorical[0].name}`, title: `Most common ${categorical[0].name} values`, description: "Top categories ranked by record count.",
    config: { type: "bar", xColumn: categorical[0].name, aggregation: "count" },
  });
  if (dates[0] && numeric[0]) recommendations.push({
    id: `time:${dates[0].name}:${numeric[0].name}`, title: `${numeric[0].name} over time`, description: "Monthly mean by date, using valid date and numeric values.",
    config: { type: "line", xColumn: dates[0].name, yColumn: numeric[0].name, aggregation: "mean" },
  });
  if (numeric.length > 1) recommendations.push({
    id: `scatter:${numeric[0].name}:${numeric[1].name}`, title: `${numeric[0].name} vs ${numeric[1].name}`, description: "A systematic sample of up to 5,000 valid numeric pairs.",
    config: { type: "scatter", xColumn: numeric[0].name, yColumn: numeric[1].name, aggregation: "mean" },
  });
  return recommendations;
}

export async function analyzeDataset(rows: DatasetRow[], metadata: DatasetMetadata, options: AnalysisOptions = {}): Promise<DatasetAnalysis> {
  if (!rows.length) throw new Error("Load a dataset before running analysis.");
  const names = metadata.columns.map((column) => column.name);
  let totalMissing = 0;
  let completeRows = 0;
  let duplicateRows = 0;
  const hashBuckets = new Map<string, number[]>();
  for (let rowIndex = 0; rowIndex < rows.length; rowIndex += 1) {
    let rowComplete = true;
    for (const name of names) {
      if (isMissing(rows[rowIndex][name])) { totalMissing += 1; rowComplete = false; }
    }
    if (rowComplete) completeRows += 1;
    const hash = rowHash(rows[rowIndex], names);
    const candidates = hashBuckets.get(hash);
    if (candidates?.some((candidate) => sameRow(rows[rowIndex], rows[candidate], names))) duplicateRows += 1;
    else if (candidates) candidates.push(rowIndex);
    else hashBuckets.set(hash, [rowIndex]);
    await checkpoint(rowIndex, rows.length, "Profiling rows", options);
  }

  const columnResults: ColumnAnalysis[] = [];
  for (const [columnIndex, column] of metadata.columns.entries()) {
    const stage = `Profiling ${column.name} (${columnIndex + 1}/${metadata.columnCount})`;
    if (column.type === "Numeric") columnResults.push(await numericSummary(rows, column.name, options, stage));
    else if (column.type === "Date/time") columnResults.push(await dateSummary(rows, column.name, options, stage));
    else columnResults.push(await categoricalSummary(rows, column.name, column.type === "Categorical" || column.type === "Boolean" ? "categorical" : "text", options, stage));
  }
  const numericColumns = columnResults.filter((column): column is NumericColumnAnalysis => column.kind === "numeric");
  const { correlations, coverage } = await calculateCorrelations(rows, numericColumns, options);
  const totalCells = rows.length * metadata.columnCount;
  const missingPercent = totalCells ? (totalMissing / totalCells) * 100 : 0;
  const duplicatePercent = rows.length ? (duplicateRows / rows.length) * 100 : 0;
  const invalidValueCount = columnResults.reduce((sum, column) => sum + column.invalidCount, 0);
  const totalOutliers = numericColumns.reduce((sum, column) => sum + column.outlierCount, 0);
  const columns = columnResults.map((column) => finishColumn(column, rows.length));
  const findings = createFindings(rows.length, totalMissing, missingPercent, duplicateRows, duplicatePercent, columns, correlations, coverage);
  return {
    totalRows: rows.length,
    totalColumns: metadata.columnCount,
    totalMissing,
    missingPercent,
    completeRows,
    duplicateRows,
    duplicatePercent,
    invalidValueCount,
    completenessPercent: totalCells ? ((totalCells - totalMissing) / totalCells) * 100 : 100,
    totalOutliers,
    columns,
    correlations,
    correlationCoverage: coverage,
    recommendations: recommendationsFor(columns),
    findings,
  };
}

export const ANALYSIS_METHODS = {
  standardDeviation: "Population standard deviation (divisor n).",
  quartiles: "Linear interpolation at position (n − 1) × p for p = 0.25 and 0.75.",
  outliers: "Potential outliers fall below Q1 − 1.5 × IQR or above Q3 + 1.5 × IQR.",
  duplicates: "Exact duplicate rows require every original cell value to match.",
  correlations: "Pearson r uses pairwise valid numeric values; pairs with fewer than three observations or a constant column are omitted.",
};
