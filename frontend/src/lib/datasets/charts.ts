import { isMissing } from "@/lib/datasets/schema";
import type { ChartConfiguration, ChartDataPoint, ChartReadyData, DatasetMetadata, DatasetRow } from "@/lib/datasets/types";
import { AnalysisCancelledError, type AnalysisOptions } from "@/lib/datasets/analysis";

const MAX_CHART_POINTS = 5_000;
const MAX_GROUP_SERIES = 10;
const YIELD_EVERY = 8_192;

function compactLabel(value: string): string {
  if (value.length <= 180) return value;
  let hash = 0x811c9dc5;
  for (let index = 0; index < value.length; index += 1) hash = Math.imul(hash ^ value.charCodeAt(index), 0x01000193);
  return `${value.slice(0, 164)}…#${(hash >>> 0).toString(36)}`;
}
function getColumn(metadata: DatasetMetadata, name: string) {
  return metadata.columns.find((column) => column.name === name);
}

export function validateChartConfiguration(config: ChartConfiguration, metadata: DatasetMetadata): string | null {
  const x = getColumn(metadata, config.xColumn);
  if (!x) return "Choose an X-axis column that exists in this dataset.";
  if (config.filterColumn && !getColumn(metadata, config.filterColumn)) return "The selected filter column is unavailable.";
  if (config.filterColumn && !config.filterValue?.trim()) return "Enter a value for the selected filter.";
  if (config.groupColumn) {
    const group = getColumn(metadata, config.groupColumn);
    if (!group) return "The selected grouping column is unavailable.";
    if (["Numeric", "Date/time", "ID-like"].includes(group.type)) return "Choose a categorical, boolean, or text column for grouping.";
  }
  if (config.type === "histogram") {
    if (x.type !== "Numeric") return "A histogram needs a numeric X-axis column.";
    return null;
  }
  if (config.type === "scatter") {
    const y = config.yColumn ? getColumn(metadata, config.yColumn) : undefined;
    if (!y) return "Choose a Y-axis column for this scatter plot.";
    if (x.type !== "Numeric" || y.type !== "Numeric") return "Scatter plots require numeric X and Y columns.";
    if (x.name === y.name) return "Choose two different numeric columns for a scatter plot.";
    return null;
  }
  if (!["Categorical", "Boolean", "Text", "Date/time"].includes(x.type)) {
    return "Bar, line, and area charts need a categorical, text, boolean, or date/time X-axis.";
  }
  if (config.aggregation !== "count") {
    const y = config.yColumn ? getColumn(metadata, config.yColumn) : undefined;
    if (!y) return "Choose a numeric Y-axis column for this aggregation.";
    if (y.type !== "Numeric") return "Choose a numeric Y-axis column. ID-like columns are not aggregated as measures.";
  }
  if (config.type === "area" && config.aggregation === "count" && !config.yColumn) return null;
  return null;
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

function pointLabel(value: unknown, date: boolean): string {
  if (date) {
    const timestamp = value instanceof Date ? value.getTime() : Date.parse(String(value));
    if (Number.isFinite(timestamp)) return new Date(timestamp).toISOString().slice(0, 7);
  }
  return String(value);
}

async function yieldIfNeeded(index: number, total: number, options: AnalysisOptions, stage: string) {
  if (index % YIELD_EVERY !== 0 && index !== total - 1) return;
  if (options.isCancelled?.()) throw new AnalysisCancelledError();
  options.onProgress?.(stage, Math.min(index + 1, total));
  await new Promise<void>((resolve) => setTimeout(resolve, 0));
  if (options.isCancelled?.()) throw new AnalysisCancelledError();
}

export async function generateChart(
  rows: DatasetRow[],
  metadata: DatasetMetadata,
  config: ChartConfiguration,
  id: string,
  options: AnalysisOptions = {},
): Promise<ChartReadyData> {
  const error = validateChartConfiguration(config, metadata);
  if (error) throw new Error(error);
  const xColumn = getColumn(metadata, config.xColumn)!;
  const yColumn = config.yColumn ? getColumn(metadata, config.yColumn) : undefined;
  if (config.type === "histogram") {
    const values: number[] = [];
    for (let index = 0; index < rows.length; index += 1) {
      const raw = rows[index][xColumn.name];
      if (!isMissing(raw)) {
        const number = numericValue(raw);
        if (number !== null) values.push(number);
      }
      await yieldIfNeeded(index, rows.length, options, `Building ${xColumn.name} histogram`);
    }
    if (!values.length) throw new Error(`No valid numeric values were found in ${xColumn.name}.`);
    values.sort((a, b) => a - b);
    const min = values[0];
    const max = values.at(-1)!;
    const binCount = min === max ? 1 : Math.max(5, Math.min(30, Math.ceil(Math.sqrt(values.length))));
    const counts = new Array<number>(binCount).fill(0);
    const width = min === max ? 1 : (max - min) / binCount;
    for (const value of values) {
      const index = min === max ? 0 : Math.min(binCount - 1, Math.floor((value - min) / width));
      counts[index] += 1;
    }
    const points: ChartDataPoint[] = counts.map((count, index) => ({
      x: min === max ? String(min) : `${(min + index * width).toPrecision(4)}–${(min + (index + 1) * width).toPrecision(4)}`,
      y: count,
    }));
    return { id, title: `${xColumn.name} distribution`, config, points, series: [], plottedRows: values.length, sourceRows: rows.length, sampled: false, truncated: false, note: `Histogram uses all ${values.length.toLocaleString()} valid numeric values in ${binCount} bins.` };
  }

  if (config.type === "scatter") {
    const yName = yColumn!.name;
    const step = Math.max(1, Math.ceil(rows.length / MAX_CHART_POINTS));
    const points: ChartDataPoint[] = [];
    for (let index = 0; index < rows.length; index += step) {
      const row = rows[index];
      if (config.filterColumn && String(row[config.filterColumn] ?? "") !== config.filterValue) continue;
      const x = isMissing(row[xColumn.name]) ? null : numericValue(row[xColumn.name]);
      const y = isMissing(row[yName]) ? null : numericValue(row[yName]);
      if (x !== null && y !== null) points.push({ x, y });
      await yieldIfNeeded(index, rows.length, options, "Sampling scatter plot points");
    }
    if (!points.length) throw new Error("No valid numeric pairs were found for this scatter plot.");
    return {
      id, title: `${xColumn.name} vs ${yName}`, config, points, series: [], plottedRows: points.length, sourceRows: rows.length,
      sampled: step > 1, truncated: false,
      note: step > 1 ? `Systematic sample: every ${step.toLocaleString()}th source row was checked; ${points.length.toLocaleString()} valid points plotted.` : `All ${points.length.toLocaleString()} valid row pairs are plotted.`,
    };
  }

  type Accumulator = { x: string; series: string; count: number; sum: number; min: number; max: number };
  const buckets = new Map<string, Accumulator>();
  const seriesTotals = new Map<string, number>();
  for (let index = 0; index < rows.length; index += 1) {
    const row = rows[index];
    if (config.filterColumn && String(row[config.filterColumn] ?? "") !== config.filterValue) {
      await yieldIfNeeded(index, rows.length, options, "Applying chart filter");
      continue;
    }
    const rawX = row[xColumn.name];
    if (isMissing(rawX)) {
      await yieldIfNeeded(index, rows.length, options, "Aggregating chart data");
      continue;
    }
    const x = pointLabel(rawX, xColumn.type === "Date/time");
    const series = config.groupColumn ? (isMissing(row[config.groupColumn]) ? "(missing)" : String(row[config.groupColumn])) : "";
    const value = config.aggregation === "count" ? 1 : yColumn && !isMissing(row[yColumn.name]) ? numericValue(row[yColumn.name]) : null;
    if (value !== null) {
      const key = JSON.stringify([x, series]);
      const current = buckets.get(key);
      if (current) {
        current.count += 1;
        current.sum += value;
        current.min = Math.min(current.min, value);
        current.max = Math.max(current.max, value);
      } else buckets.set(key, { x, series, count: 1, sum: value, min: value, max: value });
      seriesTotals.set(series, (seriesTotals.get(series) ?? 0) + 1);
    }
    await yieldIfNeeded(index, rows.length, options, "Aggregating chart data");
  }
  if (!buckets.size) throw new Error("No rows with valid X-axis and measure values matched this chart configuration.");

  const keptSeries = new Set([...seriesTotals.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, MAX_GROUP_SERIES).map(([key]) => key));
  let entries = [...buckets.values()].filter((bucket) => keptSeries.has(bucket.series));
  if (xColumn.type !== "Date/time") entries.sort((a, b) => b.count - a.count || a.x.localeCompare(b.x));
  const originalPointCount = entries.length;
  const truncated = originalPointCount > MAX_CHART_POINTS || keptSeries.size < seriesTotals.size;
  if (entries.length > MAX_CHART_POINTS) entries = entries.slice(0, MAX_CHART_POINTS);
  const points = entries.map((bucket) => ({
    x: xColumn.type === "Date/time" ? bucket.x : compactLabel(bucket.x),
    y: config.aggregation === "count" ? bucket.count
      : config.aggregation === "sum" ? bucket.sum
        : config.aggregation === "mean" ? bucket.sum / bucket.count
          : config.aggregation === "min" ? bucket.min : bucket.max,
    ...(config.groupColumn ? { series: compactLabel(bucket.series) } : {}),
  }));
  if (xColumn.type === "Date/time") points.sort((a, b) => a.x.localeCompare(b.x));
  const note = truncated
    ? `Aggregated from the full dataset. Showing ${points.length.toLocaleString()} of ${originalPointCount.toLocaleString()} category/group points (highest-frequency groups/categories retained).`
    : `Aggregated from the full dataset across ${points.length.toLocaleString()} category/group points.`;
  return {
    id,
    title: `${config.aggregation === "count" ? "Record count" : `${config.aggregation} ${yColumn?.name ?? "records"}`} by ${xColumn.name}`,
    config,
    points,
    series: config.groupColumn ? [...new Set(points.map((point) => point.series ?? ""))] : [],
    plottedRows: points.length,
    sourceRows: rows.length,
    sampled: false,
    truncated,
    note,
  };
}
