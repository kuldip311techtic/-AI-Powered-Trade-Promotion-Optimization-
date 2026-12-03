// Everything below the upload box: summary, data quality, ranked table, chart, cuts, readout, and the print sheet.
import { useMemo } from "react";
import { api } from "../../api";
import { MathPanel, RunContext, useMath } from "../../components/MathPanel";
import { AsyncBoundary, EmptyState, Skeleton, SkeletonTiles } from "../../components/States";
import { rankEvents } from "../../lib/scorecardModel";
import { setQuery, useLocation } from "../../lib/router";
import { useAsync } from "../../lib/useAsync";
import type { EventDetail, RunOut, ScorecardResults } from "../../types";
import { HowToRead } from "./HowToRead";
import { JumpNav } from "./JumpNav";
import { KeyFinding } from "./KeyFinding";
import { Cuts } from "./Cuts";
import { DataQuality } from "./DataQuality";
import { EventChartCard, type ChartView } from "./EventChartCard";
import { EventsTable } from "./EventsTable";
import { PrintSheet } from "./PrintSheet";
import { ReadoutCard } from "./ReadoutCard";
import { SummaryTiles } from "./SummaryTiles";

function Body({ runId, r, run }: { runId: string; r: ScorecardResults; run: RunOut | undefined }) {
  const { open } = useMath();
  const { query } = useLocation();
  const ranked = useMemo(() => rankEvents(r), [r]);
  // selected event: ?event=<code> in the URL (shareable), else the top-ranked one
  const wanted = query.get("event");
  const selected = ranked.find((e) => e.event_code === wanted) ?? ranked[0] ?? null;
  const rank = selected ? ranked.indexOf(selected) + 1 : null;
  const select = (code: string) => setQuery({ event: code });

  // event ids come from the run's event list (GET /scorecard rows carry event_id + event_code)
  const list = useAsync(() => api.getScorecard(runId), [runId]);
  const eventId = selected ? list.data?.rows.find((row) => row.event_code === selected.event_code)?.event_id : undefined;
  const detail = useAsync<EventDetail | null>(() => (eventId ? api.getEvent(runId, eventId) : Promise.resolve(null)), [runId, eventId]);
  const chart: ChartView =
    list.status === "loading" || (eventId != null && detail.status === "loading") ? { kind: "loading" }
    : list.status === "error" ? { kind: "error", error: list.error, retry: list.reload }
    : !eventId ? { kind: "no-id" }
    : detail.status === "error" ? { kind: "error", error: detail.error, retry: detail.reload }
    : detail.data ? { kind: "ready", detail: detail.data }
    : { kind: "loading" };

  return (
    <>
      <KeyFinding r={r} ranked={ranked} />
      <HowToRead />
      <JumpNav />
      <div id="sc-summary"><SummaryTiles r={r} /></div>
      <DataQuality r={r} />
      <div id="sc-promotions"><EventsTable r={r} ranked={ranked} selected={selected?.event_code ?? null} onSelect={select} open={open} /></div>
      <div id="sc-chart"><EventChartCard event={selected} rank={rank} view={chart} /></div>
      <Cuts r={r} />
      <ReadoutCard r={r} />
      <PrintSheet r={r} ranked={ranked} run={run} chartEvent={selected} chartDetail={chart.kind === "ready" ? chart.detail : null} />
    </>
  );
}

export function ResultsView({ runId, run }: { runId: string; run: RunOut | undefined }) {
  const state = useAsync(() => api.results(runId), [runId]);
  return (
    <RunContext.Provider value={runId}>
      <AsyncBoundary
        state={state}
        errorTitle="Could not load the results"
        skeleton={<><SkeletonTiles n={5} /><Skeleton rows={8} height={22} label="Loading the results" /></>}
        isEmpty={(d) => d.events.length === 0}
        empty={
          <EmptyState title="This run found no promotions">
            The analysis finished but no promotion events were found in the data. Check the promotion dates and SKUs in your files, then upload again.
          </EmptyState>
        }
      >
        {(r) => <Body runId={runId} r={r} run={run} />}
      </AsyncBoundary>
      <MathPanel />
    </RunContext.Provider>
  );
}
