// Scorecard-mode flavour of the mock data (docs/api_contract.md section 13), derived from the same synthetic events as the
// classic mock. By default the data has NO margin (ROI is null, verdict "n/a", readout from the template); the dev toolbar's
// "Has margin data" switch turns ROI on so the Worked / Broke even / Lost money labels can be seen too.
import type {
  CutRow, EventDetail, Metric, RecommendationsOut, ResultsEvent, RunOverview, Scorecard, ScorecardResults, ScorecardRow, Verdict,
} from "../types";
import { fmtInt, fmtPct, fmtUsd } from "../lib/format";
import { EVENTS, FACTS, eventPayload, overviewPayload, scorecardPayload, type Evt } from "./data";

const BANDS = ["<15%", "15-25%", ">25%"];
const bandOf = (d: number) => (d < 15 ? "<15%" : d <= 25 ? "15-25%" : ">25%");
const NEEDS_MARGIN = "needs margin data";
const mean = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0);
const sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0);

export function scorecardVerdict(roi: number | null): Verdict {
  if (roi == null) return "n/a";
  return roi > 0.2 ? "Worked" : roi >= -0.2 ? "Broke even" : "Lost money";
}

const roiOf = (e: Evt, margin: boolean) => (margin ? e.roi : null);

function cut(events: Evt[], keyOf: (e: Evt) => string, margin: boolean): Map<string, CutRow & { key: string }> {
  const groups = new Map<string, Evt[]>();
  events.forEach((e) => groups.set(keyOf(e), [...(groups.get(keyOf(e)) ?? []), e]));
  const out = new Map<string, CutRow & { key: string }>();
  groups.forEach((g, key) => {
    out.set(key, {
      key, rank: 0, n_events: g.length, avg_lift_pct: mean(g.map((e) => e.lift)), total_incremental_units: sum(g.map((e) => e.gross)),
      avg_incremental_units: mean(g.map((e) => e.gross)), avg_roi: margin ? mean(g.map((e) => e.roi)) : null,
      total_spend: sum(g.map((e) => e.spend)), low_evidence: g.length < 2, limited_baseline_events: g.filter((e) => e.method === "fallback_median").length,
    });
  });
  return out;
}

function ranked(rows: (CutRow & { key: string })[], field: "tactic" | "depth_band" | "sku", margin: boolean, keepOrder = false): CutRow[] {
  const sorted = [...rows].sort((a, b) =>
    margin ? (b.avg_roi ?? -Infinity) - (a.avg_roi ?? -Infinity)
      : b.total_incremental_units - a.total_incremental_units || (b.avg_lift_pct ?? 0) - (a.avg_lift_pct ?? 0));
  const rank = new Map(sorted.map((r, i) => [r.key, i + 1]));
  return (keepOrder ? rows : sorted).map(({ key, ...r }) => ({ [field]: key, ...r, rank: rank.get(key)! }) as CutRow);
}

// ---- fact ids for results.json (summary.fact_ids, events[].fact_ids, cuts.*[].fact_ids) and the facts behind them ----
// Same id scheme as the backend (backend/app/engine/scorecard.py): sum:*, cut:{field}:{key}:{metric}, evt:{code}:{suffix}.
const tok = (k: string) => (k.length <= 24 ? k : `${k.slice(0, 16)}~${k.length.toString(16).padStart(6, "0")}`);
type Inp = { name: string; value: number; unit: Metric["unit"]; fact_id: string | null };
const inp = (name: string, value: number, unit: Metric["unit"], fact_id: string | null = null): Inp => ({ name, value, unit, fact_id });
function addFact(fact_id: string, label: string, value: number, unit: Metric["unit"], formula: string, inputs: Inp[], steps: string[]) {
  FACTS.set(fact_id, { fact_id, label, value, unit, formula, inputs, steps });
}
const evtFact = (e: Evt, suffix: string) => `evt:${e.code}:${suffix}`;
const EVENT_FIELD_SUFFIX: Record<string, string> = {
  depth_pct: "depth", baseline_units: "baseline_units", actual_units: "promo_week_units", incremental_units: "gross",
  lift_pct: "lift_pct", trade_spend: "trade_spend", incremental_margin: "incremental_margin", roi: "roi",
};

function eventFactIds(e: ResultsEvent): Record<string, string> {
  const out: Record<string, string> = {};
  Object.entries(EVENT_FIELD_SUFFIX).forEach(([field, suffix]) => {
    if ((e as unknown as Record<string, unknown>)[field] != null) out[field] = `evt:${e.event_code}:${suffix}`;
  });
  return out;
}

function registerCutFacts(rows: CutRow[], field: "tactic" | "depth_band" | "sku", keyOf: (e: Evt) => string, margin: boolean) {
  rows.forEach((r) => {
    const key = String(r[field]);
    const g = EVENTS.filter((e) => keyOf(e) === key);
    const pre = `cut:${field}:${tok(key)}`;
    const ids: Record<string, string> = {};
    const add = (m: string, label: string, value: number | null, unit: Metric["unit"], formula: string, inputs: Inp[], steps: string[]) => {
      if (value == null) return;
      ids[m] = `${pre}:${m}`;
      addFact(`${pre}:${m}`, `${key}: ${label}`, value, unit, formula, inputs, steps);
    };
    const evIn = [inp("Events", g.length, "count", `${pre}:n_events`)];
    add("n_events", "Events", g.length, "count", "Events in this group", [], [`${g.length} events`]);
    add("avg_lift_pct", "Average lift", r.avg_lift_pct, "pct", "Average lift = mean of the group's event lifts",
      g.map((e) => inp(`Lift ${e.code}`, e.lift, "pct", evtFact(e, "lift_pct"))), [`Mean of ${g.length} lifts = ${fmtPct(r.avg_lift_pct ?? 0)}`]);
    add("total_incremental_units", "Extra units", r.total_incremental_units, "units", "Extra units = sum of the group's incremental units",
      g.map((e) => inp(`Extra units ${e.code}`, e.gross, "units", evtFact(e, "gross"))), [`Sum of ${g.length} events = ${fmtInt(r.total_incremental_units)}`]);
    add("avg_incremental_units", "Extra units per event", r.avg_incremental_units, "units", "Extra units per event = total extra units / events",
      [inp("Extra units", r.total_incremental_units, "units", `${pre}:total_incremental_units`), ...evIn], [`${fmtInt(r.total_incremental_units)} / ${g.length} = ${fmtInt(r.avg_incremental_units)}`]);
    add("avg_roi", "ROI", margin ? r.avg_roi : null, "ratio", "ROI = (sum of incremental margin - sum of spend) / sum of spend, over events with a margin and a spend figure",
      g.map((e) => inp(`ROI ${e.code}`, e.roi, "ratio", evtFact(e, "roi"))), [`Mean ROI of ${g.length} events`]);
    add("total_spend", "Trade spend", r.total_spend ?? null, "usd", "Trade spend = sum of the group's recorded spend",
      g.map((e) => inp(`Spend ${e.code}`, e.spend, "usd", evtFact(e, "trade_spend"))), [`Sum of ${g.length} events`]);
    r.fact_ids = ids;
  });
}

const citeOf = (c: CutRow): string[] => ["avg_lift_pct", "total_incremental_units", "n_events"].map((k) => c.fact_ids?.[k]).filter((x): x is string => !!x);

export function resultsPayload(runId: string, margin: boolean): ScorecardResults {
  const events: ResultsEvent[] = EVENTS.map((e) => {
    const roi = roiOf(e, margin);
    return {
      event_code: e.code, sku: e.sku, retailer: e.ret, subcategory: e.sub, tactic: e.tactic, start: e.start, end: e.end, n_weeks: e.nWeeks,
      depth_pct: e.depth, depth_band: bandOf(e.depth), baseline_units: e.baselineUnits, actual_units: e.promoUnits, incremental_units: e.gross,
      lift_pct: e.lift, trade_spend: e.spend, incremental_margin: margin ? e.im : null, roi, roi_reason: roi == null ? NEEDS_MARGIN : null,
      verdict: scorecardVerdict(roi), margin_source: margin ? "list_price_minus_cogs" : "none", baseline_method: e.method,
      n_clean_weeks: e.method === "regression" ? 97 : 14, limited_baseline: e.method === "fallback_median", flags: e.flags,
    };
  });
  const byTactic = ranked([...cut(EVENTS, (e) => e.tactic, margin).values()], "tactic", margin);
  const depthMap = cut(EVENTS, (e) => bandOf(e.depth), margin);
  const byDepth = ranked(BANDS.filter((b) => depthMap.has(b)).map((b) => depthMap.get(b)!), "depth_band", margin, true);
  const bySku = ranked([...cut(EVENTS, (e) => e.sku, margin).values()], "sku", margin);
  const verdictCounts: Record<string, number> = {};
  events.forEach((e) => (verdictCounts[e.verdict] = (verdictCounts[e.verdict] ?? 0) + 1));
  events.forEach((e) => {
    e.fact_ids = eventFactIds(e);
    const ev = EVENTS.find((x) => x.code === e.event_code)!;
    // the results.json events carry actual units: register its fact (the classic mock has no such fact)
    addFact(evtFact(ev, "promo_week_units"), "Actual units in promo weeks", ev.promoUnits, "units", "Actual units = sum of the units sold over the promo weeks",
      ev.promoActual.map((v, i) => inp(`Promo week ${i + 1}`, v, "units")), [`Sum of actual units = ${fmtInt(ev.promoUnits)}`]);
  });
  registerCutFacts(byTactic, "tactic", (e) => e.tactic, margin);
  registerCutFacts(byDepth, "depth_band", (e) => bandOf(e.depth), margin);
  registerCutFacts(bySku, "sku", (e) => e.sku, margin);
  const totalUnits = sum(EVENTS.map((e) => e.gross));
  const avgLift = mean(EVENTS.map((e) => e.lift));
  const spend = sum(EVENTS.map((e) => e.spend));
  const lowEv = [...byTactic, ...byDepth, ...bySku].filter((c) => c.low_evidence).length;
  const limited = events.filter((e) => e.limited_baseline).length;
  const roi = margin ? (sum(EVENTS.map((e) => e.im)) - spend) / spend : null;
  const totalBase = sum(EVENTS.map((e) => e.baselineUnits));
  const overallLift = (totalUnits / totalBase) * 100;
  const nSkus = new Set(EVENTS.map((e) => e.sku)).size;
  const sumFacts: Record<string, string> = {};
  const addSum = (k: string, label: string, value: number | null, unit: Metric["unit"], formula: string, inputs: Inp[], steps: string[]) => {
    if (value == null) return;
    sumFacts[k] = `sum:${k}`;
    addFact(`sum:${k}`, label, value, unit, formula, inputs, steps);
  };
  addSum("n_events", "Promotions analysed", events.length, "count", "Promotions analysed = one event per run of consecutive promo weeks for a SKU", [], [`${events.length} events`]);
  addSum("n_skus", "SKUs with promotions", nSkus, "count", "SKUs with promotions = distinct SKUs among the events", [inp("Promotions", events.length, "count", "sum:n_events")], [`${nSkus} SKUs`]);
  addSum("total_incremental_units", "Extra units sold in promo weeks", totalUnits, "units", "Extra units = sum of every event's incremental units",
    EVENTS.map((e) => inp(`Extra units ${e.code}`, e.gross, "units", evtFact(e, "gross"))), [`Sum of ${events.length} events = ${fmtInt(totalUnits)}`]);
  addSum("avg_lift_pct", "Average lift per promotion", avgLift, "pct", "Average lift = mean of the events' lift %",
    EVENTS.map((e) => inp(`Lift ${e.code}`, e.lift, "pct", evtFact(e, "lift_pct"))), [`Mean of ${events.length} lifts = ${fmtPct(avgLift)}`]);
  addSum("overall_lift_pct", "Overall lift (all promo weeks together)", overallLift, "pct", "Overall lift = total incremental units / total baseline units",
    [inp("Extra units", totalUnits, "units", "sum:total_incremental_units"), inp("Baseline units", totalBase, "units")], [`${fmtInt(totalUnits)} / ${fmtInt(totalBase)} = ${fmtPct(overallLift)}`]);
  addSum("total_spend", "Trade spend on record", spend, "usd", "Trade spend on record = sum of the events that have a spend figure",
    EVENTS.map((e) => inp(`Spend ${e.code}`, e.spend, "usd", evtFact(e, "trade_spend"))), [`Sum of ${events.length} events`]);
  addSum("roi", "Return on trade spend", roi, "ratio", "ROI = (sum of incremental margin - sum of trade spend) / sum of trade spend, over events that have both",
    [inp("Incremental margin", sum(EVENTS.map((e) => e.im)), "usd"), inp("Trade spend", spend, "usd", "sum:total_spend")],
    [`(${fmtUsd(sum(EVENTS.map((e) => e.im)))} - ${fmtUsd(spend)}) / ${fmtUsd(spend)} = ${fmtPct((roi ?? 0) * 100)}`]);
  const verdictLabels: Record<string, string> = { worked: "Worked", broke_even: "Broke even", lost: "Lost money", unrated: "n/a" };
  Object.entries(verdictLabels).forEach(([k, lab]) =>
    addFact(`sum:verdict:${k}`, `Promotions rated '${lab}'`, verdictCounts[lab] ?? 0, "count",
      `Promotions rated '${lab}'. ROI above 20% = Worked, between -20% and 20% = Broke even, below -20% = Lost money; no ROI = not rated`, [], [`${lab}: ${verdictCounts[lab] ?? 0} events`]));
  const caveats: ScorecardResults["caveats"] = [];
  if (!margin) caveats.push({ id: "needs_margin_data", text: "ROI is not shown because this data has no margin per unit (needs margin data). Groups are ranked by extra units and lift instead.", fact_ids: [] });
  if (lowEv > 0) caveats.push({ id: "low_evidence", text: `${lowEv} of the groupings below rest on fewer than 2 events, so treat them as low evidence.`, fact_ids: [] });
  if (limited > 0) caveats.push({ id: "limited_baseline", text: `${limited} events have fewer clean weeks than the baseline needs, so their extra-units figures are less certain.`, fact_ids: [] });
  const t = byTactic[0];
  const d = [...byDepth].sort((a, b) => a.rank - b.rank)[0];
  const s = bySku[0];
  const line = (what: string, c: CutRow, key: string) =>
    `${what}${margin ? ", ranked by return on trade spend" : ", ranked by extra units and lift"}: ${key}: ${fmtPct(c.avg_lift_pct ?? 0)} average lift and ${fmtInt(c.total_incremental_units)} extra units across ${c.n_events} events.`;
  return {
    schema: "scorecard_results_v1", mode: "scorecard", run_id: runId,
    settings: {
      verdicts: { worked_above: 0.2, lost_below: -0.2, labels: { worked: "Worked", broke_even: "Broke even", lost: "Lost money", unrated: "n/a" } },
      depth_bands: BANDS, low_evidence_below_events: 2, margin_sources: { [margin ? "list_price_minus_cogs" : "none"]: events.length },
    },
    units: { lift_pct: "percent (25.3 = 25.3%)", roi: "ratio (0.2 = 20%); null when margin or spend is missing" },
    summary: {
      n_events: events.length, n_skus: nSkus, total_incremental_units: totalUnits, avg_lift_pct: avgLift,
      overall_lift_pct: overallLift, fact_ids: sumFacts,
      total_spend: spend, roi, roi_available: margin, ranking_basis: margin ? "roi" : "incremental_units_and_lift",
      verdict_counts: verdictCounts, events_without_roi: { [NEEDS_MARGIN]: margin ? 0 : events.length },
    },
    events,
    cuts: { by_tactic: byTactic, by_depth_band: byDepth, by_sku: bySku },
    baseline: { method_counts: { regression: events.length - limited, fallback_median: limited }, events_with_limited_baseline: limited },
    data_quality: {
      warnings: [
        { code: "V1", severity: "warning", message: "duplicate sku/retailer/week; first occurrence kept", issues: 1, rows_affected: 3, handling: "exclude_row" },
        { code: "V3", severity: "error", message: "SKU not in products", issues: 2, rows_affected: 5, handling: "exclude_row" },
        ...(margin ? [] : [{ code: "V12", severity: "info" as const, message: "no unit cost in the products file", issues: 1, rows_affected: 0, handling: "flag_only" }]),
      ],
    },
    caveats,
    readout: {
      source: "template", grounding_ok: true, prompt_version: "scorecard_v1", attempts: 0, notes: ["no API key for the chosen provider: template readout (no LLM call)"],
      headline: { text: `${events.length} promotions sold ${fmtInt(totalUnits)} extra units compared with normal sales, an average lift of ${fmtPct(avgLift)} per promotion.`, fact_ids: ["sum:n_events", "sum:total_incremental_units", "sum:avg_lift_pct"] },
      takeaways: [
        { text: line("Top promo type", t, t.tactic ?? ""), fact_ids: citeOf(t) },
        { text: line("Best depth band", d, d.depth_band ?? ""), fact_ids: citeOf(d) },
        { text: line("Top SKU", s, s.sku ?? ""), fact_ids: citeOf(s) },
      ],
      try_next: [
        { text: `Try more ${t.tactic} promotions: they ranked first.`, fact_ids: [t.fact_ids?.n_events ?? "sum:n_events"] },
        { text: "Run the groupings marked low evidence a few more times before changing the plan.", fact_ids: [] },
      ],
      caveats: caveats.map((c) => ({ caveat_id: c.id, text: c.text, fact_ids: c.fact_ids })),
    },
  };
}

// ---- scorecard-mode versions of the older endpoints (no cannibalization, no R1-R6 cards, no shortlist) ----
const nullMetric = (m: Metric): Metric => ({ ...m, value: null });
const eventVerdict = (code: string, margin: boolean): Verdict => scorecardVerdict(roiOf(EVENTS.find((e) => e.code === code)!, margin));

export function scorecardModeScorecard(runId: string, margin: boolean): Scorecard {
  const rows: ScorecardRow[] = scorecardPayload(runId).rows.map((r) => ({
    ...r,
    ...(margin ? {} : { roi: nullMetric(r.roi), incremental_margin: nullMetric(r.incremental_margin) }),
    verdict: eventVerdict(r.event_code, margin),
  }));
  return { run_id: runId, rows };
}

export function scorecardModeEvent(eventId: string, margin: boolean): EventDetail | null {
  const e = eventPayload(eventId);
  if (!e) return null;
  return {
    ...e,
    cannibal_pairs: [],
    verdict: eventVerdict(e.event_code, margin),
    metrics: margin ? e.metrics : { ...e.metrics, roi: nullMetric(e.metrics.roi), incremental_margin: nullMetric(e.metrics.incremental_margin) },
  };
}

export function scorecardModeOverview(run: RunOverview["run"], margin: boolean): RunOverview {
  const base = overviewPayload(run);
  const res = resultsPayload(run.id, margin);
  const headline: RunOverview["headline"] = {
    trade_spend: base.headline.trade_spend, n_events: base.headline.n_events,
    ...(margin ? { incremental_margin: base.headline.incremental_margin, roi: base.headline.roi } : { incremental_margin: nullMetric(base.headline.incremental_margin), roi: nullMetric(base.headline.roi) }),
  };
  return { run, headline, verdict_counts: { ...res.summary.verdict_counts }, executive_summary: null, top_recommendations: [] };
}

export const scorecardModeRecommendations = (runId: string): RecommendationsOut => ({
  run_id: runId, mode: "none", grounding_ok: true, executive_summary: null, cards: [], shortlist: [],
});
