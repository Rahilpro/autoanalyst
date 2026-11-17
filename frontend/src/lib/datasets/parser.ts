import Papa from "papaparse";
import { parquetMetadataAsync, parquetReadObjects, parquetSchema } from "hyparquet";
import { MAX_CELLS, MAX_COLUMNS, MAX_EXPANDED_BYTES, MAX_ROWS, MAX_XLS_FILE_BYTES } from "@/lib/datasets/types";
import type { DatasetCell, DatasetFormat, DatasetRow, ParsedInput } from "@/lib/datasets/types";
import { normalizeColumnNames } from "@/lib/datasets/schema";

export type ParseProgress = (stage: string, rowsRead?: number) => void;

export type FileDescriptor = {
  filename: string;
  format: DatasetFormat;
  fileSizeBytes: number;
};

export const FORMAT_SUPPORT: Record<string, DatasetFormat> = {
  csv: "CSV",
  tsv: "TSV",
  xlsx: "XLSX",
  xls: "XLS",
  json: "JSON",
  ndjson: "NDJSON",
  jsonl: "NDJSON",
  parquet: "Parquet",
};

export function detectFileFormat(filename: string): DatasetFormat {
  const extension = filename.split(".").pop()?.toLowerCase() ?? "";
  const format = FORMAT_SUPPORT[extension];
  if (!format) throw new Error("Unsupported file type. Choose CSV, TSV, XLSX, XLS, JSON, NDJSON, or Parquet.");
  return format;
}

export function decodeText(bytes: Uint8Array): { text: string; encoding: string } {
  if (bytes.length >= 2 && bytes[0] === 0xff && bytes[1] === 0xfe) {
    return { text: new TextDecoder("utf-16le").decode(bytes.subarray(2)), encoding: "UTF-16 LE" };
  }
  if (bytes.length >= 2 && bytes[0] === 0xfe && bytes[1] === 0xff) {
    return { text: new TextDecoder("utf-16be").decode(bytes.subarray(2)), encoding: "UTF-16 BE" };
  }
  const utf8 = bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf ? bytes.subarray(3) : bytes;
  try {
    return { text: new TextDecoder("utf-8", { fatal: true }).decode(utf8), encoding: "UTF-8" };
  } catch {
    return { text: new TextDecoder("windows-1252").decode(bytes), encoding: "Windows-1252" };
  }
}

function makeRow(values: unknown[], names: string[]): DatasetRow {
  const row: DatasetRow = Object.create(null) as DatasetRow;
  names.forEach((name, index) => {
    const value = values[index];
    if (value === null || value === undefined || typeof value === "string" || typeof value === "number" || typeof value === "bigint" || typeof value === "boolean" || value instanceof Date) {
      row[name] = value as DatasetCell ?? null;
      return;
    }
    throw new Error(`Nested values are not supported in column “${name}”.`);
  });
  return row;
}

function parseDelimited(text: string, delimiter: string | undefined, encoding: string, onProgress: ParseProgress): ParsedInput {
  if (!text.trim()) throw new Error("The selected file is empty.");
  const rows: DatasetRow[] = [];
  let names: string[] = [];
  let detectedDelimiter = delimiter ?? ",";
  let parseError: string | undefined;
  let expandedBytes = 0;
  Papa.parse<unknown[]>(text, {
    delimiter: delimiter ?? "",
    header: false,
    dynamicTyping: false,
    skipEmptyLines: "greedy",
    worker: false,
    step(results, parser) {
      detectedDelimiter = results.meta.delimiter || detectedDelimiter;
      const fatalError = results.errors.find((error) => error.code !== "UndetectableDelimiter");
      if (fatalError && !parseError) {
        parseError = fatalError.message;
        parser.abort();
        return;
      }
      if (names.length === 0) {
        const rawNames = results.data.map((value) => value === null || value === undefined ? "" : String(value));
        if (rawNames.every((name) => !name.trim())) {
          parseError = "No column headers were found in the first row";
          parser.abort();
          return;
        }
        names = normalizeColumnNames(rawNames);
        return;
      }
      if (rows.length >= MAX_ROWS) {
        parseError = `This file exceeds the ${MAX_ROWS.toLocaleString()} row limit`;
        parser.abort();
        return;
      }
      if ((rows.length + 1) * names.length > MAX_CELLS) {
        parseError = `This file exceeds the ${MAX_CELLS.toLocaleString()} cell safety limit`;
        parser.abort();
        return;
      }
      const values = results.data;
      if (values.length > names.length && values.slice(names.length).some((value) => String(value ?? "").trim() !== "")) {
        parseError = `Row ${rows.length + 2} has more cells than the header row`;
        parser.abort();
        return;
      }
      for (let index = 0; index < names.length; index += 1) {
        expandedBytes += String(values[index] ?? "").length * 2;
        if (expandedBytes > MAX_EXPANDED_BYTES) {
          parseError = "The expanded dataset exceeds the 100 MB in-memory safety limit";
          parser.abort();
          return;
        }
      }
      rows.push(makeRow(names.map((_, column) => values[column] ?? null), names));
      if (rows.length > 0 && rows.length % 5000 === 0) onProgress("Parsing delimited rows", rows.length);
    },
  });
  if (parseError) throw new Error(`${parseError}.`);
  if (names.length === 0) throw new Error("No rows were found in this file.");
  if (names.length > MAX_COLUMNS) throw new Error(`This file exceeds the ${MAX_COLUMNS} column safety limit.`);
  return { names, rows, delimiter: detectedDelimiter === "\t" ? "Tab" : detectedDelimiter, encoding };
}

function parseJsonRecords(text: string, ndjson: boolean, encoding: string): ParsedInput {
  if (!text.trim()) throw new Error("The selected file is empty.");
  let records: unknown[];
  if (ndjson) {
    records = [];
    const lines = text.split(/\r?\n/);
    for (let index = 0; index < lines.length; index += 1) {
      if (!lines[index].trim()) continue;
      try {
        records.push(JSON.parse(lines[index]) as unknown);
      } catch {
        throw new Error(`Invalid JSON on line ${index + 1}.`);
      }
      if (records.length > MAX_ROWS) throw new Error(`This file exceeds the ${MAX_ROWS.toLocaleString()} row limit.`);
    }
  } else {
    let parsed: unknown;
    try {
      parsed = JSON.parse(text) as unknown;
    } catch {
      throw new Error("This file contains invalid JSON.");
    }
    if (!Array.isArray(parsed)) throw new Error("JSON files must contain an array of record objects.");
    if (parsed.length > MAX_ROWS) throw new Error(`This file exceeds the ${MAX_ROWS.toLocaleString()} row limit.`);
    records = parsed;
  }
  if (records.length === 0) throw new Error("No data records were found.");
  if (!records.every((record) => record !== null && typeof record === "object" && !Array.isArray(record))) {
    throw new Error("Each JSON row must be a flat object with scalar values.");
  }
  const rawNames = new Set<string>();
  for (const record of records as Record<string, unknown>[]) {
    for (const [key, value] of Object.entries(record)) {
      if (value !== null && !["string", "number", "boolean"].includes(typeof value)) {
        throw new Error(`Nested or complex JSON values are not supported (column “${key}”).`);
      }
      rawNames.add(key);
      if (rawNames.size > MAX_COLUMNS) throw new Error(`This file exceeds the ${MAX_COLUMNS} column safety limit.`);
    }
  }
  if (rawNames.size === 0) throw new Error("The JSON records do not contain any columns.");
  const rawNameList = [...rawNames];
  const names = normalizeColumnNames(rawNameList);
  if (names.length > MAX_COLUMNS) throw new Error(`This file exceeds the ${MAX_COLUMNS} column safety limit.`);
  if (records.length * names.length > MAX_CELLS) throw new Error(`This file exceeds the ${MAX_CELLS.toLocaleString()} cell safety limit.`);
  let sourceCells = 0;
  let expandedBytes = 0;
  for (const record of records as Record<string, DatasetCell>[]) {
    for (const value of Object.values(record)) {
      sourceCells += 1;
      if (sourceCells > MAX_CELLS) throw new Error(`This file exceeds the ${MAX_CELLS.toLocaleString()} cell safety limit.`);
      expandedBytes += typeof value === "string" ? value.length * 2 : 8;
      if (expandedBytes > MAX_EXPANDED_BYTES) throw new Error("The expanded dataset exceeds the 100 MB in-memory safety limit.");
    }
  }
  const namesUnchanged = names.every((name, index) => name === rawNameList[index]);
  return {
    names,
    encoding,
    rows: namesUnchanged
      ? records as DatasetRow[]
      : (records as Record<string, DatasetCell>[]).map((record) => makeRow(rawNameList.map((name) => record[name] ?? null), names)),
  };
}

function assertZipExpansionLimit(bytes: Uint8Array) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const eocdSignature = 0x06054b50;
  const minimumOffset = Math.max(0, bytes.length - 65_557);
  let eocdOffset = -1;
  for (let offset = bytes.length - 22; offset >= minimumOffset; offset -= 1) {
    if (view.getUint32(offset, true) === eocdSignature) { eocdOffset = offset; break; }
  }
  if (eocdOffset < 0) throw new Error("This Excel workbook has an invalid ZIP directory.");
  const entryCount = view.getUint16(eocdOffset + 10, true);
  const directorySize = view.getUint32(eocdOffset + 12, true);
  let offset = view.getUint32(eocdOffset + 16, true);
  if (entryCount === 0xffff || directorySize === 0xffffffff || offset === 0xffffffff) {
    throw new Error("ZIP64 Excel workbooks are not supported yet.");
  }
  const directoryEnd = offset + directorySize;
  if (directoryEnd > eocdOffset || entryCount > 20_000) throw new Error("This Excel workbook has an invalid ZIP directory.");
  let expandedBytes = 0;
  for (let entry = 0; entry < entryCount; entry += 1) {
    if (offset + 46 > directoryEnd || view.getUint32(offset, true) !== 0x02014b50) throw new Error("This Excel workbook has a corrupt ZIP directory.");
    const flags = view.getUint16(offset + 8, true);
    const compressedSize = view.getUint32(offset + 20, true);
    const uncompressedSize = view.getUint32(offset + 24, true);
    const nameLength = view.getUint16(offset + 28, true);
    const extraLength = view.getUint16(offset + 30, true);
    const commentLength = view.getUint16(offset + 32, true);
    if ((flags & 1) !== 0) throw new Error("Password-protected Excel workbooks are not supported.");
    if (compressedSize === 0xffffffff || uncompressedSize === 0xffffffff) throw new Error("ZIP64 Excel workbooks are not supported yet.");
    expandedBytes += uncompressedSize;
    if (!Number.isSafeInteger(expandedBytes) || expandedBytes > MAX_EXPANDED_BYTES) {
      throw new Error("This workbook expands beyond the 100 MB in-memory safety limit.");
    }
    offset += 46 + nameLength + extraLength + commentLength;
  }
  if (offset !== directoryEnd) throw new Error("This Excel workbook has a corrupt ZIP directory.");
}

async function parseSpreadsheet(bytes: Uint8Array, format: "XLSX" | "XLS", onProgress: ParseProgress): Promise<ParsedInput> {
  onProgress("Preparing spreadsheet reader");
  if (format === "XLSX") assertZipExpansionLimit(bytes);
  if (format === "XLS" && bytes.byteLength > MAX_XLS_FILE_BYTES) {
    throw new Error("Legacy .xls files are limited to 5 MB to keep browser memory use predictable.");
  }
  const { default: initExcel, Workbook } = await import("@kuramajs/excel");
  await initExcel();
  const workbook = Workbook.open(bytes);
  let iterator: Iterator<unknown[]> | undefined;
  try {
    const sheetInfo = workbook.sheets().find((sheet) => sheet.visibility === "Visible");
    if (!sheetInfo) throw new Error("This workbook has no visible worksheets.");
    iterator = workbook.iterRows(sheetInfo.name);
    const first = iterator.next();
    if (first.done || !first.value) throw new Error("The first worksheet is empty.");
    const rawNames = first.value.map((value) => value === null || value === undefined ? "" : String(value));
    if (rawNames.every((name) => !name.trim())) throw new Error("No column headers were found in the first worksheet row.");
    const names = normalizeColumnNames(rawNames);
    if (names.length > MAX_COLUMNS) throw new Error(`This worksheet exceeds the ${MAX_COLUMNS} column safety limit.`);
    const rows: DatasetRow[] = [];
    let expandedBytes = 0;
    let current = iterator.next();
    while (!current.done && current.value) {
      if (rows.length >= MAX_ROWS) throw new Error(`This worksheet exceeds the ${MAX_ROWS.toLocaleString()} row limit.`);
      if ((rows.length + 1) * names.length > MAX_CELLS) throw new Error(`This worksheet exceeds the ${MAX_CELLS.toLocaleString()} cell safety limit.`);
      for (const value of current.value) {
        expandedBytes += typeof value === "string" ? value.length * 2 : 8;
        if (expandedBytes > MAX_EXPANDED_BYTES) throw new Error("The expanded dataset exceeds the 100 MB in-memory safety limit.");
      }
      rows.push(makeRow(names.map((_, index) => current.value?.[index] ?? null), names));
      if (rows.length % 5000 === 0) {
        onProgress("Reading worksheet rows", rows.length);
        await new Promise<void>((resolve) => setTimeout(resolve, 0));
      }
      current = iterator.next();
    }
    if (rows.length === 0) throw new Error("The first worksheet contains no useful data rows.");
    onProgress("Finishing spreadsheet", rows.length);
    return { names, rows };
  } finally {
    // The iterator may own native buffers in addition to the workbook's WASM memory.
    if (iterator && "return" in iterator && typeof iterator.return === "function") iterator.return();
    workbook.free();
  }
}

async function parseParquet(bytes: Uint8Array, onProgress: ParseProgress): Promise<ParsedInput> {
  onProgress("Checking Parquet metadata");
  const buffer: ArrayBuffer = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;
  const file = { byteLength: bytes.byteLength, slice: (start: number, end?: number) => buffer.slice(start, end) };
  const metadata = await parquetMetadataAsync(file);
  const rowCount = Number(metadata.num_rows);
  if (!Number.isSafeInteger(rowCount) || rowCount < 0) throw new Error("The Parquet row count is invalid.");
  if (rowCount > MAX_ROWS) throw new Error(`This Parquet file exceeds the ${MAX_ROWS.toLocaleString()} row limit.`);
  const schema = parquetSchema(metadata);
  const fields = schema.children;
  if (!fields.length || fields.length > MAX_COLUMNS) throw new Error(`Parquet files must contain 1–${MAX_COLUMNS} columns.`);
  if (fields.some((field) => field.children?.length)) throw new Error("Nested Parquet columns are not supported yet.");
  const uncompressedBytes = metadata.row_groups.reduce((total, group) => total + group.columns.reduce((groupTotal, column) => {
    const size = Number(column.meta_data?.total_uncompressed_size ?? 0);
    return Number.isSafeInteger(size) && size >= 0 ? groupTotal + size : MAX_EXPANDED_BYTES + 1;
  }, 0), 0);
  if (!Number.isSafeInteger(uncompressedBytes) || uncompressedBytes > MAX_EXPANDED_BYTES) {
    throw new Error("This Parquet file expands beyond the 100 MB in-memory safety limit.");
  }
  const names = normalizeColumnNames(fields.map((field) => field.element.name));
  if (rowCount * names.length > 5_000_000) throw new Error("This file exceeds the 5,000,000 cell safety limit.");
  onProgress("Reading Parquet rows");
  const records = await parquetReadObjects({ file });
  if (records.length !== rowCount) throw new Error("The Parquet metadata row count did not match its data.");
  const rows = records.map((record) => makeRow(names.map((name) => record[name] as DatasetCell ?? null), names));
  onProgress("Finishing Parquet data", rows.length);
  return { names, rows };
}

export async function parseBytes(
  bytes: Uint8Array,
  descriptor: FileDescriptor,
  onProgress: ParseProgress = () => {},
): Promise<ParsedInput> {
  if (bytes.length === 0) throw new Error("The selected file is empty.");
  switch (descriptor.format) {
    case "CSV":
    case "TSV": {
      onProgress("Decoding text file");
      const decoded = decodeText(bytes);
      return parseDelimited(decoded.text, descriptor.format === "TSV" ? "\t" : undefined, decoded.encoding, onProgress);
    }
    case "JSON":
    case "NDJSON": {
      onProgress("Decoding JSON file");
      const decoded = decodeText(bytes);
      return parseJsonRecords(decoded.text, descriptor.format === "NDJSON", decoded.encoding);
    }
    case "XLSX":
    case "XLS":
      return parseSpreadsheet(bytes, descriptor.format, onProgress);
    case "Parquet":
      return parseParquet(bytes, onProgress);
    case "Pasted text": {
      const decoded = decodeText(bytes);
      return parseDelimited(decoded.text, undefined, decoded.encoding, onProgress);
    }
  }
}

export function parseRecords(records: DatasetRow[]): ParsedInput {
  if (!records.length) throw new Error("The sample dataset is empty.");
  const names = Object.keys(records[0]);
  if (records.length > MAX_ROWS) throw new Error(`This dataset exceeds the ${MAX_ROWS.toLocaleString()} row limit.`);
  return { names, rows: records.map((record) => makeRow(names.map((name) => record[name] ?? null), names)) };
}
