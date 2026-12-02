// Fact ids for counts that the API returns as plain integers (verdict_counts, n_events on tactic cells and shortlist
// rows). They follow the documented patterns in docs/api_contract.md and resolve through GET /api/runs/{id}/facts/{fact_id}.
import type { TacticCell, Verdict } from "../types";

export const verdictCountFact = (v: Verdict): string => `portfolio:n_${v.toLowerCase()}`;
export const tacticEventsFact = (c: Pick<TacticCell, "subcategory" | "tactic" | "depth_band">): string =>
  `tactic:${c.subcategory}:${c.tactic}:${c.depth_band}:n_events`;
export const shortlistEventsFact = (rank: number): string => `short:${rank}:n_events`;
