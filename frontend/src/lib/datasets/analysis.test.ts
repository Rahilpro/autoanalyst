import assert from "node:assert/strict";
import test from "node:test";
import { analyzeDataset } from "@/lib/datasets/analysis";
import { generateChart, validateChartConfiguration } from "@/lib/datasets/charts";
import { applyColumnTypeOverride, buildDataset } from "@/lib/datasets/schema";
import { MAX_CELLS, MAX_FILE_BYTES, MAX_ROWS, getUploadSizeError } from "@/lib/datasets/types";
import type { DatasetMetadata, DatasetRow } from "@/lib/datasets/types";
import { analysisUIReducer, initialAnalysisUIState } from "@/lib/datasets/analysis-state";
import { parseRecords } from "@/lib/datasets/parser";
import { sampleSalesData, sampleDatasetName } from "@/lib/sample-data";

const fixtureRows: DatasetRow[] = [
  { amount: 1, quantity: 2, category: "A", day: "2024-01-01", constant: 7, region: "east" },
  { amount: 2, quantity: 4, category: "A", day: "2024-01-02", constant: 7, region: "east" },
  { amount: 3, quantity: null, category: "B", day: "not-a-date", constant: 7, region: "west" },
  { amount: 4, quantity: 8, category: null, day: "2024-01-04", constant: 7, region: "west" },
  { amount: 100, quantity: 200, category: "A", day: "2024-01-05", constant: 7, region: "east" },
  { amount: "invalid", quantity: 10, category: "C", day: null, constant: 7, region: "west" },
  { amount: null, quantity: 14, category: "B", day: "", constant: 7, region: "east" },
  { amount: 1, quantity: 2, category: "A", day: "2024-01-01", constant: 7, region: "east" },
];

function metadataFor(rows = fixtureRows): DatasetMetadata {
  return {
    filename: "synthetic.csv", format: "CSV", fileSizeBytes: 0, rowCount: rows.length, columnCount: 6,
    columns: [
      { name: "amount", type: "Numeric", missingCount: 1, overridden: false },
      { name: "quantity", type: "Numeric", missingCount: 1, overridden: false },
      { name: "category", type: "Categorical", missingCount: 1, overridden: false },
      { name: "day", type: "Date/time", missingCount: 2, overridden: false },
      { name: "constant", type: "Numeric", missingCount: 0, overridden: false },
      { name: "region", type: "Categorical", missingCount: 0, overridden: false },
    ],
  };
}

test("numeric summaries use population standard deviation and interpolated quartiles", async () => {
  const result = await analyzeDataset(fixtureRows, metadataFor());
  const amount = result.columns.find((column) => column.name === "amount");
  assert.equal(amount?.kind, "numeric");
  if (amount?.kind !== "numeric") return;
  assert.equal(amount.validCount, 6);
  assert.equal(amount.missingCount, 1);
  assert.equal(amount.invalidCount, 1);
  assert.equal(amount.mean, 18.5);
  assert.equal(amount.median, 2.5);
  assert.equal(amount.min, 1);
  assert.equal(amount.max, 100);
  assert.equal(amount.q1, 1.25);
  assert.equal(amount.q3, 3.75);
  assert.equal(amount.iqr, 2.5);
  assert.equal(amount.outlierCount, 1);
  assert.ok(Math.abs(amount.standardDeviation! - Math.sqrt(7977.5 / 6)) < 1e-10);
});

test("overview counts missing values, complete rows, and exact duplicates", async () => {
  const result = await analyzeDataset(fixtureRows, metadataFor());
  assert.equal(result.totalRows, 8);
  assert.equal(result.totalColumns, 6);
  assert.equal(result.totalMissing, 5);
  assert.equal(result.missingPercent, 5 / 48 * 100);
  assert.equal(result.completeRows, 4);
  assert.equal(result.duplicateRows, 1);
  assert.equal(result.duplicatePercent, 12.5);
  assert.equal(result.completenessPercent, (43 / 48) * 100);
  assert.ok(result.findings.some((item) => item.id === "duplicate-rows" && item.evidence.some((entry) => entry.label === "Duplicate rows" && entry.value === 1)));
});

test("categorical frequencies and date ranges include missing and invalid counts", async () => {
  const result = await analyzeDataset(fixtureRows, metadataFor());
  const category = result.columns.find((column) => column.name === "category");
  assert.equal(category?.kind, "categorical");
  if (category?.kind !== "categorical") return;
  assert.equal(category.uniqueCount, 3);
  assert.deepEqual(category.topValues.slice(0, 3).map(({ value, count }) => [value, count]), [["A", 4], ["B", 2], ["C", 1]]);
  const date = result.columns.find((column) => column.name === "day");
  assert.equal(date?.kind, "date");
  if (date?.kind !== "date") return;
  assert.equal(date.validCount, 5);
  assert.equal(date.missingCount, 2);
  assert.equal(date.invalidCount, 1);
  assert.equal(date.earliest, "2024-01-01T00:00:00.000Z");
  assert.equal(date.latest, "2024-01-05T00:00:00.000Z");
});

test("large categorical labels are bounded before worker results reach the UI", async () => {
  const longValue = "x".repeat(20_000);
  const rows = [{ label: longValue }, { label: longValue }];
  const metadata: DatasetMetadata = {
    filename: "long-labels.csv", format: "CSV", fileSizeBytes: 40_000, rowCount: 2, columnCount: 1,
    columns: [{ name: "label", type: "Categorical", missingCount: 0, overridden: false }],
  };
  const analysis = await analyzeDataset(rows, metadata);
  const label = analysis.columns[0];
  assert.equal(label.kind, "categorical");
  if (label.kind === "categorical") assert.ok(label.topValues[0].value.length <= 180);
  const chart = await generateChart(rows, metadata, { type: "bar", xColumn: "label", aggregation: "count" }, "long-label-chart");
  assert.ok(String(chart.points[0].x).length <= 180);
});

test("correlations use pairwise valid values and omit constant or insufficient pairs", async () => {
  const result = await analyzeDataset(fixtureRows, metadataFor());
  const pair = result.correlations.find(({ left, right }) => left === "amount" && right === "quantity" || left === "quantity" && right === "amount");
  assert.ok(pair);
  assert.equal(pair.sampleSize, 5);
  assert.ok(Math.abs(pair.coefficient - 1) < 1e-12);
  assert.ok(!result.correlations.some(({ left, right }) => left === "constant" || right === "constant"));
  assert.ok(!result.findings.some((finding) => finding.explanation.includes("statistically significant")));
  assert.ok(result.findings.some((finding) => finding.columns.includes("amount") && finding.columns.includes("quantity")));
});

test("type overrides change analysis interpretation without editing source values", async () => {
  const metadata = metadataFor();
  const updated = applyColumnTypeOverride(metadata, "category", "Numeric");
  const result = await analyzeDataset(fixtureRows, updated);
  const category = result.columns.find((column) => column.name === "category");
  assert.equal(category?.kind, "numeric");
  assert.equal(category?.invalidCount, 7);
  assert.equal(fixtureRows[0].category, "A");
});

test("chart configuration validation rejects incompatible columns with usable messages", () => {
  const metadata = metadataFor();
  assert.match(validateChartConfiguration({ type: "histogram", xColumn: "category", aggregation: "count" }, metadata)!, /numeric/i);
  assert.match(validateChartConfiguration({ type: "scatter", xColumn: "amount", yColumn: "unknown", aggregation: "mean" }, metadata)!, /Y-axis/i);
  const idMetadata = { ...metadata, columns: metadata.columns.map((column) => column.name === "amount" ? { ...column, type: "ID-like" as const } : column) };
  assert.match(validateChartConfiguration({ type: "bar", xColumn: "category", yColumn: "amount", aggregation: "sum" }, idMetadata)!, /numeric/i);
  assert.match(validateChartConfiguration({ type: "bar", xColumn: "category", aggregation: "count", filterColumn: "region" }, metadata)!, /filter/i);
  assert.equal(validateChartConfiguration({ type: "line", xColumn: "day", yColumn: "amount", aggregation: "mean" }, metadata), null);
});

test("chart aggregation honors count, sum, grouping, filters, and the plot point cap", async () => {
  const metadata = metadataFor();
  const sum = await generateChart(fixtureRows, metadata, { type: "bar", xColumn: "category", yColumn: "amount", aggregation: "sum" }, "sum");
  assert.equal(sum.points.find((point) => point.x === "A")?.y, 104);
  const count = await generateChart(fixtureRows, metadata, { type: "bar", xColumn: "category", aggregation: "count" }, "count");
  assert.equal(count.points.find((point) => point.x === "A")?.y, 4);
  const filtered = await generateChart(fixtureRows, metadata, { type: "bar", xColumn: "category", yColumn: "amount", aggregation: "sum", filterColumn: "region", filterValue: "east" }, "filtered");
  assert.equal(filtered.points.find((point) => point.x === "A")?.y, 104);
  const grouped = await generateChart(fixtureRows, metadata, { type: "bar", xColumn: "category", aggregation: "count", groupColumn: "region" }, "grouped");
  assert.ok(grouped.points.some((point) => point.series === "east"));
  const manyRows = Array.from({ length: 10_001 }, (_, index) => ({ x: index, y: index % 17 }));
  const manyMetadata = metadataFor(manyRows);
  manyMetadata.columnCount = 2;
  manyMetadata.columns = [
    { name: "x", type: "Numeric", missingCount: 0, overridden: false },
    { name: "y", type: "Numeric", missingCount: 0, overridden: false },
  ];
  const scatter = await generateChart(manyRows, manyMetadata, { type: "scatter", xColumn: "x", yColumn: "y", aggregation: "mean" }, "scatter");
  assert.equal(scatter.points.length, 3_334);
  assert.equal(scatter.sampled, true);
  assert.match(scatter.note, /systematic sample/i);
});

test("sample and uploaded record arrays share analysis and chart functions", async () => {
  const sampleMetadata = metadataFor(sampleSalesData as unknown as DatasetRow[]);
  sampleMetadata.filename = sampleDatasetName;
  sampleMetadata.rowCount = sampleSalesData.length;
  sampleMetadata.columnCount = 6;
  sampleMetadata.columns = [
    { name: "order_id", type: "ID-like", missingCount: 0, overridden: false },
    { name: "date", type: "Date/time", missingCount: 0, overridden: false },
    { name: "region", type: "Categorical", missingCount: 0, overridden: false },
    { name: "category", type: "Categorical", missingCount: 0, overridden: false },
    { name: "revenue", type: "Numeric", missingCount: 0, overridden: false },
    { name: "quantity", type: "Numeric", missingCount: 0, overridden: false },
  ];
  const sampleRows = parseRecords(sampleSalesData as unknown as DatasetRow[]).rows;
  const analysis = await analyzeDataset(sampleRows, sampleMetadata);
  assert.equal(analysis.totalRows, 120);
  assert.ok(analysis.columns.some((column) => column.name === "revenue" && column.kind === "numeric"));
  const chart = await generateChart(sampleRows, sampleMetadata, analysis.recommendations[0].config, "sample-chart");
  assert.ok(chart.points.length > 0);
});

test("the analysis stays bounded and completes near the supported row limit", async () => {
  const rows = Array.from({ length: MAX_ROWS }, (_, index) => ({ value: index % 11 }));
  const metadata: DatasetMetadata = {
    filename: "near-limit.csv", format: "CSV", fileSizeBytes: 1_500_000, rowCount: rows.length, columnCount: 1,
    columns: [{ name: "value", type: "Numeric", missingCount: 0, overridden: false }],
  };
  const result = await analyzeDataset(rows, metadata);
  assert.equal(result.totalRows, MAX_ROWS);
  assert.equal(result.duplicateRows, MAX_ROWS - 11);
});

test("50 MiB size validation accepts the inclusive boundary and rejects larger input", () => {
  assert.equal(getUploadSizeError(MAX_FILE_BYTES - 1), null);
  assert.equal(getUploadSizeError(MAX_FILE_BYTES), null);
  assert.match(getUploadSizeError(MAX_FILE_BYTES + 1) ?? "", /50 MB/i);
  const belowLimitCsv = new TextEncoder().encode("value\n42\n");
  assert.equal(getUploadSizeError(belowLimitCsv.byteLength), null);
});

test("cell limits reject a sparse dataset under the file and row caps", () => {
  const columnCount = 21;
  const rowCount = Math.floor(MAX_CELLS / columnCount) + 1;
  const names = Array.from({ length: columnCount }, (_, index) => `column_${index}`);
  const rows = new Array<DatasetRow>(rowCount);
  assert.ok(rowCount < MAX_ROWS);
  assert.throws(() => buildDataset({ names, rows }, { filename: "cell-limit.csv", format: "CSV", fileSizeBytes: 2_000_000 }), /cell safety limit/i);
});

test("analysis UI state resets after replacing the active dataset", () => {
  const running = analysisUIReducer(initialAnalysisUIState, { type: "analysis-start" });
  const cancelled = analysisUIReducer(running, { type: "analysis-cancel" });
  assert.equal(cancelled.analysis, null);
  assert.deepEqual(cancelled.charts, []);
  assert.equal(cancelled.status, "idle");
  assert.deepEqual(analysisUIReducer(cancelled, { type: "reset" }), initialAnalysisUIState);
});
