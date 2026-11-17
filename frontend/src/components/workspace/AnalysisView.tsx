"use client";

import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { Activity, ArrowRight, BarChart3, CalendarDays, CheckCircle2, CircleHelp, Database, Hash, Play, ShieldAlert, Sparkles, TriangleAlert, WandSparkles } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { AnalysisUIState } from "@/lib/datasets/analysis-state";
import type { AnalysisFinding, ChartRecommendation, DatasetAnalysis, DatasetMetadata } from "@/lib/datasets/types";
import OperationProgress from "@/components/workspace/OperationProgress";
import AnimatedValue from "@/components/workspace/AnimatedValue";

const numberFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const percentFormat = (value: number) => `${value.toFixed(1)}%`;
const tabs = [
  { id: "overview", label: "Overview" },
  { id: "quality", label: "Data Quality" },
  { id: "distributions", label: "Distributions" },
  { id: "insights", label: "Insights" },
] as const;
type AnalysisTab = typeof tabs[number]["id"];
const animatedQualityIndicators = new WeakSet<DatasetAnalysis>();

function Metric({ analysis, id, label, value, suffix = "", decimals = 0, caption, icon: Icon }: { analysis: DatasetAnalysis; id: string; label: string; value: number; suffix?: string; decimals?: number; caption: string; icon: LucideIcon }) {
  return <article className="analysis-metric"><span className="analysis-metric-icon"><Icon size={17} /></span><span className="analysis-metric-label">{label}</span><AnimatedValue analysis={analysis} id={`overview-${id}`} value={value} suffix={suffix} decimals={decimals} /><small>{caption}</small></article>;
}

function investigationFor(finding: AnalysisFinding): string {
  if (finding.id.startsWith("missing")) return "Compare the affected rows with the source process and confirm whether blank values are expected for this field.";
  if (finding.id.startsWith("duplicate")) return "Check the columns that define a unique record in your workflow before deciding whether these rows need attention.";
  if (finding.id.startsWith("invalid")) return "Review the affected source values and confirm that the selected column type matches the source format.";
  if (finding.id.startsWith("outliers")) return "Inspect the flagged observations in context. The IQR rule highlights unusual values; it does not determine whether a value is erroneous.";
  if (finding.id.startsWith("correlation")) return "Compare the variables across relevant time periods or groups before interpreting the association. This calculation does not establish a cause.";
  if (finding.id.startsWith("correlation-column-cap")) return "Review the column coverage note and consider narrowing the dataset or selected variables if another pair needs inspection.";
  return "Use the evidence shown here to decide what source detail would clarify this pattern.";
}

function FindingCard({ finding, reduceMotion }: { finding: AnalysisFinding; reduceMotion: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const Icon = finding.severity === "high concern" ? ShieldAlert : finding.severity === "warning" ? TriangleAlert : CircleHelp;
  const panelId = `finding-details-${finding.id.replace(/[^a-zA-Z0-9_-]/g, "-")}`;
  return (
    <article className={`finding-card severity-${finding.severity.replace(" ", "-")}`}>
      <div className="finding-icon"><Icon size={17} /></div>
      <div className="finding-content">
        <div className="finding-title-row"><h3>{finding.title}</h3><span>{finding.severity}</span></div>
        <p>{finding.explanation}</p>
        {!!finding.evidence.length && <dl className="finding-evidence">{finding.evidence.map((item) => <div key={item.label}><dt>{item.label}</dt><dd>{typeof item.value === "number" ? numberFormat.format(item.value) : item.value}</dd></div>)}</dl>}
        {!!finding.columns.length && <div className="finding-columns" aria-label="Relevant columns">{finding.columns.map((name) => <code key={name}>{name}</code>)}</div>}
        <button type="button" className="finding-expand" aria-expanded={expanded} aria-controls={expanded ? panelId : undefined} onClick={() => setExpanded((open) => !open)}>{expanded ? "Hide explanation" : "What this means"}<span aria-hidden="true">{expanded ? "−" : "+"}</span></button>
        <AnimatePresence initial={false}>
          {expanded && <motion.div id={panelId} className="finding-explanation" initial={reduceMotion ? false : { opacity: 0, height: 0, y: -4 }} animate={{ opacity: 1, height: "auto", y: 0 }} exit={reduceMotion ? undefined : { opacity: 0, height: 0, y: -4 }} transition={{ duration: reduceMotion ? 0 : 0.22 }}>
            {finding.method && <p><strong>Calculation:</strong> {finding.method}</p>}
            <p><strong>How to interpret it:</strong> {investigationFor(finding)}</p>
          </motion.div>}
        </AnimatePresence>
      </div>
    </article>
  );
}

function FindingList({ findings, reduceMotion, emptyMessage }: { findings: AnalysisFinding[]; reduceMotion: boolean; emptyMessage: string }) {
  return findings.length ? <div className="finding-list">{findings.map((item) => <FindingCard key={item.id} finding={item} reduceMotion={reduceMotion} />)}</div> : <div className="workspace-card no-findings"><CheckCircle2 size={19} /><div><strong>No flagged findings from current rules</strong><p>{emptyMessage}</p></div></div>;
}

function ColumnSummary({ analysis }: { analysis: DatasetAnalysis }) {
  return (
    <section className="workspace-card analysis-card" aria-labelledby="column-profile-title">
      <div className="workspace-card-heading"><div><h2 id="column-profile-title"><Database size={16} /> Column profiles</h2><p>Statistics use the full dataset and current column types.</p></div><span className="small-count">{analysis.columns.length} columns</span></div>
      <div className="column-profile-list">
        {analysis.columns.map((column) => <article className="column-profile" key={column.name}>
          <div className="column-profile-header"><div><code>{column.name}</code><span className={`column-type-pill type-${column.kind}`}>{column.kind === "numeric" ? "Numeric" : column.kind === "date" ? "Date/time" : column.kind === "categorical" ? "Categorical" : "Text / ID"}</span></div><span>{column.validCount.toLocaleString()} valid</span></div>
          <div className="column-profile-metrics">
            {column.kind === "numeric" && <>
              <div><span>Mean</span><strong>{column.mean === null ? "—" : numberFormat.format(column.mean)}</strong></div><div><span>Median</span><strong>{column.median === null ? "—" : numberFormat.format(column.median)}</strong></div>
              <div><span>Min – max</span><strong>{column.min === null ? "—" : `${numberFormat.format(column.min)} – ${numberFormat.format(column.max!)}`}</strong></div><div><span>Std. dev. (population)</span><strong>{column.standardDeviation === null ? "—" : numberFormat.format(column.standardDeviation)}</strong></div>
              <div><span>Q1 – Q3</span><strong>{column.q1 === null ? "—" : `${numberFormat.format(column.q1)} – ${numberFormat.format(column.q3!)}`}</strong></div><div><span>IQR / outliers</span><strong>{column.iqr === null ? "—" : `${numberFormat.format(column.iqr)} / ${column.outlierCount.toLocaleString()}`}</strong></div>
              <div><span>Missing / invalid</span><strong>{column.missingCount.toLocaleString()} / {column.invalidCount.toLocaleString()}</strong></div>
            </>}
            {column.kind === "categorical" && <><div><span>Unique values</span><strong>{column.uniqueCount.toLocaleString()}</strong></div><div><span>Missing</span><strong>{column.missingCount.toLocaleString()} ({percentFormat(column.missingPercent)})</strong></div><div className="category-frequency"><span>Most frequent values</span><strong>{column.topValues.slice(0, 5).map((item) => `${item.value} (${item.count.toLocaleString()}, ${percentFormat(item.percent)})`).join(" · ") || "No values"}</strong></div></>}
            {column.kind === "text" && <><div><span>Distinct values</span><strong>{column.uniqueCount.toLocaleString()}</strong></div><div><span>Missing</span><strong>{column.missingCount.toLocaleString()} ({percentFormat(column.missingPercent)})</strong></div><div className="category-frequency"><span>Most frequent values</span><strong>{column.topValues.slice(0, 3).map((item) => `${item.value} (${item.count.toLocaleString()})`).join(" · ") || "No values"}</strong></div></>}
            {column.kind === "date" && <><div><span>Valid dates</span><strong>{column.validCount.toLocaleString()}</strong></div><div><span>Missing / invalid</span><strong>{column.missingCount.toLocaleString()} / {column.invalidCount.toLocaleString()}</strong></div><div><span>Earliest</span><strong>{column.earliest ? new Date(column.earliest).toLocaleDateString() : "—"}</strong></div><div><span>Latest</span><strong>{column.latest ? new Date(column.latest).toLocaleDateString() : "—"}</strong></div></>}
          </div>
        </article>)}
      </div>
    </section>
  );
}

function CorrelationSummary({ analysis }: { analysis: DatasetAnalysis }) {
  const positive = analysis.correlations.filter((pair) => pair.coefficient > 0).slice(0, 3);
  const negative = analysis.correlations.filter((pair) => pair.coefficient < 0).slice(0, 3);
  return <section className="workspace-card analysis-card" aria-labelledby="correlation-title">
    <div className="workspace-card-heading"><div><h2 id="correlation-title"><Activity size={16} /> Numeric correlations</h2><p>Pearson r uses pairwise non-missing values. Association is not causation.</p></div><span className="small-count">{analysis.correlations.length} pairs</span></div>
    {analysis.correlations.length ? <div className="correlation-columns">{[{ title: "Strongest positive", list: positive }, { title: "Strongest negative", list: negative }].map(({ title, list }) => <div className="correlation-list" key={title}><h3>{title}</h3>{list.length ? list.map((pair) => <div className="correlation-item" key={`${pair.left}:${pair.right}`}><div><strong>{pair.left} <span>↔</span> {pair.right}</strong><small>{pair.sampleSize.toLocaleString()} pairwise rows{pair.sampled ? " · systematic row sample" : " · full data"}</small></div><b>{pair.coefficient.toFixed(2)}</b></div>) : <p className="muted-note">No qualifying pairs.</p>}</div>)}</div> : <p className="muted-note">No non-constant numeric pairs with at least three valid observations were found.</p>}
    {analysis.correlationCoverage.totalNumericColumns > analysis.correlationCoverage.analyzedNumericColumns && <p className="analysis-caveat">Correlations cover the {analysis.correlationCoverage.analyzedNumericColumns} numeric columns with the most valid values (of {analysis.correlationCoverage.totalNumericColumns}).</p>}
    {analysis.correlationCoverage.sampled && <p className="analysis-caveat">Correlation values use every {analysis.correlationCoverage.rowStep}th source row; each pair excludes rows missing either value.</p>}
  </section>;
}

function Recommendations({ items, onOpen }: { items: ChartRecommendation[]; onOpen: (recommendation: ChartRecommendation) => void }) {
  return <section className="workspace-card analysis-card recommendation-card" aria-labelledby="recommendations-title"><div className="workspace-card-heading"><div><h2 id="recommendations-title"><BarChart3 size={16} /> Suggested charts</h2><p>Only combinations supported by the detected columns appear here.</p></div></div>
    {items.length ? <div className="recommendation-list">{items.map((item) => <article key={item.id}><span className="recommendation-icon"><Sparkles size={16} /></span><div><strong>{item.title}</strong><p>{item.description}</p></div><button type="button" className="text-button" onClick={() => onOpen(item)}>Open chart <ArrowRight size={14} /></button></article>)}</div> : <p className="muted-note">No supported chart combinations were found for the detected types.</p>}
  </section>;
}

function QualityPanel({ analysis, reduceMotion }: { analysis: DatasetAnalysis; reduceMotion: boolean }) {
  const qualityFindings = analysis.findings.filter((item) => ["dataset-missing", "duplicate-rows"].includes(item.id) || item.id.startsWith("missing:") || item.id.startsWith("invalid:") || item.id.startsWith("outliers:"));
  const nonMissing = analysis.totalRows * analysis.totalColumns - analysis.totalMissing;
  const interpretedValid = Math.max(0, nonMissing - analysis.invalidValueCount);
  const validity = nonMissing ? interpretedValid / nonMissing * 100 : 100;
  const [animateCompleteness] = useState(() => !reduceMotion && !animatedQualityIndicators.has(analysis));
  useEffect(() => { animatedQualityIndicators.add(analysis); }, [analysis]);
  return <div className="quality-tab-content">
    <section className="workspace-card quality-meter-card" aria-labelledby="quality-completeness-title">
      <div className="quality-meter-heading"><div><span className="quality-meter-icon"><CheckCircle2 size={18} /></span><div><h3 id="quality-completeness-title">Completeness</h3><p>Share of dataset cells that contain a value.</p></div></div><strong>{percentFormat(analysis.completenessPercent)}</strong></div>
      <div className="quality-meter-track" role="progressbar" aria-label="Dataset completeness" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Number(analysis.completenessPercent.toFixed(1))}><motion.span initial={animateCompleteness ? { scaleX: 0 } : false} animate={{ scaleX: analysis.completenessPercent / 100 }} transition={{ duration: reduceMotion || !animateCompleteness ? 0 : 0.7, ease: "easeOut" }} style={{ transformOrigin: "left" }} /></div>
      <p className="quality-meter-method">Calculated as non-missing cells ÷ total cells ({(analysis.totalRows * analysis.totalColumns - analysis.totalMissing).toLocaleString()} ÷ {(analysis.totalRows * analysis.totalColumns).toLocaleString()}). This is a completeness measure, not a combined quality score.</p>
    </section>
    <section className="quality-indicator-grid" aria-label="Separate quality indicators">
      <article className="workspace-card quality-indicator"><span>Exact duplicate rate</span><strong>{percentFormat(analysis.duplicatePercent)}</strong><small>{analysis.duplicateRows.toLocaleString()} duplicate rows of {analysis.totalRows.toLocaleString()}</small></article>
      <article className="workspace-card quality-indicator"><span>Valid typed values</span><strong>{percentFormat(validity)}</strong><small>{interpretedValid.toLocaleString()} of {nonMissing.toLocaleString()} non-missing cells match detected types where validation is available</small></article>
      <article className="workspace-card quality-indicator"><span>Invalid numeric / date values</span><strong>{analysis.invalidValueCount.toLocaleString()}</strong><small>Non-missing cells that failed their selected numeric or date interpretation</small></article>
      <article className="workspace-card quality-indicator"><span>Potential outlier flags</span><strong>{analysis.totalOutliers.toLocaleString()}</strong><small>Numeric values outside the 1.5 × IQR fences</small></article>
    </section>
    <p className="quality-meter-method validity-explanation">Numeric and date/time values are checked for type mismatches. Other non-missing text/category values are counted as present, not semantically validated.</p>
    <section className="quality-column-list workspace-card" aria-labelledby="quality-columns-title"><div className="workspace-card-heading"><div><h3 id="quality-columns-title"><Database size={16} /> Column checks</h3><p>Missing values and detectable type mismatches by field.</p></div></div>
      <div className="quality-columns">{analysis.columns.map((column) => <div className="quality-column-row" key={column.name}><code>{column.name}</code><span>{column.missingCount.toLocaleString()} missing · {column.invalidCount.toLocaleString()} invalid</span><b>{percentFormat(column.missingPercent)} missing</b></div>)}</div>
    </section>
    <section className="analysis-findings" aria-labelledby="quality-warnings-title"><div className="section-subheading"><div><span className="eyebrow eyebrow-blue">EVIDENCE</span><h2 id="quality-warnings-title">Quality warnings</h2></div><span>{qualityFindings.length} items</span></div><FindingList findings={qualityFindings} reduceMotion={reduceMotion} emptyMessage="Missingness, duplicate rows, detectable type mismatches, and IQR outliers were checked." /></section>
  </div>;
}

export default function AnalysisView({
  metadata, state, onRun, onCancel, onOpenChart,
  onOpenCleaning,
}: {
  metadata: DatasetMetadata;
  state: AnalysisUIState;
  onRun: () => void;
  onCancel: () => void;
  onOpenChart: (recommendation: ChartRecommendation) => void;
  onOpenCleaning: () => void;
}) {
  const analysis = state.analysis;
  const [activeTab, setActiveTab] = useState<AnalysisTab>("overview");
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const reduceMotion = Boolean(useReducedMotion());

  const selectTab = (tab: AnalysisTab) => setActiveTab(tab);
  const handleTabKeyDown = (event: React.KeyboardEvent<HTMLButtonElement>, index: number) => {
    let target: number | null = null;
    if (event.key === "ArrowRight") target = (index + 1) % tabs.length;
    if (event.key === "ArrowLeft") target = (index - 1 + tabs.length) % tabs.length;
    if (event.key === "Home") target = 0;
    if (event.key === "End") target = tabs.length - 1;
    if (target === null) return;
    event.preventDefault();
    tabRefs.current[target]?.focus();
    selectTab(tabs[target].id);
  };

  return <main className="workspace-view" aria-labelledby="analysis-view-title">
    <div className="workspace-view-heading"><div><span className="eyebrow eyebrow-blue">FULL DATASET PROFILE</span><h2 id="analysis-view-title">Analyze your data</h2><p>Evidence-backed summaries for <strong>{metadata.filename}</strong>.</p></div>{analysis && state.status !== "running" && <div className="workspace-heading-actions"><button type="button" className="button button-secondary" onClick={onOpenCleaning}>Clean data <ArrowRight size={14} /></button><button type="button" className="button button-primary" onClick={onRun}><Play size={15} /> Run analysis again</button></div>}</div>
    {state.status === "running" && <OperationProgress stage={state.stage} rowsRead={state.rowsRead} onCancel={onCancel} cancelLabel="Cancel analysis" />}
    {state.status === "error" && <p className="analysis-error" role="alert">{state.message}</p>}
    {!analysis && state.status !== "running" && <motion.section className="workspace-card analysis-ready-panel" aria-labelledby="analysis-ready-title" initial={reduceMotion ? false : { opacity: 0, y: 7 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: reduceMotion ? 0 : .24 }}>
      <div className="analysis-ready-copy"><span className="analysis-ready-icon"><WandSparkles size={20} /></span><div><span className="eyebrow eyebrow-blue">READY TO EXPLORE</span><h3 id="analysis-ready-title">Profile {metadata.rowCount.toLocaleString()} rows across {metadata.columnCount} columns</h3><p>AutoAnalyst will calculate descriptive statistics, missingness, duplicates, potential outliers, supported correlations, and evidence-backed findings using the active column types. Your source values remain unchanged.</p><div className="analysis-ready-tags"><span><Database size={14} /> {metadata.filename}</span><span><ShieldAlert size={14} /> Processed in this tab</span></div><div className="analysis-ready-actions"><button type="button" className="button button-primary" onClick={onRun}><Play size={15} /> Run analysis</button><button type="button" className="button button-secondary" onClick={onOpenCleaning}>Clean data <ArrowRight size={14} /></button></div></div></div>
      <div className="analysis-ready-list" aria-label="Analysis categories"><strong>What we’ll review</strong>{[{ icon: Database, label: "Dataset overview", detail: "Rows, columns, completeness" }, { icon: Activity, label: "Column profiles", detail: "Distributions and type checks" }, { icon: TriangleAlert, label: "Data quality", detail: "Missing values, duplicates, outliers" }, { icon: BarChart3, label: "Relationships", detail: "Eligible numeric correlations" }].map(({ icon: Icon, label, detail }) => <div key={label}><span><Icon size={15} /></span><p><strong>{label}</strong><small>{detail}</small></p><CheckCircle2 size={15} /></div>)}</div>
    </motion.section>}
    {analysis && <>
      <div className="analysis-tabs" role="tablist" aria-label="Analysis results">
        {tabs.map((tab, index) => <button key={tab.id} ref={(node) => { tabRefs.current[index] = node; }} id={`analysis-tab-${tab.id}`} type="button" role="tab" aria-selected={activeTab === tab.id} aria-controls="analysis-results-panel" tabIndex={activeTab === tab.id ? 0 : -1} className={activeTab === tab.id ? "active" : ""} onClick={() => selectTab(tab.id)} onKeyDown={(event) => handleTabKeyDown(event, index)}>{tab.label}</button>)}
      </div>
      <AnimatePresence mode="wait" initial={false}>
        <motion.section key={activeTab} id="analysis-results-panel" className="analysis-tab-panel" role="tabpanel" aria-labelledby={`analysis-tab-${activeTab}`} tabIndex={0} initial={reduceMotion ? false : { opacity: 0, y: 7 }} animate={{ opacity: 1, y: 0 }} exit={reduceMotion ? undefined : { opacity: 0, y: -4 }} transition={{ duration: reduceMotion ? 0 : 0.24, ease: "easeOut" }}>
          {activeTab === "overview" && <>
            <section className="analysis-metric-grid" aria-label="Dataset overview">
              <Metric analysis={analysis} id="records" label="Records" value={analysis.totalRows} caption="Full dataset" icon={Database} />
              <Metric analysis={analysis} id="columns" label="Columns" value={analysis.totalColumns} caption="Current schema" icon={Hash} />
              <Metric analysis={analysis} id="missing" label="Missing values" value={analysis.missingPercent} suffix="%" decimals={1} caption={`${analysis.totalMissing.toLocaleString()} of ${(analysis.totalRows * analysis.totalColumns).toLocaleString()} cells`} icon={TriangleAlert} />
              <Metric analysis={analysis} id="complete-rows" label="Complete rows" value={analysis.completeRows} caption={`${percentFormat(analysis.totalRows ? analysis.completeRows / analysis.totalRows * 100 : 0)} of records`} icon={CheckCircle2} />
              <Metric analysis={analysis} id="duplicates" label="Duplicate rows" value={analysis.duplicateRows} caption={`${percentFormat(analysis.duplicatePercent)} exact duplicates`} icon={CircleHelp} />
            </section>
            <section className="workspace-card overview-quality"><div><span className="health-summary-icon"><Activity size={17} /></span><div><h3>Data quality at a glance</h3><p>Completeness and other checks remain separate measures; no combined score is calculated.</p></div></div><div className="overview-quality-values"><span><b>{percentFormat(analysis.completenessPercent)}</b> complete</span><span><b>{analysis.findings.length}</b> evidence-backed findings</span><span><b>{analysis.correlations.length}</b> qualifying correlations</span></div><button type="button" className="text-button" onClick={() => selectTab("quality")}>Review data quality <ArrowRight size={14} /></button></section>
          </>}
          {activeTab === "quality" && <QualityPanel analysis={analysis} reduceMotion={reduceMotion} />}
          {activeTab === "distributions" && <div className="analysis-detail-grid"><ColumnSummary analysis={analysis} /><CorrelationSummary analysis={analysis} /></div>}
          {activeTab === "insights" && <div className="insights-tab-content"><section className="analysis-findings" aria-labelledby="findings-title"><div className="section-subheading"><div><span className="eyebrow eyebrow-blue">RULE-BASED OBSERVATIONS</span><h2 id="findings-title">Findings</h2></div><span>{analysis.findings.length} prioritized</span></div><FindingList findings={analysis.findings} reduceMotion={reduceMotion} emptyMessage="Missingness, invalid numeric/date values, duplicates, outliers, and qualifying correlations were checked." /></section><Recommendations items={analysis.recommendations} onOpen={onOpenChart} /><details className="workspace-card methods-details"><summary><CalendarDays size={15} /> Statistical methods and assumptions</summary><ul><li>Mean and population standard deviation use valid numeric values only.</li><li>Quartiles use linear interpolation at positions (n − 1) × p. Potential outliers are values outside Q1/Q3 ± 1.5 × IQR.</li><li>Exact duplicate rows match across all original cells. Missing tokens follow the current schema rules.</li><li>Pearson correlations use pairwise valid values, omit constant pairs and pairs with fewer than three observations, and make row sampling or column caps visible.</li><li>Findings describe patterns in this dataset; correlations do not imply cause or business impact.</li></ul></details></div>}
        </motion.section>
      </AnimatePresence>
    </>}
  </main>;
}
