import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import { runExperiment } from "@/lib/datasets/experiments";
import { analyzeDataset } from "@/lib/datasets/analysis";
import { generateChart } from "@/lib/datasets/charts";
import { applyCleaningOperation, serializeCsv } from "@/lib/datasets/cleaning";
import { buildDataset } from "@/lib/datasets/schema";
import { parseBytes } from "@/lib/datasets/parser";
import type { CleaningState, DatasetMetadata, DatasetRow } from "@/lib/datasets/types";

const rows: DatasetRow[] = [
  ...[2, 4, 6, 8, 10].map((value) => ({ arm: "treatment", outcome: value, converted: value > 5 ? 1 : 0 })),
  ...[1, 2, 3, 4].map((value) => ({ arm: "control", outcome: value, converted: 0 })),
  { arm: "control", outcome: null, converted: null },
];
const metadata: DatasetMetadata = { filename: "experiment-fixture.csv", format: "CSV", fileSizeBytes: 100, rowCount: rows.length, columnCount: 3, columns: [
  { name: "arm", type: "Categorical", missingCount: 0, overridden: false },
  { name: "outcome", type: "Numeric", missingCount: 0, overridden: false },
  { name: "converted", type: "Numeric", missingCount: 0, overridden: false },
] };

test("Welch result agrees with SciPy reference values for unequal samples and variances", async () => {
  const result = await runExperiment(rows, metadata, { groupColumn: "arm", controlValue: "control", treatmentValue: "treatment", metricColumn: "outcome", metricKind: "continuous", randomized: true });
  assert.equal(result.control.n, 4);
  assert.equal(result.treatment.n, 5);
  assert.equal(result.control.excluded, 1);
  assert.equal(result.control.mean, 2.5);
  assert.equal(result.treatment.mean, 6);
  assert.ok(Math.abs(result.statistic! - 2.2514363231593695) < 1e-12);
  assert.ok(Math.abs(result.pValue! - 0.06913359319239236) < 1e-12);
  assert.ok(Math.abs(result.degreesOfFreedom! - 5.520787746170677) < 1e-12);
  assert.ok(Math.abs(result.confidenceInterval![0] - (-0.3853680805140427)) < 1e-12);
  assert.ok(Math.abs(result.confidenceInterval![1] - 7.385368080514043) < 1e-12);
  assert.equal(result.relativeLift, 140);
  assert.equal(result.effectSizeName, "Cohen's d");
  assert.ok(Math.abs(result.effectSize! - 1.380418616056577) < 1e-12);
  assert.match(result.warning!, /independent/i);
  assert.match(result.verdict, /randomized assignment/i);
});

test("binary test uses pooled z test and Newcombe Wilson score difference interval", async () => {
  const binaryRows: DatasetRow[] = [
    ...Array.from({ length: 100 }, (_, i) => ({ arm: "treatment", outcome: Number(i < 60) })),
    ...Array.from({ length: 80 }, (_, i) => ({ arm: "control", outcome: Number(i < 40) })),
  ];
  const binaryMetadata = { ...metadata, rowCount: binaryRows.length, columns: metadata.columns.slice(0, 2).map((column) => column.name === "outcome" ? column : column) };
  const result = await runExperiment(binaryRows, binaryMetadata, { groupColumn: "arm", controlValue: "control", treatmentValue: "treatment", metricColumn: "outcome", metricKind: "binary", randomized: false });
  assert.equal(result.control.successes, 40);
  assert.equal(result.treatment.successes, 60);
  assert.ok(Math.abs(result.difference - 10) < 1e-12);
  assert.ok(Math.abs(result.statistic! - 1.3416407864998736) < 1e-12);
  assert.ok(Math.abs(result.pValue! - 0.17971249487899998) < 1e-12);
  assert.ok(Math.abs(result.confidenceInterval![0] - (-4.511383593415599)) < 1e-10);
  assert.ok(Math.abs(result.confidenceInterval![1] - 24.0223604589153) < 1e-10);
  assert.ok(Math.abs(result.relativeLift! - 20) < 1e-12);
  assert.ok(Math.abs(result.effectSize! - 0.20135792079033066) < 1e-12);
  assert.equal(result.effectSizeName, "Cohen's h");
  assert.match(result.verdict, /observational comparison/);
  assert.match(result.verdict, /does not establish a causal effect/);
});

test("binary interpretation flags disagreement between pooled z-test and Newcombe interval", async () => {
  const rows: DatasetRow[] = [
    ...Array.from({ length: 11 }, (_, index) => ({ arm: "control", outcome: Number(index < 3) })),
    ...Array.from({ length: 45 }, (_, index) => ({ arm: "treatment", outcome: Number(index < 27) })),
  ];
  const result = await runExperiment(rows, metadata, { groupColumn: "arm", controlValue: "control", treatmentValue: "treatment", metricColumn: "outcome", metricKind: "binary", randomized: true });
  assert.ok(Math.abs(result.pValue! - 0.05105605296849109) < 1e-12);
  assert.ok(result.confidenceInterval![0] > 0);
  assert.match(result.verdict, /different signals.*inconclusive/i);
});

test("small binary samples, zero baselines, invalid groups, and constant continuous values are guarded", async () => {
  const zeroRows: DatasetRow[] = [...Array.from({ length: 20 }, () => ({ arm: "control", outcome: 0 })), ...Array.from({ length: 20 }, (_, i) => ({ arm: "treatment", outcome: Number(i < 3) }))];
  const zeroMetadata = { ...metadata, rowCount: zeroRows.length };
  const zero = await runExperiment(zeroRows, zeroMetadata, { groupColumn: "arm", controlValue: "control", treatmentValue: "treatment", metricColumn: "outcome", metricKind: "binary", randomized: false });
  assert.equal(zero.relativeLift, null);
  assert.equal(zero.testable, false);
  assert.equal(zero.pValue, null);
  assert.match(zero.warning!, /expected success\/failure count below 5/i);
  await assert.rejects(() => runExperiment(rows, metadata, { groupColumn: "arm", controlValue: "control", treatmentValue: "treatment", metricColumn: "arm", metricKind: "continuous", randomized: false }), /numeric metric/i);
  await assert.rejects(() => runExperiment(rows, metadata, { groupColumn: "arm", controlValue: "same", treatmentValue: "same", metricColumn: "outcome", metricKind: "continuous", randomized: false }), /different groups/);
  await assert.rejects(() => runExperiment(rows, metadata, { groupColumn: "outcome", controlValue: "2", treatmentValue: "4", metricColumn: "outcome", metricKind: "continuous", randomized: false }), /categorical/);
  const constantRows: DatasetRow[] = [{ arm: "control", outcome: 1 }, { arm: "control", outcome: 1 }, { arm: "treatment", outcome: 2 }, { arm: "treatment", outcome: 2 }];
  const constant = await runExperiment(constantRows, { ...metadata, rowCount: 4 }, { groupColumn: "arm", controlValue: "control", treatmentValue: "treatment", metricColumn: "outcome", metricKind: "continuous", randomized: false });
  assert.equal(constant.testable, false);
  assert.equal(constant.pValue, null);
});

test("separate synthetic randomized fixture passes parse, analyze, visualize, experiment, clean, and CSV steps", async () => {
  const filename = "randomized-experiment.csv";
  const bytes = await readFile(new URL("./test-fixtures/randomized-experiment.csv", import.meta.url));
  const parsed = await parseBytes(new Uint8Array(bytes), { filename, format: "CSV", fileSizeBytes: bytes.byteLength });
  const dataset = buildDataset(parsed, { filename, format: "CSV", fileSizeBytes: bytes.byteLength });
  const analysis = await analyzeDataset(dataset.rows, dataset.metadata);
  assert.equal(analysis.totalRows, 24);
  const chart = await generateChart(dataset.rows, dataset.metadata, { type: "bar", xColumn: "assignment", yColumn: "score", aggregation: "mean" }, "fixture-chart");
  assert.equal(chart.points.length, 2);
  const result = await runExperiment(dataset.rows, dataset.metadata, { groupColumn: "assignment", controlValue: "control", treatmentValue: "treatment", metricColumn: "score", metricKind: "continuous", randomized: true });
  assert.equal(result.control.n, 12);
  assert.equal(result.treatment.n, 12);
  const cleanState: CleaningState = { active: false, rows: 24, originalRows: 24, originalMissing: 0, excludedColumns: [], audit: [] };
  const cleaned = await applyCleaningOperation(dataset.rows, dataset.metadata, { id: "drop-one-column-missing", kind: "drop-missing", columns: ["score"] }, cleanState);
  assert.equal(cleaned.rows.length, 24);
  const csv = serializeCsv(cleaned.rows, cleaned.metadata.columns.map(({ name }) => name));
  assert.match(csv, /assignment,score,converted/);
  assert.equal(cleaned.audit.rowsBefore, 24);
});

test("long-running experiment yields progress and responds to worker cancellation", async () => {
  const largeRows: DatasetRow[] = Array.from({ length: 20_000 }, (_, index) => ({ arm: index % 2 ? "control" : "treatment", outcome: index % 13 }));
  const largeMetadata: DatasetMetadata = { ...metadata, rowCount: largeRows.length };
  let cancelled = false;
  let progressRows = 0;
  await assert.rejects(() => runExperiment(largeRows, largeMetadata, { groupColumn: "arm", controlValue: "control", treatmentValue: "treatment", metricColumn: "outcome", metricKind: "continuous", randomized: true }, {
    isCancelled: () => cancelled,
    onProgress: (_stage, rowsRead) => { progressRows = rowsRead; cancelled = true; },
  }), /Experiment cancelled/);
  assert.equal(progressRows, 8192);
});
