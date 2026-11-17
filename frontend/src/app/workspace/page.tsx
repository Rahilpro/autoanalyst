import WorkspaceClient from "@/components/workspace/WorkspaceClient";
import { Suspense } from "react";

type WorkspacePageProps = {
  searchParams: Promise<{ source?: string | string[] }>;
};

async function WorkspaceContent({ searchParams }: WorkspacePageProps) {
  const params = await searchParams;
  const uploadIntent = params.source === "upload" || Array.isArray(params.source) && params.source.includes("upload");
  return <WorkspaceClient key={uploadIntent ? "upload-intent" : "sample-intent"} uploadIntent={uploadIntent} />;
}

function WorkspaceFallback() {
  return <main className="workspace-page"><div className="workspace-content workspace-loading" role="status">Preparing your local workspace…</div></main>;
}

export default function WorkspacePage(props: WorkspacePageProps) {
  return <Suspense fallback={<WorkspaceFallback />}><WorkspaceContent {...props} /></Suspense>;
}
