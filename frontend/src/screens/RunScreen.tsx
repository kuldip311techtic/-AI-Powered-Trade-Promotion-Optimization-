import { useEffect, type ReactNode } from "react";
import { api } from "../api";
import { MathPanel, RunContext } from "../components/MathPanel";
import { AsyncBoundary, EmptyState, Skeleton } from "../components/States";
import { Link, paths, rememberRun } from "../lib/router";
import { useAsync } from "../lib/useAsync";

function Resolved({ runId, children }: { runId: string; children: (id: string) => ReactNode }) {
  useEffect(() => rememberRun(runId), [runId]);
  return (
    <RunContext.Provider value={runId}>
      {children(runId)}
      <MathPanel />
    </RunContext.Provider>
  );
}

/**
 * Wraps every run screen: resolves the "latest" alias to the most recent run, provides the run id to the
 * show-the-math panel, and renders the panel itself.
 */
export function RunScreen({ runId, children }: { runId: string; children: (id: string) => ReactNode }) {
  if (runId !== "latest") return <Resolved runId={runId}>{children}</Resolved>;
  return <Latest>{children}</Latest>;
}

function Latest({ children }: { children: (id: string) => ReactNode }) {
  const state = useAsync(() => api.listRuns(), []);
  return (
    <AsyncBoundary
      state={state}
      errorTitle="Could not find your latest run"
      skeleton={<Skeleton rows={6} label="Finding the latest run" />}
      isEmpty={(d) => d.runs.length === 0}
      empty={
        <EmptyState title="No runs yet" action={<Link to={paths.upload()} className="btn btn-primary">Upload data</Link>}>
          Upload a dataset, validate it and click Run analysis. Results appear here once a run has finished.
        </EmptyState>
      }
    >
      {(d) => {
        const run = d.runs.find((r) => r.status === "completed") ?? d.runs[0];
        return <Resolved runId={run.id}>{children}</Resolved>;
      }}
    </AsyncBoundary>
  );
}
