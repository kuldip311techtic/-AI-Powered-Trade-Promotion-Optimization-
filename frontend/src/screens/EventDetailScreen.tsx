import { useContext, useState } from "react";
import { api } from "../api";
import { VerdictChip } from "../components/Badges";
import { WaterfallChart } from "../components/charts/WaterfallChart";
import { WeeklyChart } from "../components/charts/WeeklyChart";
import { Num, RunContext, useMath } from "../components/MathPanel";
import { AsyncBoundary, EmptyState, ErrorState, PageHead, Skeleton, SkeletonTiles } from "../components/States";
import { formatValue, fmtDate } from "../lib/format";
import { Link, paths } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import type { EventDetail, FactMath, Metric } from "../types";

function MethodBadge({ method }: { method: string }) {
  const fallback = method === "fallback_median";
  return (
    <span
      className={`chip ${fallback ? "method-fallback" : "method-reg"}`}
      title={fallback ? "Fewer than 26 clean weeks: baseline is the median of the nearest 8 clean weeks x subcategory seasonal index" : "Log-linear regression: trend + seasonality + holiday + regular price, fit on clean weeks"}
    >
      Baseline method: {fallback ? "fallback median" : method}
    </span>
  );
}

/** One formula with its inputs; every input with a fact_id is itself clickable. */
function FormulaBlock({ fact }: { fact: FactMath }) {
  const { open } = useMath();
  return (
    <div className="formula-block">
      <p className="formula">{fact.formula}</p>
      {fact.inputs.length > 0 && (
        <table className="math-table">
          <caption className="sr-only">Inputs to {fact.label}</caption>
          <tbody>
            {fact.inputs.map((i, idx) => {
              const text = formatValue(i.value, i.unit);
              return (
                <tr key={`${i.name}-${idx}`}>
                  <th scope="row">{i.name}</th>
                  <td className="r">
                    {i.fact_id ? (
                      <button type="button" className="num" onClick={() => open(i.fact_id as string)} aria-label={`${i.name}: ${text}. Show the math`}>
                        {text}
                      </button>
                    ) : (
                      text
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <ol className="steps">
        {fact.steps.map((s, i) => (
          <li key={i}>{s}</li>
        ))}
      </ol>
    </div>
  );
}

function LazyMath({ metric, defaultOpen = false }: { metric: Metric; defaultOpen?: boolean }) {
  const runId = useContext(RunContext)!;
  const [opened, setOpened] = useState(defaultOpen);
  return (
    <details open={defaultOpen} onToggle={(e) => (e.currentTarget as HTMLDetailsElement).open && setOpened(true)} className="math-item">
      <summary>
        <span>{metric.label}</span> <span className="math-sum-val">{formatValue(metric.value, metric.unit)}</span>
      </summary>
      {opened && <MathLoader runId={runId} factId={metric.fact_id} />}
    </details>
  );
}

function MathLoader({ runId, factId }: { runId: string; factId: string }) {
  const state = useAsync(() => api.getFact(runId, factId), [runId, factId]);
  if (state.status === "loading") return <Skeleton rows={3} label="Loading the math" />;
  if (state.status === "error") return <ErrorState error={state.error} onRetry={state.reload} title="Could not load the math" />;
  return <FormulaBlock fact={state.data!} />;
}

/** The pair confidence has no fact id in the API yet; the units-lost number beside it opens the math for the pair. */
const CONF_TITLE = "Pair confidence (0 to 1). No separate fact yet: open Units lost for the underlying math";

function Detail({ e }: { e: EventDetail }) {
  const { open } = useMath();
  const m = e.metrics;
  const tiles: Metric[] = [m.baseline_units, m.gross_incremental_units, m.lift_pct, m.post_promo_dip_units, m.cannibalized_units, m.net_units, m.trade_spend, m.incremental_margin];
  return (
    <>
      <section className="card">
        <div className="row between wrap" style={{ marginBottom: 16, alignItems: "flex-start" }}>
          <div>
            <h2 className="event-title">
              {e.event_code} <span className="muted">&middot; {e.sku} at {e.retailer}</span>
            </h2>
            <p className="muted" style={{ margin: "4px 0 0" }}>
              {e.tactic}
              {e.tactic_raw && e.tactic_raw !== e.tactic ? ` (source label "${e.tactic_raw}")` : ""} &middot; {fmtDate(e.start_date)} to {fmtDate(e.end_date)}
            </p>
          </div>
          <div className="row gap-s wrap">
            <VerdictChip verdict={e.verdict} />
            <MethodBadge method={e.baseline_method} />
            <button type="button" className="chip chip-link" onClick={() => open(m.post_promo_dip_units.fact_id)} title="Residual standard deviation of the baseline fit; the dip noise band is 1.5 x this. Click for the math.">
              {e.residual_std == null ? "Residual std n/a" : `Residual std ${e.residual_std.toFixed(2)} (log scale)`}
            </button>
          </div>
        </div>
        <div className="event-top" data-testid="event-metrics">
          <div className="roi-tile">
            <div className="tile-label">{m.roi.label}</div>
            <div className="tile-value"><Num metric={m.roi} /></div>
            <VerdictChip verdict={e.verdict} />
          </div>
          <div className="tiles tiles-9">
            {tiles.map((t) => (
              <div className="tile" key={t.fact_id}>
                <div className="tile-label">{t.label}</div>
                <div className="tile-value sm"><Num metric={t} /></div>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="card" aria-labelledby="wk-h">
        <h2 id="wk-h">Actual vs baseline by week</h2>
        {e.weekly.length === 0 ? <EmptyState title="No weekly data">No weekly series was returned for this event.</EmptyState> : <WeeklyChart weekly={e.weekly} />}
      </section>

      <section className="card" aria-labelledby="wf-h">
        <h2 id="wf-h">From baseline to net result (units)</h2>
        <WaterfallChart metrics={m} />
        <p className="muted small">
          Net incremental units = gross - cannibalized - dip = <Num metric={m.net_units} />. The last bar adds that net to the baseline.
        </p>
      </section>

      <section className="card" aria-labelledby="math-h">
        <h2 id="math-h">Show the math</h2>
        <p className="muted">Open any line for its formula and inputs. Click an input to drill into how it was computed.</p>
        <div className="math-list">
          <LazyMath metric={m.roi} defaultOpen />
          <LazyMath metric={m.incremental_margin} />
          <LazyMath metric={m.trade_spend} />
          <LazyMath metric={m.net_units} />
          <LazyMath metric={m.gross_incremental_units} />
          <LazyMath metric={m.lift_pct} />
          <LazyMath metric={m.post_promo_dip_units} />
          <LazyMath metric={m.cannibalized_units} />
          <LazyMath metric={m.baseline_units} />
        </div>
      </section>

      <div className="grid-2">
        <section className="card" aria-labelledby="can-h">
          <h2 id="can-h">Cannibalized SKUs</h2>
          {e.cannibal_pairs.length === 0 ? (
            <EmptyState title="No cannibalization detected">No same-subcategory SKU at this retailer lost sales beyond its noise band during this event.</EmptyState>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Victim SKU</th>
                    <th scope="col" className="r">Units lost</th>
                    <th scope="col" className="r">Pair confidence</th>
                  </tr>
                </thead>
                <tbody>
                  {e.cannibal_pairs.map((p) => (
                    <tr key={p.victim_sku}>
                      <th scope="row">
                        {p.victim_name}
                        <div className="muted small">{p.victim_sku}</div>
                      </th>
                      <td className="r"><Num metric={p.cannibalized_units} /></td>
                      <td className="r">
                        <span className="meter" title={CONF_TITLE} role="img" aria-label={`Confidence ${p.confidence.toFixed(2)} out of 1`}>
                          <span style={{ width: `${Math.round(p.confidence * 100)}%` }} />
                        </span>{" "}
                        <span title={CONF_TITLE}>{p.confidence.toFixed(2)}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
        <section className="card" aria-labelledby="flag-h">
          <h2 id="flag-h">Data flags</h2>
          {e.flags.length === 0 ? (
            <EmptyState title="No data flags">No validation issue touched this event's weeks.</EmptyState>
          ) : (
            <ul className="flag-list">
              {e.flags.map((f) => (
                <li key={f}><span aria-hidden="true">&#9873;</span> {f}</li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </>
  );
}

export function EventDetailScreen({ runId, eventId }: { runId: string; eventId: string }) {
  const state = useAsync(() => api.getEvent(runId, eventId), [runId, eventId]);
  return (
    <div className="stack">
      <p className="breadcrumb"><Link to={paths.scorecard(runId)}>&larr; Back to the scorecard</Link></p>
      <PageHead title="Event detail" sub="Baseline, lift, cannibalization and ROI for one promotion event." />
      <AsyncBoundary
        state={state}
        errorTitle="Could not load the event"
        skeleton={<><SkeletonTiles n={5} /><Skeleton rows={8} height={20} /></>}
      >
        {(e) => <Detail e={e} />}
      </AsyncBoundary>
    </div>
  );
}
