import { isMissing } from "@/lib/datasets/schema";
import type { CleaningAuditEntry, CleaningOperation, CleaningState, DatasetMetadata, DatasetRow } from "@/lib/datasets/types";

function valueKey(value: unknown): string {
  if (value instanceof Date) return `date:${value.getTime()}`;
  if (typeof value === "bigint") return `bigint:${value.toString()}`;
  return `${typeof value}:${String(value)}`;
}

function rowHash(row: DatasetRow, columns: string[]) {
  let first = 0x811c9dc5; let second = 0x9e3779b9;
  for (const column of columns) {
    const token = valueKey(row[column] ?? null);
    for (let index = 0; index < token.length; index += 1) {
      const code = token.charCodeAt(index);
      first = Math.imul(first ^ code, 0x01000193);
      second = Math.imul(second ^ (code + index), 0x85ebca6b);
    }
    first = Math.imul(first ^ 31, 0x01000193); second = Math.imul(second ^ 97, 0xc2b2ae35);
  }
  return `${first >>> 0}:${second >>> 0}`;
}

function sameRow(left: DatasetRow, right: DatasetRow, columns: string[]) {
  return columns.every((column) => {
    const a = left[column] ?? null; const b = right[column] ?? null;
    if (a instanceof Date || b instanceof Date) return a instanceof Date && b instanceof Date && a.getTime() === b.getTime();
    return typeof a === typeof b && a === b;
  });
}

function typedConstant(value: string, type: DatasetMetadata["columns"][number]["type"]): DatasetRow[string] {
  if (type === "Numeric") {
    const number = Number(value);
    if (!value.trim() || !Number.isFinite(number)) throw new Error("Enter a finite numeric constant for each selected numeric column.");
    return number;
  }
  if (type === "Date/time") {
    const date = new Date(value);
    if (!value.trim() || Number.isNaN(date.getTime())) throw new Error("Enter a valid date/time constant for each selected date column.");
    return date.toISOString();
  }
  if (type === "Boolean") {
    if (/^(true|yes|1)$/i.test(value.trim())) return true;
    if (/^(false|no|0)$/i.test(value.trim())) return false;
    throw new Error("Use true/false, yes/no, or 1/0 for a boolean column.");
  }
  return value;
}

function fillValue(rows: DatasetRow[], column: string, kind: CleaningOperation["kind"], constant: string | undefined, type: DatasetMetadata["columns"][number]["type"]) {
  if (kind === "fill-constant") return typedConstant(constant ?? "", type);
  const values = rows.map((row) => row[column]).filter((value) => !isMissing(value));
  if (!values.length) throw new Error(`Column “${column}” has no present values to calculate a fill value.`);
  if (kind === "fill-mean" || kind === "fill-median") {
    if (type !== "Numeric") throw new Error(`Mean and median fill require a Numeric column (“${column}”).`);
    const numbers = values.map((value) => typeof value === "number" ? value : typeof value === "bigint" ? Number(value) : typeof value === "string" ? Number(value) : NaN).filter(Number.isFinite).sort((a, b) => a - b);
    if (!numbers.length) throw new Error(`Column “${column}” has no valid numeric values.`);
    if (kind === "fill-mean") return numbers.reduce((sum, value) => sum + value, 0) / numbers.length;
    const middle = Math.floor(numbers.length / 2);
    return numbers.length % 2 ? numbers[middle] : (numbers[middle - 1] + numbers[middle]) / 2;
  }
  if (kind === "fill-mode") {
    if (!["Categorical", "Text", "Boolean"].includes(type)) throw new Error(`Mode fill requires a categorical, text, or boolean column (“${column}”).`);
    const counts = new Map<string, { value: DatasetRow[string]; count: number }>();
    for (const value of values) { const key = valueKey(value); const found = counts.get(key); if (found) found.count += 1; else counts.set(key, { value, count: 1 }); }
    return [...counts.entries()].sort(([a, left], [b, right]) => right.count - left.count || a.localeCompare(b))[0][1].value;
  }
  throw new Error("Choose a supported fill operation.");
}

export function applyCleaningOperation(
  inputRows: DatasetRow[], metadata: DatasetMetadata, operation: CleaningOperation, prior: CleaningState,
  options: { isCancelled?: () => boolean; onProgress?: (stage: string, rowsRead: number) => void } = {},
): Promise<{ rows: DatasetRow[]; metadata: DatasetMetadata; state: CleaningState; audit: CleaningAuditEntry }> {
  return applyCleaningOperationAsync(inputRows, metadata, operation, prior, options);
}

export class CleaningCancelledError extends Error {
  constructor() { super("Cleaning cancelled."); this.name = "CleaningCancelledError"; }
}

export async function previewCleaningOperation(
  rows: DatasetRow[], metadata: DatasetMetadata, operation: CleaningOperation,
  options: { isCancelled?: () => boolean; onProgress?: (stage: string, rowsRead: number) => void } = {},
) {
  const columns = operation.kind === "remove-duplicates" ? metadata.columns.map(({ name }) => name) : operation.columns;
  if (operation.kind !== "remove-duplicates" && !columns.length) throw new Error("Select at least one column for this cleaning operation.");
  const validNames = new Set(metadata.columns.map(({ name }) => name));
  if (columns.some((column) => !validNames.has(column))) throw new Error("A selected column is not present in the active dataset.");
  let missingBefore = 0;
  for (let i = 0; i < rows.length; i += 1) { for (const column of columns) if (isMissing(rows[i][column])) missingBefore += 1; await checkpoint(i, "Counting selected missing values", options); }
  let rowsAffected = 0;
  let missingRemoved = 0;
  let missingAfter = 0;
  if (operation.kind === "remove-duplicates") {
    const seen = new Map<string, DatasetRow[]>();
    for (let i = 0; i < rows.length; i += 1) {
      const row = rows[i]; const key = rowHash(row, columns); const bucket = seen.get(key);
      if (bucket?.some((candidate) => sameRow(row, candidate, columns))) rowsAffected += 1;
      else { if (bucket) bucket.push(row); else seen.set(key, [row]); for (const column of columns) if (isMissing(row[column])) missingAfter += 1; }
      await checkpoint(i, "Previewing duplicate removal", options);
    }
  } else if (operation.kind === "drop-missing") {
    for (let i = 0; i < rows.length; i += 1) { let missingInRow = 0; for (const column of columns) if (isMissing(rows[i][column])) missingInRow += 1; if (missingInRow) { rowsAffected += 1; missingRemoved += missingInRow; } await checkpoint(i, "Previewing missing-row removal", options); }
  } else if (operation.kind.startsWith("fill-")) {
    const replacements = new Map(columns.map((column) => [column, fillValue(rows, column, operation.kind, operation.constant, metadata.columns.find(({ name }) => name === column)!.type)] as const));
    for (let i = 0; i < rows.length; i += 1) { for (const column of columns) if (isMissing(rows[i][column]) && replacements.has(column)) rowsAffected += 1; await checkpoint(i, "Previewing missing-value fills", options); }
  }
  if (operation.kind === "fill-mean" || operation.kind === "fill-median" || operation.kind === "fill-mode" || operation.kind === "fill-constant") missingAfter = 0;
  if (operation.kind === "drop-missing") missingAfter = missingBefore - missingRemoved;
  if (operation.kind === "exclude-columns") missingAfter = missingBefore;
  return { rowsAffected: operation.kind === "exclude-columns" ? 0 : rowsAffected, rowsBefore: rows.length, rowsAfter: operation.kind === "remove-duplicates" || operation.kind === "drop-missing" ? rows.length - rowsAffected : rows.length, missingBefore, missingAfter, columns };
}

async function checkpoint(index: number, stage: string, options: { isCancelled?: () => boolean; onProgress?: (stage: string, rowsRead: number) => void }) {
  if (index % 8192 !== 0) return;
  if (options.isCancelled?.()) throw new CleaningCancelledError();
  options.onProgress?.(stage, index);
  await new Promise<void>((resolve) => setTimeout(resolve, 0));
  if (options.isCancelled?.()) throw new CleaningCancelledError();
}

async function applyCleaningOperationAsync(
  inputRows: DatasetRow[], metadata: DatasetMetadata, operation: CleaningOperation, prior: CleaningState,
  options: { isCancelled?: () => boolean; onProgress?: (stage: string, rowsRead: number) => void },
): Promise<{ rows: DatasetRow[]; metadata: DatasetMetadata; state: CleaningState; audit: CleaningAuditEntry }> {
  const columns = operation.kind === "remove-duplicates" ? metadata.columns.map(({ name }) => name) : operation.columns;
  if (operation.kind !== "remove-duplicates" && !columns.length) throw new Error("Select at least one column for this cleaning operation.");
  const validNames = new Set(metadata.columns.map(({ name }) => name));
  if (columns.some((column) => !validNames.has(column))) throw new Error("A selected column is not present in the active dataset.");
  if (operation.kind === "exclude-columns") {
    const excluded = new Set(prior.excludedColumns);
    for (const column of columns) { if (excluded.has(column)) excluded.delete(column); else excluded.add(column); }
    const rows = inputRows;
    const audit: CleaningAuditEntry = { id: operation.id, kind: operation.kind, columns, timestamp: new Date().toISOString(), rowsAffected: 0, rowsBefore: rows.length, rowsAfter: rows.length, missingBefore: 0, missingAfter: 0 };
    const state = { active: true, rows: rows.length, excludedColumns: [...excluded], audit: [...prior.audit, audit] };
    return { rows, metadata, state, audit };
  }

  const rowsBefore = inputRows.length;
  let missingBefore = 0;
  for (let i = 0; i < inputRows.length; i += 1) { for (const column of columns) if (isMissing(inputRows[i][column])) missingBefore += 1; await checkpoint(i, "Counting selected missing values", options); }
  let rows: DatasetRow[];
  if (operation.kind === "remove-duplicates") {
    const seen = new Map<string, DatasetRow[]>();
    rows = [];
    for (let i = 0; i < inputRows.length; i += 1) {
      const row = inputRows[i]; const key = rowHash(row, columns); const bucket = seen.get(key);
      if (!bucket?.some((candidate) => sameRow(row, candidate, columns))) { if (bucket) bucket.push(row); else seen.set(key, [row]); rows.push(row); }
      await checkpoint(i, "Removing exact duplicate rows", options);
    }
  } else if (operation.kind === "drop-missing") {
    rows = [];
    for (let i = 0; i < inputRows.length; i += 1) { const row = inputRows[i]; if (!columns.some((column) => isMissing(row[column]))) rows.push(row); await checkpoint(i, "Dropping rows with selected missing values", options); }
  } else {
    const replacements = new Map(columns.map((column) => {
      const schema = metadata.columns.find(({ name }) => name === column)!;
      return [column, fillValue(inputRows, column, operation.kind, operation.constant, schema.type)] as const;
    }));
    rows = [];
    for (let i = 0; i < inputRows.length; i += 1) {
      const row = inputRows[i];
      let changed = false;
      for (const column of columns) if (isMissing(row[column])) { changed = true; break; }
      if (!changed) rows.push(row);
      else { const copy = { ...row }; for (const column of columns) if (isMissing(row[column])) copy[column] = replacements.get(column) ?? null; rows.push(copy); }
      await checkpoint(i, "Filling selected missing values", options);
    }
  }
  if (rows.length === 0) throw new Error("This operation would remove every row. Adjust the selected columns or keep at least one record.");
  let missingAfter = 0;
  for (let i = 0; i < rows.length; i += 1) { for (const column of columns) if (isMissing(rows[i][column])) missingAfter += 1; await checkpoint(i, "Checking cleaned values", options); }
  const columnsWithCounts = [];
  for (const column of metadata.columns) {
    let count = 0;
    for (let i = 0; i < rows.length; i += 1) { if (isMissing(rows[i][column.name])) count += 1; await checkpoint(i, "Refreshing column missing-value counts", options); }
    columnsWithCounts.push({ ...column, missingCount: count });
  }
  const nextMetadata: DatasetMetadata = { ...metadata, rowCount: rows.length, columns: columnsWithCounts };
  const audit: CleaningAuditEntry = { id: operation.id, kind: operation.kind, columns, ...(operation.constant === undefined ? {} : { constant: operation.constant }), timestamp: new Date().toISOString(), rowsAffected: operation.kind === "remove-duplicates" || operation.kind === "drop-missing" ? rowsBefore - rows.length : missingBefore - missingAfter, rowsBefore, rowsAfter: rows.length, missingBefore, missingAfter };
  const state: CleaningState = { active: true, rows: rows.length, excludedColumns: prior.excludedColumns, audit: [...prior.audit, audit] };
  return { rows, metadata: nextMetadata, state, audit };
}

export function encodeCsvCell(value: unknown, protectSpreadsheetFormulas = true): string {
  let text = value === null || value === undefined ? "" : value instanceof Date ? value.toISOString() : typeof value === "bigint" ? value.toString() : String(value);
  if (protectSpreadsheetFormulas && typeof value === "string" && /^[\s\u0000-\u001f\u007f-\u009f]*[=+\-@]/.test(text)) text = `'${text}`;
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

function encodeColumnCell(value: unknown, column: string, numericColumns: ReadonlySet<string>, protectSpreadsheetFormulas: boolean) {
  if (numericColumns.has(column) && typeof value === "string" && value.trim() && Number.isFinite(Number(value))) return encodeCsvCell(value, false);
  return encodeCsvCell(value, protectSpreadsheetFormulas);
}

export function serializeCsv(rows: DatasetRow[], columns: string[], protectSpreadsheetFormulas = true, numericColumns: ReadonlySet<string> = new Set()): string {
  return [columns.map((column) => encodeCsvCell(column, protectSpreadsheetFormulas)).join(","), ...rows.map((row) => columns.map((column) => encodeColumnCell(row[column], column, numericColumns, protectSpreadsheetFormulas)).join(","))].join("\r\n");
}

export async function createCsvBlob(
  rows: DatasetRow[], columns: string[], options: { isCancelled?: () => boolean; onProgress?: (rowsRead: number) => void; numericColumns?: ReadonlySet<string> } = {},
) {
  const chunks: string[] = [columns.map((column) => encodeCsvCell(column)).join(",") + "\r\n"];
  const numericColumns = options.numericColumns ?? new Set<string>();
  let batch = "";
  for (let i = 0; i < rows.length; i += 1) {
    batch += columns.map((column) => encodeColumnCell(rows[i][column], column, numericColumns, true)).join(",") + "\r\n";
    if (batch.length >= 256 * 1024) { chunks.push(batch); batch = ""; }
    if (i % 8192 === 0) {
      if (options.isCancelled?.()) throw new CleaningCancelledError();
      options.onProgress?.(i);
      await new Promise<void>((resolve) => setTimeout(resolve, 0));
      if (options.isCancelled?.()) throw new CleaningCancelledError();
    }
  }
  if (batch) chunks.push(batch);
  if (options.isCancelled?.()) throw new CleaningCancelledError();
  return new Blob(chunks, { type: "text/csv;charset=utf-8" });
}
