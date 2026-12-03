// Pure helpers for the one-page Scorecard (results.json -> what the page shows). No React in here.
import type { CutRow, ResultsEvent, ScorecardResults } from "../types";
import { NA, NA_ROI_REASON } from "./format";

/** Rows past this count are left out of the printed page (the print sheet says how many more there are in the app). */
export const PRINT_EVENT_ROWS = 10;
export const PRINT_CUT_ROWS = 4;

const cmpNullLast = (a: number | null | undefined, b: number | null | undefined): number => {
  const an = a == null || Number.isNaN(a);
  const bn = b == null || Number.isNaN(b);
  if (an && bn) return 0;
  if (an) return 1;
  if (bn) return -1;
  return (b as number) - (a as number); // descending
};

/** Events best first: by ROI when the run has margin data, else by extra units and then lift. Stable (ties by event code). */
export function rankEvents(r: ScorecardResults): ResultsEvent[] {
  const byRoi = r.summary.ranking_basis === "roi";
  return [...r.events].sort((a, b) => {
    const primary = byRoi
      ? cmpNullLast(a.roi, b.roi) || cmpNullLast(a.incremental_units, b.incremental_units)
      : cmpNullLast(a.incremental_units, b.incremental_units) || cmpNullLast(a.lift_pct, b.lift_pct);
    return primary || a.event_code.localeCompare(b.event_code);
  });
}

/** Plain-English reason a ROI is missing: "needs margin data" for anything about margin, else the backend's own text. */
export function roiReasonText(reason: string | null | undefined): string {
  if (!reason) return NA;
  return /margin/i.test(reason) ? NA_ROI_REASON : reason;
}

/** The reason ROI is missing for the whole run (summary tile). */
export function runRoiReason(r: ScorecardResults): string {
  const counts = Object.entries(r.summary.events_without_roi ?? {}).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
  return roiReasonText(counts[0]?.[0] ?? NA_ROI_REASON);
}

/** The text on a verdict chip: the label the backend sent; "Not rated" for the unrated label ("n/a" or empty). */
export function verdictText(verdict: string | null | undefined): string {
  return !verdict || verdict === "n/a" ? "Not rated" : verdict;
}

/** key ("worked", "broke_even", ...) -> label, from settings.verdicts.labels */
export function verdictLabels(r: ScorecardResults): Record<string, string> {
  return r.settings.verdicts?.labels ?? { worked: "Worked", broke_even: "Broke even", lost: "Lost money", unrated: "n/a" };
}

export function lowEvidenceThreshold(r: ScorecardResults): number {
  return r.settings.low_evidence_below_events ?? 2;
}

export const factOf = (ids: Record<string, string> | undefined, field: string): string | undefined => ids?.[field];

export type CutKey = "tactic" | "depth_band" | "sku";
export const CUT_LABEL: Record<CutKey, string> = { tactic: "Promo type", depth_band: "Depth band", sku: "SKU" };
export const cutKeyValue = (row: CutRow, key: CutKey): string => String(row[key] ?? "");

/** "Mar 4 - Mar 17, 2024" from ISO dates (either end may be missing). */
export function dateRange(start?: string, end?: string): string {
  const fmt = (iso: string, year: boolean) => {
    const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-US", { month: "short", day: "numeric", ...(year ? { year: "numeric" } : {}), timeZone: "UTC" });
  };
  if (!start && !end) return "-";
  if (!start || !end) return fmt((start ?? end) as string, true);
  return `${fmt(start, false)} - ${fmt(end, true)}`;
}

/** Plain-English gloss for a data-quality "handling" code. */
export function handlingText(h: string | undefined): string {
  switch (h) {
    case "exclude_row": return "rows left out";
    case "flag_only": return "kept, flagged";
    case "auto_fix_swap": return "fixed automatically";
    case "map_to_other": return "grouped under Other";
    case "blocked": return "blocks the run until fixed";
    default: return h ? h.replace(/_/g, " ") : "";
  }
}
