import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { applyColumnTypeOverride, buildDataset, inferColumnType } from "@/lib/datasets/schema";
import { detectFileFormat, parseBytes, parseRecords } from "@/lib/datasets/parser";
import { MAX_EXPANDED_BYTES, MAX_ROWS, MAX_XLS_FILE_BYTES } from "@/lib/datasets/types";
import type { DatasetFormat, DatasetRow, ParsedInput } from "@/lib/datasets/types";
import { sampleSalesData, sampleDatasetName } from "@/lib/sample-data";

const fixture = (name: string) => fileURLToPath(new URL(`./test-fixtures/${name}`, import.meta.url));
const readFixture = async (name: string) => new Uint8Array(await readFile(fixture(name)));
const details = (format: DatasetFormat, filename = `records.${format.toLowerCase()}`, fileSizeBytes = 64) => ({ filename, format, fileSizeBytes });

test("CSV, TSV and pasted text parse headers, representative values and missing cells", async () => {
  for (const [name, format, delimiter] of [["records.csv", "CSV", ","], ["records.tsv", "TSV", "Tab"]] as const) {
    const parsed = await parseBytes(await readFixture(name), details(format));
    const dataset = buildDataset(parsed, details(format));
    assert.deepEqual(parsed.names, ["order_id", "region", "revenue"]);
    assert.equal(dataset.metadata.rowCount, 2);
    assert.equal(dataset.metadata.delimiter, delimiter);
    assert.equal(dataset.rows[0].revenue, "125.5");
    assert.equal(dataset.metadata.columns[2].missingCount, 1);
  }
  const pasted = await parseBytes(new TextEncoder().encode("name\tcount\nAda\t3"), details("Pasted text", "Pasted data", 18));
  assert.equal(pasted.delimiter, "Tab");
  assert.equal(pasted.rows[0].name, "Ada");
  const utf16 = await parseBytes(new Uint8Array(Buffer.from("\ufeffname,value\r\nAda,3", "utf16le")), details("CSV"));
  assert.equal(utf16.encoding, "UTF-16 LE");
  const windows1252 = await parseBytes(new Uint8Array([110, 97, 109, 101, 10, 67, 97, 102, 233]), details("CSV"));
  assert.equal(windows1252.encoding, "Windows-1252");
  assert.equal(windows1252.rows[0].name, "Café");
  const duplicateHeaders = await parseBytes(new TextEncoder().encode("Region,region,\nWest,East,North\n"), details("CSV"));
  assert.deepEqual(duplicateHeaders.names, ["Region", "region_2", "Column 3"]);
  assert.deepEqual({ ...duplicateHeaders.rows[0] }, { Region: "West", region_2: "East", "Column 3": "North" });
});

test("JSON and NDJSON parse flat records and reject invalid or nested values", async () => {
  for (const [name, format] of [["records.json", "JSON"], ["records.ndjson", "NDJSON"]] as const) {
    const parsed = await parseBytes(await readFixture(name), details(format));
    assert.equal(parsed.rows.length, 2);
    assert.equal(parsed.rows[0].order_id, "AA-1001");
    assert.equal(parsed.encoding, "UTF-8");
  }
  await assert.rejects(() => parseBytes(new TextEncoder().encode("{bad"), details("JSON")), /invalid JSON/i);
  await assert.rejects(() => parseBytes(new TextEncoder().encode('[{"x":{"nested":true}}]'), details("JSON")), /nested/i);
  await assert.rejects(() => parseBytes(new TextEncoder().encode('{"x":1}\nnope'), details("NDJSON")), /line 2/i);
});

test("real XLSX, legacy XLS and uncompressed Parquet fixtures parse", async () => {
  const workbookBytes = await readFixture("records.xlsx");
  for (const [bytes, format, filename] of [
    [workbookBytes, "XLSX", "records.xlsx"],
    [await readFixture("records.xls"), "XLS", "records.xls"],
    [await readFixture("records.parquet"), "Parquet", "records.parquet"],
  ] as const) {
    const parsed = await parseBytes(bytes, details(format, filename, bytes.byteLength));
    const dataset = buildDataset(parsed, details(format, filename, bytes.byteLength));
    assert.equal(dataset.metadata.rowCount, 2, format);
    assert.equal(dataset.rows[0].order_id, "AA-1001", format);
    assert.equal(dataset.rows[0].revenue, 125.5, format);
  }
  const zipBomb = workbookBytes.slice();
  const zipView = new DataView(zipBomb.buffer, zipBomb.byteOffset, zipBomb.byteLength);
  const centralDirectoryEntry = zipBomb.findIndex((_, index) => index + 4 <= zipBomb.length
    && zipView.getUint32(index, true) === 0x02014b50);
  assert.notEqual(centralDirectoryEntry, -1);
  zipView.setUint32(centralDirectoryEntry + 24, MAX_EXPANDED_BYTES + 1, true);
  await assert.rejects(() => parseBytes(zipBomb, details("XLSX", "large-expanded.xlsx")), /100 MB/i);
});

test("the bundled 120-row sample uses the same parser and metadata pipeline", () => {
  const parsed = parseRecords(sampleSalesData.map((row) => ({ ...row } as DatasetRow)));
  const dataset = buildDataset(parsed, { filename: sampleDatasetName, format: "CSV", fileSizeBytes: 0 });
  assert.equal(dataset.metadata.rowCount, 120);
  assert.equal(dataset.metadata.columnCount, 6);
  assert.deepEqual(dataset.metadata.columns.map(({ name }) => name), Object.keys(sampleSalesData[0]));
  assert.deepEqual({ ...dataset.rows[0] }, sampleSalesData[0]);
});

test("headers are normalized, missing values are counted, and type overrides are metadata", () => {
  const input: ParsedInput = { names: ["Region", "region", ""], rows: [{ Region: "West", region: "East", "": null }] };
  const dataset = buildDataset(input, details("JSON"));
  assert.deepEqual(dataset.metadata.columns.map(({ name }) => name), ["Region", "region_2", "Column 3"]);
  assert.equal(dataset.rows[0]["region_2"], "East");
  assert.equal(dataset.metadata.columns[2].missingCount, 1);
  const updated = applyColumnTypeOverride(dataset.metadata, "Region", "Text");
  assert.equal(updated.columns[0].type, "Text");
  assert.equal(updated.columns[0].overridden, true);
  assert.equal(inferColumnType("active", [true, false]), "Boolean");
  assert.equal(inferColumnType("created_at", ["2025-01-02", "2025-04-06"]), "Date/time");
  assert.equal(inferColumnType("customer_id", ["A-1", "A-2"]), "ID-like");
});

test("empty, corrupt, unsupported, oversized, headerless and over-limit inputs fail clearly", async () => {
  await assert.rejects(() => parseBytes(new Uint8Array(), details("CSV")), /empty/i);
  await assert.rejects(() => parseBytes(new TextEncoder().encode(""), details("CSV")), /empty/i);
  await assert.rejects(async () => {
    const parsed = await parseBytes(new TextEncoder().encode("just one value"), details("CSV"));
    buildDataset(parsed, details("CSV"));
  }, /no useful data rows/i);
  await assert.rejects(() => parseBytes(new Uint8Array([1, 2, 3, 4]), details("XLSX")), /workbook|file|zip|format/i);
  await assert.rejects(() => parseBytes(new Uint8Array(MAX_XLS_FILE_BYTES + 1), details("XLS", "large.xls")), /5 MB/i);
  assert.throws(() => detectFileFormat("table.exe"), /unsupported/i);
  assert.throws(() => {
    if (MAX_ROWS <= 0) throw new Error("unexpected");
    buildDataset({ names: ["a"], rows: Array.from({ length: MAX_ROWS + 1 }, () => ({ a: "x" })) }, details("CSV"));
  }, /row limit/i);
  await assert.rejects(() => parseBytes(new TextEncoder().encode(`a\n${"x\n".repeat(MAX_ROWS + 1)}`), details("CSV")), /row limit/i);
});
