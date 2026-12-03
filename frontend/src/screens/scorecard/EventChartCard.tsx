// Section 4: actual vs baseline by week for the selected event, promo weeks shaded.
import { WeeklyChart } from "../../components/charts/WeeklyChart";
import { EmptyState, ErrorState, Skeleton } from "../../components/States";
import { fmtInt, fmtPct } from "../../lib/format";
import { dateRange } from "../../lib/scorecardModel";
import type { EventDetail, ResultsEvent } from "../../types";

export type ChartView =
  | { kind: "loading" }
  | { kind: "error"; error: Error | undefined; retry: () => void }
  /** the event list had no id for this event code, so the weekly data cannot be fetched */
  | { kind: "no-id" }
  | { kind: "ready"; detail: EventDetail };

export function EventChartCard({ event, rank, view }: { event: ResultsEvent | null; rank: number | null; view: ChartView }) {
  return (
    <section className="card screen-only" aria-labelledby="ch-h" data-testid="chart-section">
      <div className="card-head">
        <h2 id="ch-h">Weekly sales{event ? `: ${event.sku}, ${event.tactic}` : ""}</h2>
        {event && (
          <p className="muted small" data-testid="chart-subtitle">
            {rank != null && <>Rank {rank} &middot; </>}{event.retailer} &middot; {dateRange(event.start, event.end)}
            {event.lift_pct != null && <> &middot; lift {fmtPct(event.lift_pct)}</>} &middot; {fmtInt(event.incremental_units)} extra units
          </p>
        )}
      </div>
      <p className="muted small">
        Actual units sold each week against the baseline, which is what the item would normally have sold. Shaded weeks are the promotion.
        {event?.limited_baseline && " This baseline rests on a short history, so treat the gap with care."}
      </p>
      {!event ? (
        <EmptyState title="No promotion selected">Pick a row in the table above to see its weekly sales.</EmptyState>
      ) : view.kind === "no-id" ? (
        <EmptyState title="Weekly data is not available">This promotion could not be matched to its weekly series.</EmptyState>
      ) : view.kind === "loading" ? (
        <Skeleton rows={6} height={22} label="Loading the weekly chart" />
      ) : view.kind === "error" ? (
        <ErrorState error={view.error} onRetry={view.retry} title="Could not load the weekly chart" />
      ) : view.detail.weekly.length === 0 ? (
        <EmptyState title="No weekly data">No weekly series was returned for this event.</EmptyState>
      ) : (
        <div data-testid="event-chart" data-event-code={event.event_code} role="group" aria-label={`Weekly actual and baseline units for ${event.sku}`}>
          <WeeklyChart weekly={view.detail.weekly} height={320} tableView />
        </div>
      )}
    </section>
  );
}
