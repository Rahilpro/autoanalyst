import assert from "node:assert/strict";
import test from "node:test";
import { applyCleaningOperation, CleaningCancelledError, createCsvBlob, encodeCsvCell, serializeCsv } from "@/lib/datasets/cleaning";
import type { CleaningState, DatasetMetadata, DatasetRow } from "@/lib/datasets/types";

const original: DatasetRow[] = [
  { value: 2, category: "b", note: "one" },
  { value: null, category: "a", note: "quoted,\"cell\"" },
  { value: 4, category: "b", note: "line\nnext" },
  { value: null, category: null, note: "=1+1" },
  { value: 2, category: "b", note: "one" },
];
const metadata: DatasetMetadata = { filename: "clean.csv", format: "CSV", fileSizeBytes: 100, rowCount: original.length, columnCount: 3, columns: [
  { name: "value", type: "Numeric", missingCount: 2, overridden: false },
  { name: "category", type: "Categorical", missingCount: 1, overridden: false },
  { name: "note", type: "Text", missingCount: 0, overridden: false },
] };
const empty: CleaningState = { active: false, rows: original.length, excludedColumns: [], audit: [] };
const op = (kind: Parameters<typeof applyCleaningOperation>[2]["kind"], columns: string[], constant?: string) => ({ id: `${kind}-${Math.random()}`, kind, columns, ...(constant === undefined ? {} : { constant }) });

test("duplicate and missing-row operations report affected rows and leave original data unchanged", async () => {
  const duplicates = await applyCleaningOperation(original, metadata, op("remove-duplicates", []), empty);
  assert.equal(duplicates.rows.length, 4);
  assert.equal(duplicates.audit.rowsAffected, 1);
  assert.equal(original.length, 5);
  const dropped = await applyCleaningOperation(original, metadata, op("drop-missing", ["value", "category"]), empty);
  assert.deepEqual(dropped.rows.map((row) => row.note), ["one", "line\nnext", "one"]);
  assert.equal(dropped.audit.rowsAffected, 2);
  assert.equal(dropped.audit.missingAfter, 0);
});

test("mean, median, mode and typed constants fill only missing selected cells", async () => {
  const mean = await applyCleaningOperation(original, metadata, op("fill-mean", ["value"]), empty);
  assert.deepEqual(mean.rows.map((row) => row.value), [2, 8 / 3, 4, 8 / 3, 2]);
  assert.equal(mean.audit.rowsAffected, 2);
  const median = await applyCleaningOperation(original, metadata, op("fill-median", ["value"]), empty);
  assert.deepEqual(median.rows.map((row) => row.value), [2, 2, 4, 2, 2]);
  const mode = await applyCleaningOperation(original, metadata, op("fill-mode", ["category"]), empty);
  assert.equal(mode.rows[3].category, "b");
  const constant = await applyCleaningOperation(original, metadata, op("fill-constant", ["value"], "-12.5"), empty);
  assert.equal(constant.rows[1].value, -12.5);
  assert.equal(constant.rows[3].value, -12.5);
  await assert.rejects(() => applyCleaningOperation(original, metadata, op("fill-mean", ["category"]), empty), /Numeric column/);
});

test("ordered cleaning operations build a deterministic audit and can be reset to original references", async () => {
  const first = await applyCleaningOperation(original, metadata, { id: "first", kind: "fill-mean", columns: ["value"] }, empty);
  const second = await applyCleaningOperation(first.rows, first.metadata, { id: "second", kind: "drop-missing", columns: ["category"] }, first.state);
  assert.deepEqual(second.state.audit.map((entry) => entry.id), ["first", "second"]);
  assert.equal(second.audit.rowsBefore, original.length);
  assert.equal(second.audit.rowsAfter, 4);
  assert.equal(second.state.active, true);
  const reset = { active: false, rows: original.length, excludedColumns: [], audit: [] };
  assert.equal(reset.audit.length, 0);
  assert.equal(original[1].value, null);
});

test("column exclusions toggle in audit order and reject unknown names", async () => {
  const excluded = await applyCleaningOperation(original, metadata, { id: "ex", kind: "exclude-columns", columns: ["note"] }, empty);
  assert.deepEqual(excluded.state.excludedColumns, ["note"]);
  const restored = await applyCleaningOperation(original, metadata, { id: "unex", kind: "exclude-columns", columns: ["note"] }, excluded.state);
  assert.deepEqual(restored.state.excludedColumns, []);
  await assert.rejects(() => applyCleaningOperation(original, metadata, { id: "bad", kind: "drop-missing", columns: ["missing"] }, empty), /not present/);
});

test("CSV quoting, unicode and spreadsheet formula policy preserve numeric negatives", async () => {
  const csv = serializeCsv([
    { text: "Zoë, 東京", number: -12, formula: " =SUM(A1:A2)", quote: "say \"yes\"", multiline: "first\nsecond", tab: "\t@SUM(1,2)", unicodeSpace: "\u00a0=1+1", control: "\u0085+1", numericText: "-12.5", numericFormula: "-1+CMD()" },
  ], ["text", "number", "formula", "quote", "multiline", "tab", "unicodeSpace", "control", "numericText", "numericFormula"], true, new Set(["numericText", "numericFormula"]));
  assert.match(csv, /Zoë, 東京/);
  assert.match(csv, /,-12,/);
  assert.match(csv, /' =SUM/);
  assert.match(csv, /"say ""yes"""/);
  assert.match(csv, /"first\nsecond"/);
  assert.match(csv, /'\t@SUM/);
  assert.match(csv, /'\u00a0=1\+1/);
  assert.match(csv, /'\u0085\+1/);
  assert.match(csv, /,-12\.5,/);
  assert.match(csv, /,'-1\+CMD\(\)/);
  assert.equal(encodeCsvCell("-7"), "'-7");
  assert.equal(encodeCsvCell(-7), "-7");
  const workerBlob = await createCsvBlob([{ negative: "-7.5", formula: "-1+CMD()" }], ["negative", "formula"], { numericColumns: new Set(["negative"]) });
  assert.equal(await workerBlob.text(), "negative,formula\r\n-7.5,'-1+CMD()\r\n");
});

test("worker-side cleaning and CSV export stop when cancellation is requested", async () => {
  const largeRows = Array.from({ length: 20_000 }, (_, index) => ({ value: index % 3, category: index % 2 ? "a" : "b", note: `row-${index}` }));
  let cancelCleaning = false;
  await assert.rejects(() => applyCleaningOperation(largeRows, { ...metadata, rowCount: largeRows.length }, { id: "cancel-clean", kind: "remove-duplicates", columns: [] }, { ...empty, rows: largeRows.length }, {
    isCancelled: () => cancelCleaning,
    onProgress: () => { cancelCleaning = true; },
  }), CleaningCancelledError);

  let cancelExport = false;
  await assert.rejects(() => createCsvBlob(largeRows, ["value", "category", "note"], {
    isCancelled: () => cancelExport,
    onProgress: () => { cancelExport = true; },
  }), CleaningCancelledError);
});
