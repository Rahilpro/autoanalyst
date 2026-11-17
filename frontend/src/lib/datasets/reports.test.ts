import assert from "node:assert/strict";
import test from "node:test";
import { createStandaloneHtmlReport, reportMarkdown } from "@/components/workspace/ExportView";
import { analyzeDataset } from "@/lib/datasets/analysis";
import { runExperiment } from "@/lib/datasets/experiments";
import type { CleaningState, DatasetMetadata, DatasetRow } from "@/lib/datasets/types";

test("standalone HTML report escapes untrusted names and stays self-contained", async () => {
  const hostile = '<img src=x onerror="alert(1)">';
  const rows: DatasetRow[] = [{ [hostile]: 3 }, { [hostile]: 5 }];
  const metadata: DatasetMetadata = { filename: '<script>alert("x")</script>.csv', format: "CSV", fileSizeBytes: 22, rowCount: 2, columnCount: 1, columns: [{ name: hostile, type: "Numeric", missingCount: 0, overridden: false }] };
  const analysis = await analyzeDataset(rows, metadata);
  analysis.findings = [{ id: "hostile", title: hostile, explanation: hostile, columns: [hostile], severity: "information", evidence: [{ label: hostile, value: hostile }], method: hostile }];
  const cleaning: CleaningState = { active: false, rows: 2, originalRows: 2, originalMissing: 0, excludedColumns: [], audit: [] };
  const html = createStandaloneHtmlReport(metadata, analysis, cleaning, null, { title: hostile, svg: '<svg xmlns="http://www.w3.org/2000/svg"><text>&lt;chart&gt;</text></svg>' });
  assert.match(html, /&lt;script&gt;alert/);
  assert.match(html, /&lt;img src=x onerror=&quot;alert\(1\)&quot;&gt;/);
  assert.doesNotMatch(html, /<script\b/i);
  assert.doesNotMatch(html, /<img src=x onerror=/i);
  assert.match(html, /data:image\/svg\+xml;base64,/);
  assert.doesNotMatch(html, /<script\s+src=|<link[^>]+href=|<img[^>]+src="https?:/i);
  assert.match(html, /Completeness is non-missing cells divided by all cells/);
  const markdown = reportMarkdown(metadata, analysis, cleaning, null);
  assert.match(markdown, /## Column statistics/);
  assert.match(markdown, /Evidence:/);
  assert.match(markdown, /&lt;img/);
  assert.doesNotMatch(markdown, /<img src=x onerror=/i);
});

test("HTML and Markdown reports include experiment evidence and cleaning audit details", async () => {
  const rows: DatasetRow[] = [
    { arm: "control", score: 1 }, { arm: "control", score: 2 },
    { arm: "treatment", score: 3 }, { arm: "treatment", score: 4 },
  ];
  const metadata: DatasetMetadata = { filename: "fixture.csv", format: "CSV", fileSizeBytes: 40, rowCount: 4, columnCount: 2, columns: [
    { name: "arm", type: "Categorical", missingCount: 0, overridden: false },
    { name: "score", type: "Numeric", missingCount: 0, overridden: false },
  ] };
  const analysis = await analyzeDataset(rows, metadata);
  const experiment = await runExperiment(rows, metadata, { groupColumn: "arm", controlValue: "control", treatmentValue: "treatment", metricColumn: "score", metricKind: "continuous", randomized: true });
  const cleaning: CleaningState = { active: true, rows: 4, originalRows: 4, originalMissing: 0, excludedColumns: [], audit: [{ id: "audit", kind: "fill-constant", columns: ["score"], constant: "0", timestamp: "2026-01-02T03:04:05.000Z", rowsBefore: 4, rowsAfter: 4, rowsAffected: 1, missingBefore: 1, missingAfter: 0 }] };
  const html = createStandaloneHtmlReport(metadata, analysis, cleaning, experiment, null);
  const markdown = reportMarkdown(metadata, analysis, cleaning, experiment);
  for (const report of [html, markdown]) {
    assert.match(report, /Cohen/);
    assert.match(report, /Welch/);
    assert.match(report, /control/);
    assert.match(report, /treatment/);
    assert.match(report, /replacement value|replacement 0/i);
    assert.match(report, /rows 4 → 4/);
  }
  assert.match(html, /2026/);
  assert.match(markdown, /relative lift/i);
});
