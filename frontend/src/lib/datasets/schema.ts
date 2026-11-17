import { MAX_CELLS, MAX_COLUMNS, MAX_EXPANDED_BYTES, MAX_ROWS } from "@/lib/datasets/types";
import type { ColumnType, DatasetCell, DatasetColumn, DatasetMetadata, DatasetRow, ParsedInput } from "@/lib/datasets/types";

const missingTokens = new Set(["", "na", "n/a", "null", "undefined", "-"]);
const datePattern = /^\d{4}-\d{2}-\d{2}(?:[tT ][\d:.+-]+Z?)?$/;
const numericPattern = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i;

export function isMissing(value: unknown): boolean {
  if (value === null || value === undefined) return true;
  return typeof value === "string" && missingTokens.has(value.trim().toLowerCase());
}

function cellSize(value: DatasetCell): number {
  if (value instanceof Date) return 24;
  return typeof value === "string" ? value.length * 2 : 8;
}

function looksLikeDate(value: DatasetCell): boolean {
  if (value instanceof Date) return !Number.isNaN(value.getTime());
  if (typeof value !== "string" || !datePattern.test(value.trim())) return false;
  return !Number.isNaN(Date.parse(value));
}

function looksNumeric(value: DatasetCell): boolean {
  return typeof value === "bigint"
    || typeof value === "number" && Number.isFinite(value)
    || typeof value === "string" && numericPattern.test(value.trim()) && Number.isFinite(Number(value));
}

function looksBoolean(value: DatasetCell): boolean {
  return typeof value === "boolean" || typeof value === "string" && /^(true|false|yes|no)$/i.test(value.trim());
}

export function inferColumnType(name: string, values: DatasetCell[]): ColumnType {
  const present = values.filter((value) => !isMissing(value));
  if (present.length === 0) return "Text";
  const idName = /(^|[_\s-])(id|key|uuid|identifier)([_\s-]|$)/i.test(name) || /id$/i.test(name);
  if (present.every(looksLikeDate)) return "Date/time";
  const uniqueRatio = new Set(present.map((value) => value instanceof Date ? value.toISOString() : String(value))).size / present.length;
  if (idName || (present.length >= 12 && uniqueRatio >= 0.98 && present.every((value) => typeof value === "string"))) return "ID-like";
  if (present.every(looksBoolean)) return "Boolean";
  if (present.every(looksNumeric)) return "Numeric";
  const uniqueCount = new Set(present.map(String)).size;
  if (uniqueCount <= 50 && uniqueCount / present.length <= 0.25) return "Categorical";
  return "Text";
}

export function normalizeColumnNames(rawNames: unknown[]): string[] {
  if (rawNames.length === 0 || rawNames.length > MAX_COLUMNS) {
    throw new Error(`Datasets must have between 1 and ${MAX_COLUMNS.toLocaleString()} columns.`);
  }
  const used = new Set<string>();
  return rawNames.map((raw, index) => {
    const original = typeof raw === "string" ? raw.trim() : raw === null || raw === undefined ? "" : String(raw).trim();
    const base = original || `Column ${index + 1}`;
    let unique = base;
    let suffix = 2;
    while (used.has(unique.toLowerCase())) unique = `${base}_${suffix++}`;
    used.add(unique.toLowerCase());
    return unique;
  });
}

export function buildDataset(
  input: ParsedInput,
  details: Pick<DatasetMetadata, "filename" | "format" | "fileSizeBytes">,
): { metadata: DatasetMetadata; rows: DatasetRow[] } {
  const columns = normalizeColumnNames(input.names);
  if (input.rows.length === 0) throw new Error("This dataset has headers but no useful data rows.");
  if (input.rows.length > MAX_ROWS) throw new Error(`This dataset exceeds the ${MAX_ROWS.toLocaleString()} row limit.`);
  if (input.rows.length * columns.length > MAX_CELLS) {
    throw new Error(`This dataset exceeds the ${MAX_CELLS.toLocaleString()} cell safety limit.`);
  }

  let expandedBytes = 0;
  const namesAlreadyNormalized = columns.every((column, index) => column === input.names[index]);
  const normalizedRows = namesAlreadyNormalized ? input.rows : input.rows.map((row) => {
    const normalized = Object.create(null) as DatasetRow;
    columns.forEach((column, index) => {
      normalized[column] = row[input.names[index]] ?? null;
    });
    return normalized;
  });
  normalizedRows.forEach((row, rowIndex) => {
    columns.forEach((column) => {
      const value = Object.hasOwn(row, column) ? row[column] : null;
      if (value !== null && typeof value === "object" && !(value instanceof Date)) {
        throw new Error(`Nested or complex values are not supported (row ${rowIndex + 1}, column “${column}”).`);
      }
      if (typeof value === "number" && !Number.isFinite(value)) {
        throw new Error(`A non-finite number was found in row ${rowIndex + 1}, column “${column}”.`);
      }
      expandedBytes += cellSize(value as DatasetCell);
      if (expandedBytes > MAX_EXPANDED_BYTES) {
        throw new Error("The expanded dataset exceeds the 100 MB in-memory safety limit.");
      }
      row[column] = value as DatasetCell;
    });
  });

  const inferredColumns: DatasetColumn[] = columns.map((name) => {
    const values = normalizedRows.map((row) => row[name]);
    return {
      name,
      type: inferColumnType(name, values),
      missingCount: values.reduce<number>((count, value) => count + (isMissing(value) ? 1 : 0), 0),
      overridden: false,
    };
  });

  return {
    rows: normalizedRows,
    metadata: {
      ...details,
      rowCount: normalizedRows.length,
      columnCount: columns.length,
      columns: inferredColumns,
      ...(input.delimiter ? { delimiter: input.delimiter } : {}),
      ...(input.encoding ? { encoding: input.encoding } : {}),
    },
  };
}

export function applyColumnTypeOverride(metadata: DatasetMetadata, name: string, type: ColumnType): DatasetMetadata {
  return {
    ...metadata,
    columns: metadata.columns.map((column) => column.name === name
      ? { ...column, type, overridden: true }
      : column),
  };
}
