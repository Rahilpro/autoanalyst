"use client";

import { useEffect, useRef, useState } from "react";
import { AnimatePresence, animate, motion, useInView, useMotionValue, useReducedMotion } from "motion/react";
import { Activity, ArrowUpRight, BarChart3, ChevronDown, Download, Ellipsis, Filter, MousePointer2 } from "lucide-react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

const chartData = [
  { month: "Jan", revenue: 18.2, orders: 210 }, { month: "Feb", revenue: 22.5, orders: 258 }, { month: "Mar", revenue: 20.4, orders: 236 },
  { month: "Apr", revenue: 28.6, orders: 315 }, { month: "May", revenue: 25.7, orders: 294 }, { month: "Jun", revenue: 34.8, orders: 389 },
  { month: "Jul", revenue: 31.4, orders: 352 }, { month: "Aug", revenue: 40.2, orders: 441 }, { month: "Sep", revenue: 37.5, orders: 416 },
  { month: "Oct", revenue: 48.1, orders: 527 }, { month: "Nov", revenue: 44.7, orders: 489 }, { month: "Dec", revenue: 56.3, orders: 612 },
];
type ChartType = "Line" | "Bar" | "Area";
function AnimatedMetric({ value, prefix = "", suffix = "", decimals = 0 }: { value: number; prefix?: string; suffix?: string; decimals?: number }) {
  const ref = useRef<HTMLSpanElement>(null);
  const inView = useInView(ref, { once: true, amount: 0.7 });
  const reduceMotion = useReducedMotion();
  const count = useMotionValue(0);
  useEffect(() => {
    if (!inView) return;
    const updateText = (current: number) => {
      if (ref.current) ref.current.textContent = `${prefix}${current.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}${suffix}`;
    };
    if (reduceMotion) { count.set(value); updateText(value); }
    else {
      const animation = animate(count, value, { duration: 0.78, ease: "easeOut", onUpdate: updateText });
      return () => animation.stop();
    }
  }, [count, decimals, inView, prefix, reduceMotion, suffix, value]);
  return <motion.span ref={ref} aria-label={`${prefix}${value.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}${suffix}`}>{prefix}0{decimals ? `.${"0".repeat(decimals)}` : ""}{suffix}</motion.span>;
}
function ChartTooltip({ active, payload, label }: { active?: boolean; payload?: Array<{ value: number; name?: string }>; label?: string }) {
  if (!active || !payload?.length) return null;
  return <div className="chart-tooltip"><span>{label} · {payload[0].name ?? "Revenue"}</span><strong>${payload[0].value.toFixed(1)}k</strong></div>;
}

export default function HeroPreview() {
  const [chartType, setChartType] = useState<ChartType>("Area");
  const reduceMotion = useReducedMotion();
  return (
    <motion.div className="preview-window" initial={reduceMotion ? false : { opacity: 0, y: 26, scale: 0.985 }} animate={{ opacity: 1, y: 0, scale: 1 }} transition={{ duration: 0.75, delay: 0.12, ease: [0.22, 1, 0.36, 1] }}>
      <div className="preview-topbar"><div className="window-dots" aria-hidden="true"><i /><i /><i /></div><span className="preview-breadcrumb">Workspace <span>/</span> Sales overview</span><span className="icon-button" aria-hidden="true"><Ellipsis size={19} /></span></div>
      <div className="preview-content">
        <div className="preview-heading"><div><div className="eyebrow eyebrow-blue"><span className="status-dot" /> ILLUSTRATIVE DEMO</div><h2>Sales overview</h2><p>A quick look at your business performance</p></div><span className="date-select">This year <ChevronDown size={14} /></span></div>
        <div className="metrics-grid">
          <div className="metric-card"><div className="metric-label">Total revenue <span className="metric-icon"><BarChart3 size={15} /></span></div><strong><AnimatedMetric value={428.6} prefix="$" suffix="k" decimals={1} /></strong><div className="metric-change positive"><ArrowUpRight size={14} /> 12.8% <span>vs last year</span></div></div>
          <div className="metric-card"><div className="metric-label">Total orders <span className="metric-icon"><Activity size={15} /></span></div><strong><AnimatedMetric value={4891} /></strong><div className="metric-change positive"><ArrowUpRight size={14} /> 8.2% <span>vs last year</span></div></div>
          <div className="metric-card"><div className="metric-label">Avg. order value <span className="metric-icon"><ArrowUpRight size={15} /></span></div><strong><AnimatedMetric value={87.62} prefix="$" decimals={2} /></strong><div className="metric-change positive"><ArrowUpRight size={14} /> 3.6% <span>vs last year</span></div></div>
          <div className="metric-card"><div className="metric-label">Rows</div><strong><AnimatedMetric value={12450} /></strong><div className="metric-caption">18 columns <span>·</span> 2.3% missing values</div></div>
        </div>
        <div className="chart-card">
          <div className="chart-header"><div><h3>Revenue over time</h3><p>Monthly revenue, in thousands</p></div><div className="chart-toolbar" aria-hidden="true"><span className="chart-tool"><Filter size={15} /></span><span className="chart-tool"><Download size={15} /></span></div></div>
        <div className="chart-switcher" role="group" aria-label="Choose chart type">{(["Line", "Bar", "Area"] as const).map((type) => <motion.button layout key={type} transition={{ duration: reduceMotion ? 0 : 0.22 }} type="button" aria-pressed={chartType === type} className={chartType === type ? "active" : ""} onClick={() => setChartType(type)}>{type}</motion.button>)}</div>
          <div className="chart-wrap" role="group" aria-label={`${chartType} chart showing illustrative monthly sales revenue from January to December`}>
          <AnimatePresence mode="wait" initial={false}>
          <motion.div key={chartType} className="hero-chart-transition" initial={reduceMotion ? false : { opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={reduceMotion ? undefined : { opacity: 0, y: -3 }} transition={{ duration: reduceMotion ? 0 : 0.24 }}>
            <ResponsiveContainer width="100%" height="100%">
              {chartType === "Line" ? <LineChart accessibilityLayer data={chartData} margin={{ top: 10, right: 8, left: -17, bottom: 0 }}><CartesianGrid vertical={false} stroke="var(--chart-grid)" strokeDasharray="4 5" /><XAxis dataKey="month" axisLine={false} tickLine={false} tick={{ fill: "var(--chart-text)", fontSize: 10 }} dy={9} /><YAxis axisLine={false} tickLine={false} tick={{ fill: "var(--chart-text)", fontSize: 10 }} tickFormatter={(v: number) => `$${v}k`} /><Tooltip content={<ChartTooltip />} cursor={{ stroke: "var(--chart-cursor)", strokeDasharray: "4 4" }} /><Line type="monotone" dataKey="revenue" stroke="#3478f6" strokeWidth={2.5} dot={false} activeDot={{ r: 5, fill: "#3478f6", stroke: "var(--surface)" }} isAnimationActive={!reduceMotion} animationDuration={650} /></LineChart>
              : chartType === "Bar" ? <BarChart accessibilityLayer data={chartData} margin={{ top: 10, right: 8, left: -17, bottom: 0 }}><CartesianGrid vertical={false} stroke="var(--chart-grid)" strokeDasharray="4 5" /><XAxis dataKey="month" axisLine={false} tickLine={false} tick={{ fill: "var(--chart-text)", fontSize: 10 }} dy={9} /><YAxis axisLine={false} tickLine={false} tick={{ fill: "var(--chart-text)", fontSize: 10 }} tickFormatter={(v: number) => `$${v}k`} /><Tooltip content={<ChartTooltip />} cursor={{ fill: "var(--chart-cursor)" }} /><Bar dataKey="revenue" fill="#3478f6" radius={[4, 4, 0, 0]} isAnimationActive={!reduceMotion} animationDuration={650} /></BarChart>
              : <AreaChart accessibilityLayer data={chartData} margin={{ top: 10, right: 8, left: -17, bottom: 0 }}><defs><linearGradient id="revenueGradient" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#3478f6" stopOpacity={0.25} /><stop offset="95%" stopColor="#3478f6" stopOpacity={0.015} /></linearGradient></defs><CartesianGrid vertical={false} stroke="var(--chart-grid)" strokeDasharray="4 5" /><XAxis dataKey="month" axisLine={false} tickLine={false} tick={{ fill: "var(--chart-text)", fontSize: 10 }} dy={9} /><YAxis axisLine={false} tickLine={false} tick={{ fill: "var(--chart-text)", fontSize: 10 }} tickFormatter={(v: number) => `$${v}k`} /><Tooltip content={<ChartTooltip />} cursor={{ stroke: "var(--chart-cursor)", strokeDasharray: "4 4" }} /><Area type="monotone" dataKey="revenue" stroke="#3478f6" strokeWidth={2.5} fill="url(#revenueGradient)" activeDot={{ r: 5, fill: "#3478f6", stroke: "var(--surface)" }} isAnimationActive={!reduceMotion} animationDuration={650} /></AreaChart>}
            </ResponsiveContainer>
          </motion.div>
          </AnimatePresence>
          </div>
        </div>
      </div>
      <div className="preview-cursor" aria-hidden="true"><span><MousePointer2 size={14} fill="currentColor" /> Explore your data</span></div>
    </motion.div>
  );
}
