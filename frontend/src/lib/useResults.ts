import { api } from "../api";
import type { ScorecardResults } from "../types";
import { useIsScorecard } from "./mode";
import { useAsync, type AsyncState } from "./useAsync";

/** results.json for a run (scorecard mode only; in classic mode this resolves to null without a request). */
export function useResults(runId: string): AsyncState<ScorecardResults | null> {
  const scorecard = useIsScorecard();
  return useAsync<ScorecardResults | null>(() => (scorecard ? api.results(runId) : Promise.resolve(null)), [runId, scorecard]);
}

/** Why ROI is missing for the whole run (the most common reason in results.summary), else the usual one. */
export function roiMissingReason(r: ScorecardResults | null | undefined): string {
  const counts = Object.entries(r?.summary.events_without_roi ?? {}).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
  return counts[0]?.[0] ?? "needs margin data";
}
