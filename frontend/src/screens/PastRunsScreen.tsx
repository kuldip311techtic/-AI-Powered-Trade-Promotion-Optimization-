import { api } from "../api";
import { StatusBadge } from "../components/Badges";
import { AsyncBoundary, EmptyState, PageHead, Skeleton } from "../components/States";
import { fmtDateTime, fmtDuration, fmtInt, fmtUsd } from "../lib/format";
import { Link, navigate, paths } from "../lib/router";
import { useAsync } from "../lib/useAsync";

/** Past-runs numbers describe the run itself (timing, cost, row count), not an analysis result, so they have no fact id. */
const BOOKKEEPING = "Run bookkeeping, not an analysis result";

export function PastRunsScreen() {
  const state = useAsync(() => api.listRuns(), []);
  return (
    <div className="stack">
      <PageHead title="Past runs" sub="Every analysis run on this workspace. Click a run to open its Overview." />
      <AsyncBoundary
        state={state}
        errorTitle="Could not load past runs"
        skeleton={<Skeleton rows={6} height={22} label="Loading past runs" />}
        isEmpty={(d) => d.runs.length === 0}
        empty={
          <EmptyState title="No runs yet" action={<Link to={paths.upload()} className="btn btn-primary">Upload data</Link>}>
            Runs appear here after you upload a dataset, validate it and click Run analysis.
          </EmptyState>
        }
      >
        {(d) => (
          <section className="card flush">
            <div className="table-wrap">
              <table className="table table-zebra" data-testid="runs-table">
                <thead>
                  <tr>
                    <th scope="col">Dataset</th>
                    <th scope="col">Status</th>
                    <th scope="col">Started</th>
                    <th scope="col" className="r">Duration</th>
                    <th scope="col" className="r">Events</th>
                    <th scope="col" className="r">LLM cost</th>
                    <th scope="col"><span className="sr-only">Open</span></th>
                  </tr>
                </thead>
                <tbody>
                  {d.runs.map((r) => (
                    <tr key={r.id} className="clickable" onClick={() => navigate(paths.overview(r.id))}>
                      <th scope="row">
                        <Link to={paths.overview(r.id)} className="strong-link" onClick={(e) => e.stopPropagation()}>
                          {r.dataset_name}
                        </Link>
                        {r.message && <div className="muted small">{r.message}</div>}
                      </th>
                      <td><StatusBadge status={r.status} /></td>
                      <td className="nowrap">{fmtDateTime(r.started_at ?? r.created_at)}</td>
                      <td className="r" title={BOOKKEEPING}>{fmtDuration(r.duration_s)}</td>
                      <td className="r" title={BOOKKEEPING}>{fmtInt(r.n_events)}</td>
                      <td className="r" title={BOOKKEEPING}>{r.llm_cost_usd == null ? "-" : fmtUsd(r.llm_cost_usd, 4)}</td>
                      <td className="r"><Link to={paths.overview(r.id)} onClick={(e) => e.stopPropagation()}>Open &rarr;</Link></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </AsyncBoundary>
    </div>
  );
}
