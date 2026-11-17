"use client";

import { useState } from "react";
import { BarChart3, ChartNoAxesCombined, Check, Download, FileUp, FlaskConical } from "lucide-react";

export type WorkspaceView = "upload" | "analyze" | "visualize" | "experiment" | "export";
const links = [
  { id: "upload" as const, label: "Upload", icon: FileUp },
  { id: "analyze" as const, label: "Analyze", icon: BarChart3 },
  { id: "visualize" as const, label: "Visualize", icon: ChartNoAxesCombined },
  { id: "experiment" as const, label: "Experiment", icon: FlaskConical },
  { id: "export" as const, label: "Export", icon: Download },
];

export default function WorkspaceNavigation({ active, datasetReady, onChange }: { active: WorkspaceView; datasetReady: boolean; onChange: (view: WorkspaceView) => void }) {
  const [visited, setVisited] = useState<Set<WorkspaceView>>(() => new Set([active]));
  return (
    <nav className="workspace-flow" aria-label="Workspace steps">
      {links.map(({ id, label, icon: Icon }, index) => (
        <button key={id} type="button" className={`workspace-flow-step${active === id ? " active" : ""}${visited.has(id) && active !== id ? " visited" : ""}${datasetReady || id === "upload" ? " available" : " locked"}`} aria-current={active === id ? "step" : undefined} aria-disabled={!datasetReady && id !== "upload"} aria-label={`${label}${active === id ? ", current step" : visited.has(id) ? ", visited" : ""}${!datasetReady && id !== "upload" ? ", load a dataset first" : ""}`} onClick={() => { if (datasetReady || id === "upload") { setVisited((current) => current.has(id) ? current : new Set(current).add(id)); onChange(id); } }}>
          <span className="workspace-flow-icon">{visited.has(id) && active !== id ? <Check size={16} aria-hidden="true" /> : <Icon size={16} aria-hidden="true" />}</span><span>{label}</span>{index < links.length - 1 && <span className="workspace-flow-connector" aria-hidden="true" />}
        </button>
      ))}
    </nav>
  );
}
