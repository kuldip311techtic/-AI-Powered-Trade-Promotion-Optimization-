import { api } from "../api";
import { ActionChip, ConfidenceBadge, GroundingBadge, RuleChip, SourceBadge, StatusBadge, VerdictChip } from "../components/Badges";
import { TacticChart } from "../components/charts/TacticChart";
import { FactChip, FactNum, Num } from "../components/MathPanel";
import { AsyncBoundary, EmptyState, Skeleton, SkeletonTiles } from "../components/States";
import { tacticEventsFact, verdictCountFact } from "../lib/factIds";
import { fmtDateTime, fmtDuration } from "../lib/format";
import { Link, paths } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import type { ExecutiveSummary, Metric, ScorecardRow, Verdict } from "../types";

export function ExecSummaryCard({ summary, title = "Executive summary" }: { summary: ExecutiveSummary; title?: string }) {
  return (
    <section className="card" aria-labelledby="exec-h" data-testid="exec-summary">
      <div className="row between wrap">
        <h2 id="exec-h">{title}</h2>
        <div className="row gap-s">
          <SourceBadge source={summary.source} />
          <GroundingBadge ok={summary.grounding_ok} />
        </div>
      </div>
      <p className="lead">{summary.text}</p>
      {summary.fact_ids.length > 0 && (
        <div>
          <span className="muted small">Evidence (click for the math): </span>
          <span className="chips">
            {summary.fact_ids.map((f) => (
              <FactChip key={f} factId={f} />
            ))}
          </span>
        </div>
      )}
    </section>
  );
}

function Tile({ metric, hint }: { metric?: Metric; hint: string }) {
  return (
    <div className="tile">
      <div className="tile-label">{metric?.label ?? hint}</div>
      <div className="tile-value">{metric ? <Num metric={metric} /> : <span className="muted">-</span>}</div>
    </div>
  );
}

function EventList({ rows, runId }: { rows: ScorecardRow[]; runId: string }) {
  return (
    <ol className="event-list">
      {rows.map((r) => (
        <li key={r.event_id}>
          <div className="el-main">
            <Link to={paths.event(runId, r.event_id)} className="strong-link">
              {r.event_code}
            </Link>{" "}
            <span className="muted">
              {r.product_name} &middot; {r.retailer} &middot; {r.tactic} <Num metric={r.depth} />
            </span>
          </div>
          <div className="el-side">
            <Num metric={r.roi} /> <VerdictChip verdict={r.verdict} />
          </div>
        </li>
      ))}
    </ol>
  );
}

export function OverviewScreen({ runId }: { runId: string }) {
  const overview = useAsync(() => api.getRun(runId), [runId]);
  const tactics = useAsync(() => api.getTactics(runId), [runId]);
  const scorecard = useAsync(() => api.getScorecard(runId), [runId]);

  return (
    <div className="stack">
      <h1>Overview</h1>
      <AsyncBoundary
        state={overview}
        errorTitle="Could not load the run"
        skeleton={<><SkeletonTiles /><Skeleton rows={3} /></>}
        isEmpty={(d) => !d.headline.n_events && !d.headline.trade_spend}
        empty={
          <EmptyState title="This run produced no results" action={<Link to={paths.runs()} className="btn">Back to past runs</Link>}>
            {overview.data?.run.status === "failed" ? `The run failed: ${overview.data.run.message ?? "no message"}. ` : "The engine found no events to analyse. "}
            Check the validation report for the dataset, fix the mapping if needed and run the analysis again.
          </EmptyState>
        }
      >
        {(o) => (
          <>
            <p className="muted run-line">
              {o.run.dataset_name} &middot; <StatusBadge status={o.run.status} /> &middot; {fmtDateTime(o.run.created_at)} &middot; engine {o.run.engine_version} &middot;{" "}
              <span title="Run bookkeeping, not an analysis result">{fmtDuration(o.run.duration_s)}</span>
            </p>
            <div className="tiles" data-testid="kpis">
              <Tile metric={o.headline.trade_spend} hint="Total trade spend" />
              <Tile metric={o.headline.incremental_margin} hint="Total incremental margin" />
              <Tile metric={o.headline.roi} hint="Portfolio ROI" />
              <Tile metric={o.headline.n_events} hint="Events analysed" />
            </div>
            <section className="card" aria-labelledby="verd-h">
              <h2 id="verd-h">Verdicts</h2>
              <div className="verdict-row">
                {(["Strong", "Profitable", "Loser"] as Verdict[]).map((v) => (
                  <div key={v} className="verdict-count" data-testid={`verdict-${v}`}>
                    <span className="vc-n">
                      <FactNum factId={verdictCountFact(v)} label={`${v} events`} value={o.verdict_counts[v] ?? 0} unit="count" />
                    </span>
                    <VerdictChip verdict={v} />
                    <Link to={paths.scorecard(runId, `verdict=${v}`)} className="small" title={`Show ${v} events in the scorecard`}>
                      View events &rarr;
                    </Link>
                  </div>
                ))}
              </div>
              <p className="muted small">Strong: ROI 50% or more. Profitable: 0% to 50%. Loser: below 0%. Click a count for the math, or "View events" to see those events in the scorecard.</p>
            </section>
            {o.executive_summary ? (
              <ExecSummaryCard summary={o.executive_summary} />
            ) : (
              <EmptyState title="No executive summary">The narrative step produced no summary for this run.</EmptyState>
            )}
            {o.top_recommendations.length > 0 && (
              <section className="card" aria-labelledby="top-rec-h">
                <div className="row between">
                  <h2 id="top-rec-h">Top recommendations</h2>
                  <Link to={paths.recommendations(runId)}>All recommendations &rarr;</Link>
                </div>
                <ol className="event-list">
                  {o.top_recommendations.map((c) => (
                    <li key={c.rank}>
                      <div className="el-main">
                        <RuleChip rule={c.rule_id} /> <ActionChip rule={c.rule_id} /> <strong>{c.title}</strong>
                        <div className="muted small">{c.expected_impact}</div>
                      </div>
                      <div className="el-side">
                        <ConfidenceBadge confidence={c.confidence} />
                      </div>
                    </li>
                  ))}
                </ol>
              </section>
            )}
          </>
        )}
      </AsyncBoundary>

      <section className="card" aria-labelledby="tac-h">
        <h2 id="tac-h">ROI by tactic and depth band</h2>
        <AsyncBoundary
          state={tactics}
          errorTitle="Could not load tactic response"
          skeleton={<Skeleton rows={6} height={28} label="Loading chart" />}
          isEmpty={(d) => d.cells.length === 0}
          empty={<EmptyState title="No tactic results">Tactic response needs at least one analysed event.</EmptyState>}
        >
          {(t) => (
            <>
              <TacticChart cells={t.cells} />
              <details className="table-view">
                <summary>Table view of the chart (keyboard accessible)</summary>
                <div className="table-wrap">
                  <table className="table">
                    <thead>
                      <tr>
                        <th scope="col">Subcategory</th>
                        <th scope="col">Tactic</th>
                        <th scope="col">Depth band</th>
                        <th scope="col" className="r">Events</th>
                        <th scope="col" className="r">Average lift</th>
                        <th scope="col" className="r">Average ROI</th>
                        <th scope="col">Evidence</th>
                      </tr>
                    </thead>
                    <tbody>
                      {t.cells.map((c) => (
                        <tr key={`${c.subcategory}|${c.tactic}|${c.depth_band}`} className={c.low_evidence ? "row-muted" : ""}>
                          <td>{c.subcategory}</td>
                          <td>{c.tactic}</td>
                          <td>{c.depth_band}</td>
                          <td className="r"><FactNum factId={tacticEventsFact(c)} label={`Events: ${c.subcategory} ${c.tactic} ${c.depth_band}`} value={c.n_events} unit="count" /></td>
                          <td className="r"><Num metric={c.avg_lift_pct} /></td>
                          <td className="r"><Num metric={c.avg_roi} /></td>
                          <td>{c.low_evidence ? <span className="chip low-ev">Low evidence</span> : "OK"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            </>
          )}
        </AsyncBoundary>
      </section>

      <AsyncBoundary
        state={scorecard}
        errorTitle="Could not load the scorecard"
        skeleton={<Skeleton rows={6} />}
        isEmpty={(d) => d.rows.length === 0}
        empty={<EmptyState title="No events to rank">Winners and losers appear once events have been analysed.</EmptyState>}
      >
        {(s) => {
          const sorted = [...s.rows].sort((a, b) => b.roi.value - a.roi.value);
          return (
            <div className="grid-2">
              <section className="card" aria-labelledby="win-h" data-testid="winners">
                <h2 id="win-h">Top 3 winners</h2>
                <EventList rows={sorted.slice(0, 3)} runId={runId} />
              </section>
              <section className="card" aria-labelledby="los-h" data-testid="losers">
                <h2 id="los-h">Top 3 losers</h2>
                <EventList rows={sorted.slice(-3).reverse()} runId={runId} />
              </section>
            </div>
          );
        }}
      </AsyncBoundary>
    </div>
  );
}
