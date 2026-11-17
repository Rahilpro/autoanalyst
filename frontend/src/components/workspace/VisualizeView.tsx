"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { Activity, ArrowRight, BarChart3, ChartNoAxesCombined, LineChart as LineIcon, Play, ScatterChart as ScatterIcon } from "lucide-react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from "recharts";
import type { AnalysisUIState } from "@/lib/datasets/analysis-state";
import type { ChartAggregation, ChartConfiguration, ChartDataPoint, ChartReadyData, ChartType, DatasetAnalysis, DatasetMetadata } from "@/lib/datasets/types";
import AnimatedValue from "@/components/workspace/AnimatedValue";
import OperationProgress from "@/components/workspace/OperationProgress";

const palette = ["#2563eb", "#06b6d4", "#8b5cf6", "#0f766e", "#f59e0b", "#ec4899", "#475569", "#14b8a6", "#6366f1", "#84cc16"];
const fmt = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const chartTypes: Array<{ value: ChartType; label: string }> = [
  { value: "bar", label: "Bar" }, { value: "line", label: "Line" }, { value: "area", label: "Area" },
  { value: "histogram", label: "Histogram" }, { value: "scatter", label: "Scatter" },
];

function pivot(points: ChartDataPoint[]) {
  const map = new Map<string, Record<string, string | number>>();
  for (const point of points) {
    const x = String(point.x);
    const row = map.get(x) ?? { x };
    row[point.series ?? "value"] = point.y;
    map.set(x, row);
  }
  return [...map.values()];
}

function ChartCard({ chart, reduceMotion }: { chart: ChartReadyData; reduceMotion: boolean }) {
  const data = useMemo(() => pivot(chart.points), [chart.points]);
  const grouped = chart.series.length > 0;
  const common = <><CartesianGrid strokeDasharray="3 3" stroke="var(--line)" /><XAxis dataKey="x" tick={{ fill: "var(--muted)", fontSize: 11 }} tickLine={false} axisLine={{ stroke: "var(--line)" }} /><YAxis tick={{ fill: "var(--muted)", fontSize: 11 }} tickLine={false} axisLine={false} /><Tooltip contentStyle={{ background: "var(--surface)", borderColor: "var(--line)", borderRadius: 10, color: "var(--foreground)" }} formatter={(value) => typeof value === "number" ? fmt.format(value) : value} />{grouped && <Legend />}
    {grouped && chart.series.map((series, index) => chart.config.type === "bar" ? <Bar key={series} dataKey={series} fill={palette[index % palette.length]} radius={[4, 4, 0, 0]} isAnimationActive={!reduceMotion && chart.points.length < 500} animationDuration={620} /> : chart.config.type === "area" ? <Area key={series} dataKey={series} type="monotone" stroke={palette[index % palette.length]} fill={palette[index % palette.length]} fillOpacity={0.12} isAnimationActive={!reduceMotion && chart.points.length < 500} animationDuration={620} /> : <Line key={series} dataKey={series} type="monotone" stroke={palette[index % palette.length]} dot={false} isAnimationActive={!reduceMotion && chart.points.length < 500} animationDuration={620} />)}</>;
  let graphic;
  if (chart.config.type === "scatter") graphic = <ScatterChart accessibilityLayer><CartesianGrid strokeDasharray="3 3" stroke="var(--line)" /><XAxis type="number" dataKey="x" name={chart.config.xColumn} tick={{ fill: "var(--muted)", fontSize: 11 }} /><YAxis type="number" dataKey="y" name={chart.config.yColumn} tick={{ fill: "var(--muted)", fontSize: 11 }} /><Tooltip cursor={{ strokeDasharray: "3 3" }} contentStyle={{ background: "var(--surface)", borderColor: "var(--line)", borderRadius: 10, color: "var(--foreground)" }} /><Scatter data={chart.points} fill={palette[0]} isAnimationActive={!reduceMotion && chart.points.length < 500} animationDuration={620} /></ScatterChart>;
  else if (chart.config.type === "histogram" || chart.config.type === "bar") graphic = <BarChart accessibilityLayer data={data}>{common}{!grouped && <Bar dataKey="value" name={chart.config.type === "histogram" ? "Rows" : chart.config.aggregation === "count" ? "Rows" : chart.config.yColumn ?? "Value"} fill={palette[0]} radius={[5, 5, 0, 0]} isAnimationActive={!reduceMotion && chart.points.length < 500} animationDuration={620} />}</BarChart>;
  else if (chart.config.type === "area") graphic = <AreaChart accessibilityLayer data={data}>{common}{!grouped && <Area dataKey="value" name={chart.config.yColumn ?? "Rows"} type="monotone" stroke={palette[0]} fill={palette[0]} fillOpacity={0.15} isAnimationActive={!reduceMotion && chart.points.length < 500} animationDuration={620} />}</AreaChart>;
  else graphic = <LineChart accessibilityLayer data={data}>{common}{!grouped && <Line dataKey="value" name={chart.config.yColumn ?? "Rows"} type="monotone" stroke={palette[0]} strokeWidth={2.5} dot={false} activeDot={{ r: 4 }} isAnimationActive={!reduceMotion && chart.points.length < 500} animationDuration={620} />}</LineChart>;
  const tableRows: Array<Record<string, string | number>> = grouped ? data : chart.points.map((point) => ({ x: point.x, value: point.y }));
  return <motion.article layout data-chart-id={chart.id} className="workspace-card generated-chart-card" initial={reduceMotion ? false : { opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={reduceMotion ? undefined : { opacity: 0, y: -5 }} transition={{ duration: reduceMotion ? 0 : 0.24 }}><div className="workspace-card-heading"><div><h3><ChartNoAxesCombined size={16} /> {chart.title}</h3><p>{chart.note}</p>{chart.config.filterColumn && <span className="active-chart-filter"><Activity size={12} /> Filter: {chart.config.filterColumn} = {chart.config.filterValue}</span>}</div><span className="small-count">{chart.plottedRows.toLocaleString()} plotted</span></div><div className="chart-visual" role="group" aria-label={`${chart.title}. ${chart.note}`}><ResponsiveContainer width="100%" height="100%">{graphic}</ResponsiveContainer></div><details className="chart-data-details"><summary>Accessible chart data table</summary><div className="table-scroll" role="region" aria-label={`${chart.title} data table; scroll horizontally to see all columns`} tabIndex={0}><table><caption>{chart.title} data</caption><thead><tr><th scope="col">{chart.config.xColumn}</th>{grouped ? chart.series.map((series) => <th scope="col" key={series}>{series}</th>) : <th scope="col">{chart.config.type === "scatter" ? chart.config.yColumn : "Value"}</th>}</tr></thead><tbody>{tableRows.slice(0, 100).map((row, index) => <tr key={`${row.x}-${index}`}><th scope="row">{String(row.x)}</th>{grouped ? chart.series.map((series) => <td key={series}>{typeof row[series] === "number" ? fmt.format(row[series] as number) : "—"}</td>) : <td>{fmt.format(Number(row.value))}</td>}</tr>)}</tbody></table></div><p className="muted-note">Table displays up to 100 chart points.</p></details></motion.article>;
}

function CorrelationHeatmap({ analysis }: { analysis: DatasetAnalysis }) {
  if (!analysis.correlations.length) return <article className="workspace-card chart-suggestion-empty"><Activity size={18} /><p>No qualifying numeric correlations are available for a heatmap.</p></article>;
  const columns = [...new Set(analysis.correlations.flatMap(({ left, right }) => [left, right]))];
  return <section className="workspace-card heatmap-card"><div className="workspace-card-heading"><div><h3><Activity size={16} /> Correlation overview</h3><p>Pearson r from pairwise valid values; association does not imply causation.</p></div></div><div className="heatmap-scroll"><table className="correlation-heatmap"><caption className="sr-only">Numeric pairwise Pearson correlation coefficients</caption><thead><tr><th scope="col">Column</th>{columns.map((name) => <th scope="col" key={name}>{name}</th>)}</tr></thead><tbody>{columns.map((left) => <tr key={left}><th scope="row">{left}</th>{columns.map((right) => { const pair = analysis.correlations.find((entry) => entry.left === left && entry.right === right || entry.left === right && entry.right === left); const coefficient = left === right ? 1 : pair?.coefficient; const alpha = coefficient === undefined ? 0 : 0.12 + Math.abs(coefficient) * 0.42; const color = coefficient === undefined ? "transparent" : coefficient >= 0 ? `rgba(37,99,235,${alpha})` : `rgba(139,92,246,${alpha})`; return <td key={right} style={{ background: color }} title={pair ? `${pair.sampleSize} pairwise observations` : undefined}>{coefficient === undefined ? "—" : coefficient.toFixed(2)}</td>; })}</tr>)}</tbody></table></div></section>;
}

export default function VisualizeView({ metadata, analysisState, onGenerate, onCancel, onAnalyze, onExportCapture }: { metadata: DatasetMetadata; analysisState: AnalysisUIState; onGenerate: (config: ChartConfiguration) => void; onCancel: () => void; onAnalyze: () => void; onExportCapture: (id: string, title: string, svg: string) => void }) {
  const [type, setType] = useState<ChartType>("bar");
  const [xColumn, setXColumn] = useState(metadata.columns.find((column) => ["Categorical", "Date/time", "Text", "Boolean"].includes(column.type))?.name ?? "");
  const [yColumn, setYColumn] = useState(metadata.columns.find((column) => column.type === "Numeric")?.name ?? "");
  const [aggregation, setAggregation] = useState<ChartAggregation>("mean");
  const [groupColumn, setGroupColumn] = useState("");
  const [filterColumn, setFilterColumn] = useState("");
  const [filterValue, setFilterValue] = useState("");
  const reduceMotion = useReducedMotion();
  const captureCharts = useCallback(() => {
    const nodes = document.querySelectorAll<HTMLElement>(".generated-chart-card[data-chart-id]");
    for (const card of nodes) {
      const svg = card.querySelector("svg.recharts-surface");
      const chartId = card.dataset.chartId;
      const title = card.querySelector("h3")?.textContent?.trim();
      if (!svg || !chartId || !title) continue;
      const rect = svg.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) continue;
      const clone = svg.cloneNode(true) as SVGSVGElement;
      clone.setAttribute("xmlns", "http://www.w3.org/2000/svg"); clone.setAttribute("width", String(Math.round(rect.width))); clone.setAttribute("height", String(Math.round(rect.height)));
      const originalNodes = [svg, ...Array.from(svg.querySelectorAll<SVGElement>("*"))];
      const clonedNodes = [clone, ...Array.from(clone.querySelectorAll<SVGElement>("*"))];
      originalNodes.forEach((original, index) => {
        const target = clonedNodes[index]; if (!target) return;
        const style = getComputedStyle(original);
        for (const key of ["fill", "stroke", "stroke-width", "opacity", "font-family", "font-size", "font-weight", "text-anchor", "dominant-baseline", "color", "visibility"]) {
          const value = style.getPropertyValue(key); if (value && value !== "none" && value !== "normal") target.style.setProperty(key, value);
        }
        for (const attribute of [...target.attributes]) if (/^on/i.test(attribute.name) || ["href", "xlink:href"].includes(attribute.name.toLowerCase())) target.removeAttribute(attribute.name);
      });
      onExportCapture(chartId, title, new XMLSerializer().serializeToString(clone));
    }
  }, [onExportCapture]);
  useEffect(() => {
    captureCharts();
    const containers = document.querySelectorAll<HTMLElement>(".generated-chart-card[data-chart-id] .chart-visual");
    if (!containers.length) return;
    const observed = new WeakSet<SVGSVGElement>();
    const resizeObserver = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => captureCharts());
    const observeSurfaces = (container: HTMLElement) => {
      container.querySelectorAll<SVGSVGElement>("svg.recharts-surface").forEach((svg) => {
        if (observed.has(svg)) return;
        observed.add(svg);
        resizeObserver?.observe(svg);
      });
    };
    const mutationObserver = typeof MutationObserver === "undefined" ? null : new MutationObserver(() => {
      containers.forEach(observeSurfaces);
      captureCharts();
    });
    containers.forEach((container) => {
      resizeObserver?.observe(container);
      observeSurfaces(container);
      mutationObserver?.observe(container, { childList: true, subtree: true, attributes: true, attributeFilter: ["width", "height"] });
    });
    return () => { resizeObserver?.disconnect(); mutationObserver?.disconnect(); };
  }, [captureCharts, analysisState.charts]);
  const chartError = analysisState.chartError;
  const isRunning = analysisState.status === "running";
  const runBuilder = () => onGenerate({ type, xColumn, yColumn: type === "histogram" ? undefined : yColumn || undefined, aggregation, groupColumn: groupColumn || undefined, filterColumn: filterColumn || undefined, filterValue: filterColumn ? filterValue : undefined });
  const numeric = metadata.columns.filter((column) => column.type === "Numeric");
  const categories = metadata.columns.filter((column) => ["Categorical", "Boolean", "Text"].includes(column.type));
  if (!analysisState.analysis) return <main className="workspace-view" aria-labelledby="visualize-title">
    <div className="workspace-view-heading"><div><span className="eyebrow eyebrow-blue">INTERACTIVE DASHBOARD</span><h2 id="visualize-title">Visualize your data</h2><p>Build responsive charts from the active dataset using its detected column types.</p></div></div>
    <motion.section className="workspace-card visualize-prerequisite" initial={reduceMotion ? false : { opacity: 0, y: 7 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: reduceMotion ? 0 : .24 }}>
      <span className="visualize-prerequisite-icon"><ChartNoAxesCombined size={23} /></span><div><span className="eyebrow eyebrow-blue">ONE STEP TO UNLOCK CHARTS</span><h3>Run analysis before building charts</h3><p>Analysis checks the active column types and prepares chart recommendations. Your dataset stays available in the worker while you move between stages.</p><button type="button" className="button button-primary" onClick={onAnalyze}>Go to Analyze <ArrowRight size={15} /></button></div>
    </motion.section>
  </main>;

  return <main className="workspace-view" aria-labelledby="visualize-title">
    <div className="workspace-view-heading"><div><span className="eyebrow eyebrow-blue">INTERACTIVE DASHBOARD</span><h2 id="visualize-title">Visualize your data</h2><p>Charts are generated locally from the active dataset. Aggregations use all matching rows.</p></div></div>
    <section className="analysis-metric-grid visualize-kpis" aria-label="Dataset indicators"><article className="analysis-metric"><span className="analysis-metric-icon"><BarChart3 size={17} /></span><span className="analysis-metric-label">Records</span><AnimatedValue analysis={analysisState.analysis} id="dashboard-records" value={analysisState.analysis.totalRows} /><small>Full dataset</small></article><article className="analysis-metric"><span className="analysis-metric-icon"><Activity size={17} /></span><span className="analysis-metric-label">Columns</span><AnimatedValue analysis={analysisState.analysis} id="dashboard-columns" value={analysisState.analysis.totalColumns} /><small>Current schema</small></article><article className="analysis-metric"><span className="analysis-metric-icon"><ChartNoAxesCombined size={17} /></span><span className="analysis-metric-label">Missing</span><AnimatedValue analysis={analysisState.analysis} id="dashboard-missing" value={analysisState.analysis.missingPercent} suffix="%" decimals={1} /><small>{analysisState.analysis.totalMissing.toLocaleString()} values</small></article><article className="analysis-metric"><span className="analysis-metric-icon"><ScatterIcon size={17} /></span><span className="analysis-metric-label">Duplicates</span><AnimatedValue analysis={analysisState.analysis} id="dashboard-duplicates" value={analysisState.analysis.duplicatePercent} suffix="%" decimals={1} /><small>{analysisState.analysis.duplicateRows.toLocaleString()} exact rows</small></article></section>
    <section className="visualize-workbench" aria-label="Chart controls and preview"><section className="workspace-card chart-builder" aria-labelledby="chart-builder-title"><div className="workspace-card-heading"><div><h3 id="chart-builder-title"><LineIcon size={16} /> Custom chart builder</h3><p>Choose compatible fields; results are generated from the current dataset version.</p></div></div><div className="chart-controls">
      <label>Chart type<select value={type} onChange={(event) => setType(event.target.value as ChartType)}>{chartTypes.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}</select></label>
      <label>{type === "histogram" ? "Numeric column" : "X-axis"}<select value={xColumn} onChange={(event) => setXColumn(event.target.value)}><option value="">Choose a column</option>{metadata.columns.map((column) => <option value={column.name} key={column.name}>{column.name} · {column.type}</option>)}</select></label>
      {type !== "histogram" && type !== "scatter" && <label>Aggregation<select value={aggregation} onChange={(event) => setAggregation(event.target.value as ChartAggregation)}>{["count", "sum", "mean", "min", "max"].map((item) => <option value={item} key={item}>{item[0].toUpperCase() + item.slice(1)}</option>)}</select></label>}
      {type !== "histogram" && <label>Y-axis{type === "scatter" ? " (numeric)" : " (numeric measure)"}<select value={yColumn} onChange={(event) => setYColumn(event.target.value)}><option value="">{type === "scatter" ? "Choose numeric column" : aggregation === "count" ? "Optional for count" : "Choose numeric column"}</option>{numeric.map((column) => <option value={column.name} key={column.name}>{column.name}</option>)}</select></label>}
      {type !== "histogram" && type !== "scatter" && <label>Group by (optional)<select value={groupColumn} onChange={(event) => setGroupColumn(event.target.value)}><option value="">No grouping</option>{categories.map((column) => <option value={column.name} key={column.name}>{column.name}</option>)}</select></label>}
      <label>Filter column (optional)<select value={filterColumn} onChange={(event) => { setFilterColumn(event.target.value); setFilterValue(""); }}><option value="">No filter</option>{metadata.columns.map((column) => <option value={column.name} key={column.name}>{column.name}</option>)}</select></label>
      {filterColumn && <label>Exact filter value<input value={filterValue} onChange={(event) => setFilterValue(event.target.value)} placeholder="Value to match" /></label>}
      <button type="button" className="button button-primary" onClick={runBuilder} disabled={isRunning || !xColumn || !analysisState.analysis}><Play size={15} /> Build chart</button>
    </div>{isRunning && <OperationProgress stage={analysisState.stage} rowsRead={analysisState.rowsRead} onCancel={onCancel} cancelLabel="Cancel chart" />}{chartError && <p className="analysis-error" role="alert">{chartError}</p>}</section><section className="chart-results-panel" aria-label="Chart preview"><div className="workspace-card-heading"><div><span className="eyebrow eyebrow-blue">CURRENT VISUALIZATION</span><h3>{analysisState.charts.at(-1)?.title ?? "Chart preview"}</h3><p>{analysisState.charts.at(-1)?.note ?? "Build a chart or select a recommendation. It will appear here using actual dataset values."}</p></div>{analysisState.charts.at(-1) && <span className="small-count">{analysisState.charts.at(-1)!.plottedRows.toLocaleString()} plotted</span>}</div><div className="generated-charts" aria-live="polite"><AnimatePresence initial={false}>{analysisState.charts.map((chart) => <ChartCard chart={chart} reduceMotion={Boolean(reduceMotion)} key={chart.id} />)}</AnimatePresence>{!analysisState.charts.length && !isRunning && <div className="chart-preview-empty"><span><BarChart3 size={20} /></span><strong>Your chart will appear here</strong><p>Select a recommendation or configure a chart to preview real data.</p></div>}</div></section></section>
    <section className="suggested-chart-grid" aria-label="Suggested visualizations">{analysisState.analysis.recommendations.map((item) => <button type="button" className="suggested-chart" key={item.id} onClick={() => onGenerate(item.config)}><span><ChartNoAxesCombined size={16} /></span><strong>{item.title}</strong><small>{item.description}</small><em>Generate chart →</em></button>)}{!analysisState.analysis.recommendations.length && <p className="workspace-card chart-suggestion-empty">No supported chart recommendations for the detected types.</p>}</section>
    <CorrelationHeatmap analysis={analysisState.analysis} />
  </main>;
}
