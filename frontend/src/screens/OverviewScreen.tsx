import { api } from "../api";
import { GroundingBadge, SeverityBadge, SourceBadge, StatusBadge, VerdictChip } from "../components/Badges";
import { TacticChart } from "../components/charts/TacticChart";
import { FactChip, FactNum, Num } from "../components/MathPanel";
import { AsyncBoundary, EmptyState, PageHead, Skeleton, SkeletonTiles } from "../components/States";
import { tacticEventsFact, verdictCountFact } from "../lib/factIds";
import { fmtDateTime, fmtDuration, fmtInt, fmtPctOrNA } from "../lib/format";
import { useIsScorecard } from "../lib/mode";
import { Link, paths } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import { roiMissingReason, useResults } from "../lib/useResults";
import type { ExecutiveSummary, Metric, ScorecardResults, ScorecardRow, Verdict } from "../types";
import { ActionPill, ConfidenceDots } from "./RecommendationsScreen";
import { ReadoutBadges } from "./ReadoutScreen";

export function ExecSummaryCard({ summary, title = "Executive summary" }: { summary: ExecutiveSummary; title?: string }) {
  return (
    <section className="card hero-card" aria-labelledby="exec-h" data-testid="exec-summary">
      <div className="card-head">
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

function Tile({ metric, hint, naReason }: { metric?: Metric; hint: string; naReason?: string }) {
  const missing = metric?.value == null;
  return (
    <div className="tile">
      <div className="tile-label">{metric?.label ?? hint}</div>
      <div className="tile-value">{metric ? <Num metric={metric} naReason={naReason} /> : <span className="muted">-</span>}</div>
      {naReason && missing && <p className="muted small" style={{ margin: "4px 0 0" }}>{naReason}</p>}
    </div>
  );
}

/** Plain text tile for numbers that come from results.json (no fact id). */
function TextTile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="tile">
      <div className="tile-label">{label}</div>
      <div className="tile-value">{value}</div>
      {note && <p className="muted small" style={{ margin: "4px 0 0" }}>{note}</p>}
    </div>
  );
}

/** Scorecard mode: the data-quality warnings from results.json, collapsed by default. */
function DataQuality({ results }: { results: ScorecardResults }) {
  const w = results.data_quality.warnings;
  if (w.length === 0) return null;
  return (
    <details className="card evidence" data-testid="data-quality">
      <summary>Data quality notes ({w.length})</summary>
      <p className="muted small" style={{ margin: "8px 0" }}>Things in the uploaded data that were fixed, skipped or may affect the numbers.</p>
      <ul className="flag-list">
        {w.map((x, i) => (
          <li key={`${x.code}-${i}`}>
            <SeverityBadge severity={x.severity} /> <strong>{x.code}</strong> {x.message}
            {x.rows_affected != null && <span className="muted small"> ({fmtInt(x.rows_affected)} row{x.rows_affected === 1 ? "" : "s"})</span>}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** Scorecard mode: the readout headline in place of the classic executive summary. */
function ReadoutCard({ results, runId }: { results: ScorecardResults; runId: string }) {
  const ro = results.readout;
  if (!ro) return <EmptyState title="No readout">The readout step produced no text for this run.</EmptyState>;
  return (
    <section className="card hero-card" aria-labelledby="exec-h" data-testid="exec-summary">
      <div className="card-head">
        <h2 id="exec-h">Readout headline</h2>
        <ReadoutBadges readout={ro} />
      </div>
      <p className="lead">{ro.headline.text}</p>
      <Link to={paths.recommendations(runId)}>Read the full readout &rarr;</Link>
    </section>
  );
}

function EventList({ rows, runId, byUnits }: { rows: ScorecardRow[]; runId: string; byUnits: boolean }) {
  return (
    <ol className="event-list">
      {rows.map((r) => (
        <li key={r.event_id}>
          <div className="el-main">
            <p className="el-line">
              <Link to={paths.event(runId, r.event_id)} className="strong-link">
                {r.event_code}
              </Link>{" "}
              <span title={r.product_name}>{r.product_name}</span>
            </p>
            <p className="el-line muted small">
              {r.retailer} &middot; {r.tactic} &middot; depth <Num metric={r.depth} />
            </p>
          </div>
          <div className="el-side">
            {byUnits ? <><Num metric={r.gross_incremental_units} /> extra units</> : <Num metric={r.roi} />} <VerdictChip verdict={r.verdict} />
          </div>
        </li>
      ))}
    </ol>
  );
}

const CLASSIC_VERDICTS: Verdict[] = ["Strong", "Profitable", "Loser"];
const SCORECARD_VERDICTS: Verdict[] = ["Worked", "Broke even", "Lost money"];
/** Labels to show: the mode's usual ones, plus any other label the API returned (never drop an unknown one). */
function verdictList(counts: Record<string, number>, scorecardMode: boolean): Verdict[] {
  const base = scorecardMode ? SCORECARD_VERDICTS : CLASSIC_VERDICTS;
  const extra = Object.keys(counts).filter((k) => !base.includes(k) && (counts[k] ?? 0) > 0);
  return [...base, ...extra];
}
const segClass = (v: string) => `seg-${v.replace(/[^A-Za-z0-9]+/g, "-")}`;
const NO_ROI: Metric = { label: "Portfolio ROI", value: null, unit: "ratio", fact_id: "" };
const NO_MARGIN: Metric = { label: "Total incremental margin", value: null, unit: "usd", fact_id: "" };

export function OverviewScreen({ runId }: { runId: string }) {
  const sc = useIsScorecard();
  const overview = useAsync(() => api.getRun(runId), [runId]);
  const tactics = useAsync(() => (sc ? Promise.resolve(null) : api.getTactics(runId)), [runId, sc]);
  const scorecard = useAsync(() => api.getScorecard(runId), [runId]);
  const results = useResults(runId);
  const res = results.data ?? null;
  const roiReason = roiMissingReason(res);
  const pct = (x: number | undefined) => (x == null ? 20 : Math.round(x * 100));

  return (
    <div className="stack">
      <PageHead
        title="Overview"
        sub="How this set of promotions performed, and what to do about it."
        meta={
          overview.data ? (
            <>
              <strong>{overview.data.run.dataset_name}</strong>
              <StatusBadge status={overview.data.run.status} />
              <span>{fmtDateTime(overview.data.run.created_at)}</span>
              <span className="sep">&middot;</span>
              <span>engine {overview.data.run.engine_version}</span>
              <span className="sep">&middot;</span>
              <span title="Run bookkeeping, not an analysis result">{fmtDuration(overview.data.run.duration_s)}</span>
            </>
          ) : undefined
        }
      />
      <AsyncBoundary
        state={overview}
        errorTitle="Could not load the run"
        skeleton={<><SkeletonTiles /><Skeleton rows={3} /></>}
        isEmpty={(d) => !d.headline.n_events && !d.headline.trade_spend}
        empty={
          <EmptyState title="This run produced no results" action={<Link to={sc ? paths.upload() : paths.runs()} className="btn">{sc ? "Go to Upload" : "Back to past runs"}</Link>}>
            {overview.data?.run.status === "failed" ? `The run failed: ${overview.data.run.message ?? "no message"}. ` : "The engine found no events to analyse. "}
            Check the validation report for the dataset, fix the mapping if needed and run the analysis again.
          </EmptyState>
        }
      >
        {(o) => {
          const counts = verdictList(o.verdict_counts, sc).map((v) => ({ v, n: o.verdict_counts[v] ?? 0 }));
          const total = counts.reduce((a, c) => a + c.n, 0);
          const roiM = o.headline.roi ?? (sc ? NO_ROI : undefined);
          const marginM = o.headline.incremental_margin ?? (sc ? NO_MARGIN : undefined);
          const roiNull = sc && roiM?.value == null;
          const worked = pct(res?.settings.verdicts?.worked_above);
          const lost = pct(res?.settings.verdicts ? -(res.settings.verdicts.lost_below) : undefined);
          return (
            <>
              <div className="hero-row" data-testid="kpis">
                <div className="hero-tile">
                  <div className="tile-label">{roiM?.label ?? "Portfolio ROI"}</div>
                  <div className="tile-value">{roiM ? <Num metric={roiM} naReason={roiReason} /> : <span>-</span>}</div>
                  <p className="hero-note">
                    {roiNull
                      ? `ROI is n/a: ${roiReason}. Add a margin per unit (list price and unit cost) to see it.`
                      : "Return on trade spend across every event in this run. Click the number for the math."}
                  </p>
                </div>
                <Tile metric={o.headline.trade_spend} hint="Total trade spend" naReason={sc ? "needs spend data" : undefined} />
                <Tile metric={marginM} hint="Total incremental margin" naReason={sc ? roiReason : undefined} />
                <Tile metric={o.headline.n_events} hint="Events analysed" />
              </div>
              {sc && res && (
                <div className="tiles" data-testid="volume-tiles">
                  <TextTile label="Extra units sold" value={fmtInt(res.summary.total_incremental_units)} note="Units sold above normal sales, across all events" />
                  <TextTile label="Average lift" value={fmtPctOrNA(res.summary.avg_lift_pct)} note="Lift = extra units compared with normal sales" />
                </div>
              )}

              <section className="card" aria-labelledby="verd-h">
                <div className="card-head">
                  <h2 id="verd-h">Verdicts</h2>
                  <span className="muted small">
                    {sc
                      ? `Worked: ROI above ${worked}%. Broke even: ${-lost}% to ${worked}%. Lost money: below ${-lost}%. n/a: ROI could not be calculated (${roiReason}).`
                      : "Strong: ROI 50% or more. Profitable: 0% to 50%. Loser: below 0%."}
                  </span>
                </div>
                {total > 0 && (
                  <div className="vbar" role="group" aria-label="Events by verdict. Select a segment to see those events in the scorecard.">
                    {counts.filter((c) => c.n > 0).map(({ v, n }) => (
                      <Link key={v} to={paths.scorecard(runId, `verdict=${encodeURIComponent(v)}`)} className={segClass(v)} style={{ flexGrow: n, flexBasis: 0 }} title={`Show ${v} events in the scorecard`} aria-label={`Show ${v} events in the scorecard`} />
                    ))}
                  </div>
                )}
                <div className="verdict-row">
                  {counts.map(({ v, n }) => (
                    <div key={v} className="verdict-count" data-testid={`verdict-${v}`}>
                      <span className="vc-n">
                        {sc ? <span title={`${v} events`}>{fmtInt(n)}</span> : <FactNum factId={verdictCountFact(v)} label={`${v} events`} value={n} unit="count" />}
                      </span>
                      <VerdictChip verdict={v} />
                      <Link to={paths.scorecard(runId, `verdict=${encodeURIComponent(v)}`)} className="small vc-link" title={`Show ${v} events in the scorecard`}>
                        View events &rarr;
                      </Link>
                    </div>
                  ))}
                </div>
              </section>

              {sc ? (
                res ? <ReadoutCard results={res} runId={runId} /> : results.status === "loading" ? <Skeleton rows={3} /> : null
              ) : o.executive_summary ? (
                <ExecSummaryCard summary={o.executive_summary} />
              ) : (
                <EmptyState title="No executive summary">The narrative step produced no summary for this run.</EmptyState>
              )}

              {sc && res && <DataQuality results={res} />}

              {!sc && o.top_recommendations.length > 0 && (
                <section className="card" aria-labelledby="top-rec-h">
                  <div className="card-head">
                    <h2 id="top-rec-h">Top recommendations</h2>
                    <Link to={paths.recommendations(runId)}>All recommendations &rarr;</Link>
                  </div>
                  <ol className="event-list top-recs">
                    {o.top_recommendations.map((c) => (
                      <li key={c.rank}>
                        <div className="el-main">
                          <span><ActionPill rule={c.rule_id} /></span>
                          <span className="el-title">{c.title}</span>
                          <span className="muted small">{c.expected_impact}</span>
                        </div>
                        <div className="el-side">
                          <ConfidenceDots confidence={c.confidence} />
                        </div>
                      </li>
                    ))}
                  </ol>
                </section>
              )}
            </>
          );
        }}
      </AsyncBoundary>

      {!sc && <section className="card" aria-labelledby="tac-h">
        <h2 id="tac-h">ROI by tactic and depth band</h2>
        <AsyncBoundary
          state={tactics}
          errorTitle="Could not load tactic response"
          skeleton={<Skeleton rows={6} height={28} label="Loading chart" />}
          isEmpty={(d) => !d || d.cells.length === 0}
          empty={<EmptyState title="No tactic results">Tactic response needs at least one analysed event.</EmptyState>}
        >
          {(t) => t && (
            <>
              <TacticChart cells={t.cells} />
              <details className="table-view">
                <summary>Table view of the chart (keyboard accessible)</summary>
                <div className="table-wrap">
                  <table className="table table-zebra">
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
      </section>}

      <AsyncBoundary
        state={scorecard}
        errorTitle="Could not load the scorecard"
        skeleton={<Skeleton rows={6} />}
        isEmpty={(d) => d.rows.length === 0}
        empty={<EmptyState title="No events to rank">Winners and losers appear once events have been analysed.</EmptyState>}
      >
        {(s) => {
          // Rank by ROI; when no event has an ROI (no margin data) rank by extra units instead.
          const byUnits = s.rows.every((r) => r.roi.value == null);
          const keyOf = (r: ScorecardRow) => (byUnits ? r.gross_incremental_units.value : r.roi.value) ?? -Infinity;
          const sorted = [...s.rows].sort((a, b) => keyOf(b) - keyOf(a));
          return (
            <div className="grid-2">
              <section className="card" aria-labelledby="win-h" data-testid="winners">
                <h2 id="win-h">{byUnits ? "Top 3 by extra units" : "Top 3 winners"}</h2>
                <EventList rows={sorted.slice(0, 3)} runId={runId} byUnits={byUnits} />
              </section>
              <section className="card" aria-labelledby="los-h" data-testid="losers">
                <h2 id="los-h">{byUnits ? "Bottom 3 by extra units" : "Top 3 losers"}</h2>
                <EventList rows={sorted.slice(-3).reverse()} runId={runId} byUnits={byUnits} />
              </section>
            </div>
          );
        }}
      </AsyncBoundary>
    </div>
  );
}
