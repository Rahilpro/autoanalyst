import type { ChartReadyData, DatasetAnalysis } from "@/lib/datasets/types";

export type AnalysisUIState = {
  status: "idle" | "running" | "ready" | "error";
  stage: string;
  rowsRead: number | null;
  message: string;
  chartError: string;
  analysis: DatasetAnalysis | null;
  charts: ChartReadyData[];
  pendingCharts: number;
};

export const initialAnalysisUIState: AnalysisUIState = {
  status: "idle",
  stage: "",
  rowsRead: null,
  message: "",
  chartError: "",
  analysis: null,
  charts: [],
  pendingCharts: 0,
};

export type AnalysisUIAction =
  | { type: "reset" }
  | { type: "analysis-start" }
  | { type: "progress"; stage: string; rowsRead?: number }
  | { type: "analysis-success"; analysis: DatasetAnalysis }
  | { type: "analysis-error"; message: string }
  | { type: "analysis-cancel" }
  | { type: "chart-start" }
  | { type: "chart-success"; chart: ChartReadyData }
  | { type: "chart-error"; message: string };

export function analysisUIReducer(state: AnalysisUIState, action: AnalysisUIAction): AnalysisUIState {
  switch (action.type) {
    case "reset": return initialAnalysisUIState;
    case "analysis-start": return { ...initialAnalysisUIState, status: "running", stage: "Starting analysis" };
    case "progress": return { ...state, status: state.analysis ? state.status : "running", stage: action.stage, rowsRead: action.rowsRead ?? null };
    case "analysis-success": return { ...state, status: "ready", stage: "", rowsRead: null, message: "Analysis complete.", analysis: action.analysis };
    case "analysis-error": return { ...state, status: "error", stage: "", rowsRead: null, message: action.message, analysis: null, charts: [], pendingCharts: 0 };
    case "analysis-cancel": return initialAnalysisUIState;
    case "chart-start": return { ...state, status: "running", stage: "Preparing chart data", pendingCharts: 1, message: "", chartError: "" };
    case "chart-success": return {
      ...state,
      status: "ready",
      stage: "",
      pendingCharts: 0,
      chartError: "",
      charts: [...state.charts.filter((chart) => chart.id !== action.chart.id), action.chart],
    };
    case "chart-error": return { ...state, status: "ready", stage: "", pendingCharts: 0, chartError: action.message };
  }
}
