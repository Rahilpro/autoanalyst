import { Braces, ClipboardPaste, Database, FileSpreadsheet, FileText } from "lucide-react";
import Reveal from "@/components/Reveal";

const formats = [
  { name: "CSV", detail: "Comma-separated values", icon: FileText },
  { name: "TSV", detail: "Tab-separated values", icon: FileText },
  { name: "Excel", detail: ".xlsx ≤ 50 MB · .xls ≤ 5 MB", icon: FileSpreadsheet },
  { name: "JSON", detail: "Arrays of flat records", icon: Braces },
  { name: "NDJSON", detail: "One flat record per line", icon: Braces },
  { name: "Parquet", detail: "Uncompressed files", icon: Database },
  { name: "Paste data", detail: "CSV or TSV text", icon: ClipboardPaste },
];

export default function FormatsSection() {
  return (
    <section className="section formats-section" data-scrollspy-section="formats" aria-labelledby="formats-title">
      <div className="section-shell">
        <div className="section-heading formats-heading"><div className="eyebrow nav-anchor-target" id="formats"><span className="eyebrow-icon"><FileSpreadsheet size={14} /></span> SUPPORTED INPUT FORMATS</div><Reveal className="formats-heading-copy"><h2 id="formats-title">Your data, your format.</h2><p>Explore a local dataset from a file or pasted table, right in this browser tab.</p></Reveal></div>
        <div className="format-grid">{formats.map(({ name, detail, icon: Icon }, index) => <Reveal key={name} delay={index * 0.035}><article className="format-card"><span className="format-icon"><Icon size={19} strokeWidth={1.8} /></span><span className="format-name">{name}</span><span className="format-detail">{detail}</span><span className="format-available">Available</span></article></Reveal>)}</div>
        <Reveal className="format-roadmap"><span className="roadmap-dot" /><p><strong>Supported formats are parsed in this browser tab.</strong><span>Compressed Parquet codecs may not open. File and expanded-memory safeguards apply to larger workbooks.</span></p></Reveal>
      </div>
    </section>
  );
}
