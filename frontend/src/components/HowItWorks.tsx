"use client";

import { useRef } from "react";
import { motion, useReducedMotion, useScroll, useTransform } from "motion/react";
import type { MotionValue } from "motion/react";
import { ArrowRight, ChartNoAxesCombined, Download, FlaskConical, ScanSearch, Upload } from "lucide-react";

const steps = [
  { number: "01", title: "Upload", description: "Choose a CSV, TSV, Excel, JSON, NDJSON, or Parquet file, paste tabular text, or start with the bundled sample. Data is processed in this browser tab.", icon: Upload, state: "Available" },
  { number: "02", title: "Analyze", description: "Review deterministic data-quality checks, descriptive statistics, and evidence-backed findings calculated from the active dataset.", icon: ScanSearch, state: "Available" },
  { number: "03", title: "Visualize", description: "Build supported charts from detected fields and inspect the chart data and sampling notes.", icon: ChartNoAxesCombined, state: "Available" },
  { number: "04", title: "Experiment", description: "Compare two groups with Welch or two-proportion tests. Observational comparisons are clearly distinguished from user-declared randomized assignments.", icon: FlaskConical, state: "Available" },
  { number: "05", title: "Export", description: "Apply reversible cleaning steps and download cleaned CSV, chart PNG, or offline HTML and Markdown summaries.", icon: Download, state: "Available" },
];

type TimelineStepData = (typeof steps)[number];

function TimelineStep({ step, index, progress, reduceMotion }: { step: TimelineStepData; index: number; progress: MotionValue<number>; reduceMotion: boolean }) {
  const { number, title, description, icon: Icon, state } = step;
  const threshold = index / steps.length;
  const dotColor = useTransform(progress, [threshold, Math.min(threshold + 0.04, 1)], ["#c5d0df", "#3478f6"]);
  const dotScale = useTransform(progress, [threshold, Math.min(threshold + 0.05, 1)], [1.12, 1]);
  return (
    <motion.article className="timeline-row" initial={reduceMotion ? false : { opacity: 0, y: 20 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, amount: 0.26 }} transition={{ duration: reduceMotion ? 0 : 0.48, delay: reduceMotion ? 0 : index * 0.035, ease: [0.22, 1, 0.36, 1] }}>
      <div className="timeline-left"><span className="timeline-number">{number}</span><h3>{title}</h3><motion.span className={`timeline-dot${reduceMotion ? " timeline-dot-static" : ""}`} aria-hidden="true" style={reduceMotion ? undefined : { backgroundColor: dotColor, scale: dotScale }} /></div>
      <div className="timeline-card"><div className="timeline-card-top"><span className="timeline-icon"><Icon size={18} strokeWidth={1.8} /></span><span className="timeline-status timeline-status-ready">{state}</span></div><p>{description}</p>{index === 0 && <a href="/workspace">Try the sample <ArrowRight size={14} /></a>}</div>
    </motion.article>
  );
}

export default function HowItWorks() {
  const sectionRef = useRef<HTMLElement>(null);
  const reduceMotion = useReducedMotion();
  const { scrollYProgress } = useScroll({ target: sectionRef, offset: ["start 70%", "end 72%"] });
  const progress = useTransform(scrollYProgress, [0, 1], [0, 1]);

  return (
    <section ref={sectionRef} className="section how-section" data-scrollspy-section="how-it-works" aria-labelledby="process-title">
      <div className="section-shell">
        <div className="section-heading process-heading"><div className="eyebrow nav-anchor-target" id="how-it-works"><span className="eyebrow-icon"><ChartNoAxesCombined size={14} /></span> A CLEARER PROCESS</div><h2 id="process-title">From raw rows to<br /><span className="text-muted">real understanding.</span></h2><p>Five thoughtful steps from a file full of numbers to a decision you can explain.</p></div>
        <div className="timeline-list">
          <div className="timeline-track" aria-hidden="true"><motion.span className="timeline-progress" style={{ scaleY: reduceMotion ? 1 : progress }} /></div>
          {steps.map((step, index) => <TimelineStep key={step.number} step={step} index={index} progress={progress} reduceMotion={Boolean(reduceMotion)} />)}
        </div>
      </div>
    </section>
  );
}
