import ttest2 from "@stdlib/stats-ttest2";
import normalCdf from "@stdlib/stats-base-dists-normal-cdf";
import normalQuantile from "@stdlib/stats-base-dists-normal-quantile";
import { isMissing } from "@/lib/datasets/schema";
import type { DatasetMetadata, DatasetRow } from "@/lib/datasets/types";

export type ExperimentMetricKind = "continuous" | "binary";
export type ExperimentColumnOptions = { groups: Record<string, string[]>; continuousMetrics: string[]; binaryMetrics: string[] };
export class ExperimentCancelledError extends Error { constructor() { super("Experiment cancelled."); this.name = "ExperimentCancelledError"; } }
export type ExperimentOptions = { isCancelled?: () => boolean; onProgress?: (stage: string, rowsRead: number) => void };
export type ExperimentConfig = {
  groupColumn: string;
  controlValue: string;
  treatmentValue: string;
  metricColumn: string;
  metricKind: ExperimentMetricKind;
  randomized: boolean;
};
export type ExperimentHistogramBin = { start: number; end: number; control: number; treatment: number };
export type ExperimentResult = {
  config: ExperimentConfig;
  method: "Welch's independent two-sample t-test" | "Two-proportion z-test";
  control: { n: number; excluded: number; mean?: number; standardDeviation?: number; successes?: number; rate?: number };
  treatment: { n: number; excluded: number; mean?: number; standardDeviation?: number; successes?: number; rate?: number };
  difference: number;
  relativeLift: number | null;
  statistic: number | null;
  degreesOfFreedom?: number;
  pValue: number | null;
  confidenceInterval: [number, number] | null;
  effectSize: number | null;
  effectSizeName: "Cohen's d" | "Cohen's h";
  testable: boolean;
  warning: string | null;
  verdict: string;
  histograms?: ExperimentHistogramBin[];
  histogramSample?: string;
};

function numeric(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "bigint") { const n = Number(value); return Number.isSafeInteger(n) ? n : null; }
  if (typeof value === "string" && value.trim()) { const n = Number(value.trim()); return Number.isFinite(n) ? n : null; }
  return null;
}
export function getExperimentColumns(metadata: DatasetMetadata, rows: DatasetRow[]) {
  const groups: Record<string, string[]> = {};
  for (const column of metadata.columns) {
    if (!["Categorical", "Boolean", "Text"].includes(column.type)) continue;
    const values = new Set<string>();
    for (const row of rows) {
      const value = row[column.name];
      if (!isMissing(value)) values.add(String(value));
      if (values.size > 100) break;
    }
    if (values.size >= 2 && values.size <= 100) groups[column.name] = [...values].sort((a, b) => a.localeCompare(b));
  }
  const metrics = metadata.columns.filter((column) => column.type === "Numeric" && !/(^|[_\s-])(id|key|uuid|identifier)([_\s-]|$)/i.test(column.name));
  const binaryMetrics = metrics.filter((column) => {
    let hasZero = false; let hasOne = false;
    for (const row of rows) { const value = numeric(row[column.name]); if (value === 0) hasZero = true; else if (value === 1) hasOne = true; }
    return hasZero && hasOne;
  });
  return { groups, continuousMetrics: metrics.map(({ name }) => name), binaryMetrics: binaryMetrics.map(({ name }) => name) };
}

function verdict(diff: number, low: number, high: number, pValue: number | null, randomized: boolean) {
  const context = randomized ? "In this randomized assignment" : "In this observational comparison";
  const direction = diff > 0 ? "higher" : diff < 0 ? "lower" : "the same";
  if (pValue === null) return `${context}, the observed difference is ${direction}; the available data do not support a valid significance test under the selected method.`;
  const significantByTest = pValue < 0.05;
  const intervalExcludesZero = low > 0 || high < 0;
  if (significantByTest !== intervalExcludesZero) return `${context}, the test and 95% confidence interval give different signals about whether the difference excludes zero. Treat this comparison as inconclusive and review the method assumptions${randomized ? "." : "; this association does not establish a causal effect."}`;
  if (significantByTest) return `${context}, treatment is observed ${direction} than control. The 95% confidence interval excludes zero and the two-sided p-value is below 0.05. Statistical evidence does not establish practical importance${randomized ? "." : " or a causal effect."}`;
  return `${context}, the observed difference is not statistically distinguishable from zero at the 5% significance level. This does not establish that no effect exists${randomized ? "." : ", and this comparison does not establish a causal effect."}`;
}

function wilson(successes: number, n: number, z: number): [number, number] {
  const p = successes / n;
  const z2 = z * z;
  const denominator = 1 + z2 / n;
  const center = (p + z2 / (2 * n)) / denominator;
  const half = z * Math.sqrt((p * (1 - p) / n) + (z2 / (4 * n * n))) / denominator;
  return [Math.max(0, center - half), Math.min(1, center + half)];
}

function newcombeDifference(controlSuccess: number, controlN: number, treatmentSuccess: number, treatmentN: number): [number, number] {
  const z = normalQuantile(0.975, 0, 1);
  const pc = controlSuccess / controlN;
  const pt = treatmentSuccess / treatmentN;
  const [cl, cu] = wilson(controlSuccess, controlN, z);
  const [tl, tu] = wilson(treatmentSuccess, treatmentN, z);
  const difference = pt - pc;
  const lower = difference - Math.sqrt((pt - tl) ** 2 + (cu - pc) ** 2);
  const upper = difference + Math.sqrt((tu - pt) ** 2 + (pc - cl) ** 2);
  return [lower, upper];
}

function histogram(control: number[], treatment: number[], bins = 20): ExperimentHistogramBin[] {
  let min = Infinity; let max = -Infinity;
  for (const value of control) { min = Math.min(min, value); max = Math.max(max, value); }
  for (const value of treatment) { min = Math.min(min, value); max = Math.max(max, value); }
  const width = max > min ? (max - min) / bins : 1;
  const result = Array.from({ length: bins }, (_, i) => ({ start: min + i * width, end: min + (i + 1) * width, control: 0, treatment: 0 }));
  for (const [group, values] of [["control", control], ["treatment", treatment]] as const) {
    for (const value of values) {
      const index = Math.min(bins - 1, Math.floor((value - min) / width));
      result[index][group] += 1;
    }
  }
  return result;
}

export async function runExperiment(rows: DatasetRow[], metadata: DatasetMetadata, config: ExperimentConfig, options: ExperimentOptions = {}): Promise<ExperimentResult> {
  const group = metadata.columns.find((column) => column.name === config.groupColumn);
  const metric = metadata.columns.find((column) => column.name === config.metricColumn);
  if (!group || !["Categorical", "Boolean", "Text"].includes(group.type)) throw new Error("Choose a categorical, boolean, or text group column.");
  if (!metric || metric.type !== "Numeric") throw new Error("Choose a numeric metric column.");
  if (config.controlValue === config.treatmentValue) throw new Error("Control and treatment must be different groups.");
  if (config.metricKind === "binary" && !getExperimentColumns(metadata, rows).binaryMetrics.includes(config.metricColumn)) throw new Error("Binary metrics must contain numeric 0 and 1 values.");

  const control: number[] = [];
  const treatment: number[] = [];
  let controlExcluded = 0;
  let treatmentExcluded = 0;
  for (let index = 0; index < rows.length; index += 1) {
    const row = rows[index];
    const groupValue = row[config.groupColumn];
    const label = isMissing(groupValue) ? "" : String(groupValue);
    if (label === config.controlValue || label === config.treatmentValue) {
      const raw = row[config.metricColumn];
      const exclusion = label === config.controlValue ? "control" : "treatment";
      if (isMissing(raw)) { if (exclusion === "control") controlExcluded += 1; else treatmentExcluded += 1; }
      else {
        const value = numeric(raw);
        if (value === null || (config.metricKind === "binary" && value !== 0 && value !== 1)) { if (exclusion === "control") controlExcluded += 1; else treatmentExcluded += 1; }
        else (exclusion === "control" ? control : treatment).push(value);
      }
    }
    if ((index + 1) % 8192 === 0 || index === rows.length - 1) {
      if (options.isCancelled?.()) throw new ExperimentCancelledError();
      options.onProgress?.("Comparing eligible group observations", index + 1);
      await new Promise<void>((resolve) => setTimeout(resolve, 0));
      if (options.isCancelled?.()) throw new ExperimentCancelledError();
    }
  }
  if (options.isCancelled?.()) throw new ExperimentCancelledError();
  if (config.metricKind === "continuous") {
    if (control.length < 2 || treatment.length < 2) throw new Error("Each group needs at least two valid metric values for a Welch test.");
    const mean = (values: number[]) => values.reduce((a, b) => a + b, 0) / values.length;
    const controlMean = mean(control); const treatmentMean = mean(treatment);
    const sampleVariance = (values: number[], average: number) => values.reduce((sum, value) => sum + (value - average) ** 2, 0) / (values.length - 1);
    const controlSd = Math.sqrt(sampleVariance(control, controlMean)); const treatmentSd = Math.sqrt(sampleVariance(treatment, treatmentMean));
    const difference = treatmentMean - controlMean;
    if (controlSd === 0 && treatmentSd === 0) {
      return { config, method: "Welch's independent two-sample t-test", control: { n: control.length, excluded: controlExcluded, mean: controlMean, standardDeviation: 0 }, treatment: { n: treatment.length, excluded: treatmentExcluded, mean: treatmentMean, standardDeviation: 0 }, difference, relativeLift: controlMean === 0 ? null : difference / controlMean * 100, statistic: null, degreesOfFreedom: undefined, pValue: null, confidenceInterval: null, effectSize: null, effectSizeName: "Cohen's d", testable: false, warning: "Both groups have zero variance, so the standard error is zero and a Welch test is undefined.", verdict: verdict(difference, -Infinity, Infinity, null, config.randomized) };
    }
    const output = ttest2(treatment, control, { variance: "unequal", alternative: "two-sided", alpha: 0.05 });
    const pooled = Math.sqrt(((control.length - 1) * controlSd ** 2 + (treatment.length - 1) * treatmentSd ** 2) / (control.length + treatment.length - 2));
    const effectSize = pooled === 0 ? null : difference / pooled;
    const warning = control.length < 10 || treatment.length < 10 ? "One or both groups have fewer than 10 valid observations; interval and p-value can be sensitive to skewness and outliers. Observations should be independent." : "Welch's test assumes independent observations; strong skew or extreme outliers can affect its mean-based result.";
    const lower = output.ci[0]; const upper = output.ci[1];
    return { config, method: "Welch's independent two-sample t-test", control: { n: control.length, excluded: controlExcluded, mean: controlMean, standardDeviation: controlSd }, treatment: { n: treatment.length, excluded: treatmentExcluded, mean: treatmentMean, standardDeviation: treatmentSd }, difference, relativeLift: controlMean === 0 ? null : difference / controlMean * 100, statistic: output.statistic, degreesOfFreedom: output.df, pValue: output.pValue, confidenceInterval: [lower, upper], effectSize, effectSizeName: "Cohen's d", testable: true, warning, verdict: verdict(difference, lower, upper, output.pValue, config.randomized), histograms: histogram(control, treatment), histogramSample: `Histogram bins count all ${control.length + treatment.length} complete observations.` };
  }

  const controlSuccess = control.filter((value) => value === 1).length;
  const treatmentSuccess = treatment.filter((value) => value === 1).length;
  if (control.length === 0 || treatment.length === 0) throw new Error("Both selected groups need valid binary metric values.");
  const controlRate = controlSuccess / control.length; const treatmentRate = treatmentSuccess / treatment.length;
  const difference = treatmentRate - controlRate;
  const interval = newcombeDifference(controlSuccess, control.length, treatmentSuccess, treatment.length);
  const pooledRate = (controlSuccess + treatmentSuccess) / (control.length + treatment.length);
  const expectedSuccessControl = control.length * pooledRate;
  const expectedFailureControl = control.length * (1 - pooledRate);
  const expectedSuccessTreatment = treatment.length * pooledRate;
  const expectedFailureTreatment = treatment.length * (1 - pooledRate);
  const approximationOkay = Math.min(expectedSuccessControl, expectedFailureControl, expectedSuccessTreatment, expectedFailureTreatment) >= 5 && control.length >= 5 && treatment.length >= 5;
  const se = Math.sqrt(pooledRate * (1 - pooledRate) * (1 / control.length + 1 / treatment.length));
  const statistic = se ? difference / se : null;
  const pValue = approximationOkay && statistic !== null ? 2 * (1 - normalCdf(Math.abs(statistic), 0, 1)) : null;
  const h = 2 * Math.asin(Math.sqrt(treatmentRate)) - 2 * Math.asin(Math.sqrt(controlRate));
  const warning = approximationOkay ? "Two-proportion z-test uses a pooled null standard error and assumes independent Bernoulli observations. The confidence interval is Newcombe's Wilson-score interval; repeated or clustered observations are not adjusted." : "Small sample or expected success/failure count below 5: the normal approximation is not reported. The Wilson-based interval is descriptive and may still be wide.";
  return { config, method: "Two-proportion z-test", control: { n: control.length, excluded: controlExcluded, successes: controlSuccess, rate: controlRate * 100 }, treatment: { n: treatment.length, excluded: treatmentExcluded, successes: treatmentSuccess, rate: treatmentRate * 100 }, difference: difference * 100, relativeLift: controlRate === 0 ? null : difference / controlRate * 100, statistic, pValue, confidenceInterval: [interval[0] * 100, interval[1] * 100], effectSize: h, effectSizeName: "Cohen's h", testable: approximationOkay, warning, verdict: verdict(difference, interval[0], interval[1], pValue, config.randomized) };
}
