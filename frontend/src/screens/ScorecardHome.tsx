// Scorecard mode HOME (#/ or #/scorecard/<runId>): one page, top to bottom:
// upload -> summary -> data-quality warnings -> ranked events -> chart for the selected event -> cuts -> AI readout.
// Every number opens the show-the-math drawer. "Print / save as PDF" prints a fixed one-page layout (see styles.css @media print).
import { useEffect } from "react";
import { api } from "../api";
import { EmptyState, ErrorState, PageHead, Skeleton, SkeletonTiles } from "../components/States";
import { fmtDateTime } from "../lib/format";
import { Link, paths, rememberRun } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import { latestCompleted } from "../lib/useRuns";
import { ResultsView } from "./scorecard/ResultsView";

export function ScorecardHome({ runId }: { runId?: string }) {
  // The run list gives the latest completed run (when the URL names none) and the run's name/date.
  const runs = useAsync(() => api.listRuns(), []);
  const all = runs.data?.runs ?? [];
  const target = runId ? all.find((r) => r.id === runId) : latestCompleted(all.filter((r) => r.status === "completed"));
  const shownId = runId ?? target?.id;
  useEffect(() => {
    if (shownId) rememberRun(shownId);
  }, [shownId]);

  return (
    <div className="stack sc-home">
      <div className="screen-only">
        <PageHead
          title="Promotion scorecard"
          sub="Which promotions worked, which did not, and why. Click any number to see its math."
          meta={target ? <span data-testid="run-meta">{target.dataset_name} <span className="sep">&middot;</span> run {fmtDateTime(target.created_at)}</span> : undefined}
          aside={
            <span className="row gap">
              <Link to={paths.upload()} className="btn">Upload new data</Link>
              {shownId && (
                <button type="button" className="btn" onClick={() => window.print()} data-testid="print-btn">
                  <span aria-hidden="true">&#9113;</span> Print / save as PDF
                </button>
              )}
            </span>
          }
        />
      </div>

      {shownId ? (
        <ResultsView key={shownId} runId={shownId} run={target} />
      ) : runs.status === "loading" ? (
        <div className="screen-only"><SkeletonTiles n={5} /><Skeleton rows={6} height={22} label="Finding your latest run" /></div>
      ) : runs.status === "error" ? (
        <div className="screen-only"><ErrorState error={runs.error} onRetry={runs.reload} title="Could not look up your runs" /></div>
      ) : (
        <div className="screen-only">
          <EmptyState title="No results yet" action={<Link to={paths.upload()} className="btn btn-primary">Upload your data</Link>}>
            Upload your files first. When the analysis finishes, the ranked promotions, chart, groupings and readout appear here.
          </EmptyState>
        </div>
      )}
    </div>
  );
}
