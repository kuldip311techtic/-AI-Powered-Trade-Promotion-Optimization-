// Mock implementation of every endpoint in docs/api_contract.md, plus the loading/empty/error simulation.
import type {
  DatasetDetail, EventDetail, FactMath, HealthOut, Issue, MappingRow, MappingUpdate, RecommendationsOut, RunList, RunOut,
  RunOverview, Scorecard, ScorecardResults, TacticResponseOut,
} from "../types";
import { ApiError } from "../errors";
import { getMockSettings } from "./control";
import {
  CARDS, EVENTS, FACTS, MAIN_RUN_ID, RUNS, eventPayload, overviewPayload, recommendationsPayload, scorecardPayload, tacticsPayload,
} from "./data";

import { resultsPayload, scorecardModeEvent, scorecardModeOverview, scorecardModeRecommendations, scorecardModeScorecard } from "./scorecard";

const isScorecard = () => getMockSettings().appMode === "scorecard";
const hasMargin = () => getMockSettings().hasMargin;
const withMode = (r: RunOut): RunOut => ({ ...r, mode: getMockSettings().appMode });

type Kind = "data" | "facts" | "upload";

/** Applies the simulated latency and error modes. Returns true when the caller should return an EMPTY result. */
async function simulate(kind: Kind = "data"): Promise<boolean> {
  const s = getMockSettings();
  if (!Number.isFinite(s.latencyMs)) await new Promise<never>(() => undefined); // loading forever
  else if (s.latencyMs > 0) await new Promise((r) => setTimeout(r, s.latencyMs));
  if (s.mode === "error") throw new ApiError(500, "Simulated server error (mock mode: error)");
  if (s.mode === "math_error" && kind === "facts") throw new ApiError(500, "Simulated fact lookup failure (mock mode: math_error)");
  if (s.mode === "upload_error" && kind === "upload") throw new ApiError(422, "Simulated: could not read the uploaded file (mock mode: upload_error)");
  return s.mode === "empty" && kind === "data";
}

const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));
const runById = (id: string): RunOut => {
  const r = RUNS.find((x) => x.id === id) ?? createdRuns.find((x) => x.id === id);
  if (!r) throw new ApiError(404, `Run ${id} not found`);
  return r;
};
const createdRuns: RunOut[] = [];
const hasResults = (r: RunOut) => r.status === "completed" && r.n_events > 0;

export async function health(): Promise<HealthOut> {
  await simulate();
  return { status: "ok", version: "0.1.0", database: "ok", tenant_id: "00000000-0000-0000-0000-000000000001", engine_version: "1.0", llm_mode: "template", mode: getMockSettings().appMode };
}

// ---------- datasets ----------
interface Col { canonical: string; required: boolean; aliases: string[] }
const SCHEMA: Record<string, Col[]> = {
  sales: [
    { canonical: "week_ending", required: true, aliases: ["Week Ending Date"] },
    { canonical: "sku", required: true, aliases: ["UPC/Item"] },
    { canonical: "retailer", required: true, aliases: ["Retailer Name"] },
    { canonical: "units", required: true, aliases: ["Units Sold"] },
    { canonical: "revenue", required: true, aliases: ["Dollar Sales"] },
    { canonical: "avg_price", required: false, aliases: ["Avg Retail Price"] },
    { canonical: "acv", required: false, aliases: [] },
  ],
  promotions: [
    { canonical: "event_code", required: true, aliases: ["Promo ID"] },
    { canonical: "sku", required: true, aliases: ["UPC/Item"] },
    { canonical: "retailer", required: true, aliases: ["Retailer Name"] },
    { canonical: "tactic", required: true, aliases: ["Promo Type"] },
    { canonical: "start_date", required: true, aliases: ["Start"] },
    { canonical: "end_date", required: true, aliases: ["End"] },
    { canonical: "discount_per_unit", required: true, aliases: ["Disc per Unit"] },
    { canonical: "fixed_fee", required: false, aliases: ["Fixed Fee"] },
  ],
  products: [
    { canonical: "sku", required: true, aliases: ["UPC/Item"] },
    { canonical: "product_name", required: true, aliases: ["Item Description"] },
    { canonical: "subcategory", required: true, aliases: ["Sub-Category"] },
    { canonical: "list_price", required: true, aliases: ["List Price"] },
    { canonical: "unit_cogs", required: true, aliases: ["COGS/Unit"] },
  ],
};
const SOURCE_HEADERS: Record<string, string[]> = {
  sales: ["Week Ending Date", "UPC/Item", "Retailer Name", "Units Sold", "Dollar Sales", "Avg Retail Price", "Store Count"],
  promotions: ["Promo ID", "UPC/Item", "Retailer Name", "Promo Type", "Start", "End", "Disc per Unit", "Fixed Fee"],
  products: ["UPC/Item", "Item Description", "Sub-Category", "List Price", "COGS/Unit"],
};
const SUGGESTED_BY: Record<string, [string, number]> = {
  "Week Ending Date": ["alias", 1], "UPC/Item": ["saved", 1], "Retailer Name": ["alias", 1], "Dollar Sales": ["fuzzy", 0.86],
  "Avg Retail Price": ["fuzzy", 0.82], "Promo Type": ["alias", 1], Start: ["fuzzy", 0.74], End: ["fuzzy", 0.71], "Disc per Unit": ["fuzzy", 0.79],
  "Item Description": ["fuzzy", 0.68], "Sub-Category": ["alias", 1], "COGS/Unit": ["fuzzy", 0.77],
};

const ISSUES: Issue[] = [
  { code: "V1", severity: "warning", fix: "Duplicate row excluded; first occurrence kept", file: "sales", locator: "sku=SS4821;retailer=Mass A;week_ending=2023-05-06", message: "duplicate sku/retailer/week; first occurrence kept", handling: "exclude_row", rows_affected: 3 },
  { code: "V2", severity: "error", fix: "Rows with negative units excluded", file: "sales", locator: "sku=SS4832;retailer=Drug C;week_ending=2023-08-19", message: "units is negative", handling: "exclude_row", rows_affected: 4 },
  { code: "V3", severity: "error", fix: "Rows with an unparseable week_ending excluded", file: "sales", locator: "row 3190", message: "week_ending is not a date: '2023-13-45'", handling: "exclude_row", rows_affected: 3 },
  { code: "V4", severity: "warning", fix: "Missing weeks filled as zero-unit weeks only when the SKU was inactive; otherwise left missing and flagged", file: "sales", locator: "sku=SS4842;retailer=Drug C", message: "6 weeks missing inside the SKU's active range", handling: "flag_only", rows_affected: 6 },
  { code: "V6", severity: "info", fix: "Weeks excluded from baseline fit; events keep a flag", file: "sales", locator: "sku=SS4823;retailer=Drug C;week_ending=2023-11-04", message: "stock-out week (zero units with revenue 0)", handling: "flag_only", rows_affected: 2 },
  { code: "V8", severity: "warning", fix: "Start and end dates swapped", file: "promotions", locator: "event_code=PR-482913", message: "end_date before start_date; dates swapped", handling: "auto_fix_swap", rows_affected: 1 },
  { code: "V9", severity: "error", fix: "Event excluded; no matching SKU in products", file: "promotions", locator: "event_code=PR-482970", message: "sku SS9999 not found in products", handling: "exclude_row", rows_affected: 3 },
  { code: "V10", severity: "warning", fix: "Raw tactic mapped to Other", file: "promotions", locator: "event_code=PR-482975", message: "unrecognised tactic 'Loyalty Boost'", handling: "map_to_other", rows_affected: 2 },
  { code: "V11", severity: "info", fix: "None needed; flagged on the event", file: "promotions", locator: "event_code=PR-482940", message: "overlaps another promotion on the same retailer", handling: "flag_only", rows_affected: 1 },
  { code: "V5", severity: "error", fix: "Product excluded; list price must be greater than unit cost", file: "products", locator: "sku=SS4850", message: "list_price 2.10 < unit_cogs 2.45", handling: "exclude_row", rows_affected: 2 },
];

interface Stored { detail: DatasetDetail; draft: Record<string, Record<string, string>>; nFiles: number }
const datasets = new Map<string, Stored>();

function buildMapping(file: string, chosen: Record<string, string> | null): MappingRow[] {
  return SCHEMA[file].map((c) => {
    if (chosen) {
      const src = chosen[c.canonical] ?? "";
      return { canonical: c.canonical, required: c.required, source_column: src || null, score: src ? 1 : 0, suggested_by: src ? "manual" : "none" };
    }
    // First pass: the engine suggests everything except the required `units` column (so the demo has something to fix)
    const alias = c.aliases[0];
    if (c.canonical === "units") return { canonical: c.canonical, required: true, source_column: null, score: 0, suggested_by: "none" };
    if (!alias) return { canonical: c.canonical, required: c.required, source_column: null, score: 0, suggested_by: "none" };
    const [by, score] = SUGGESTED_BY[alias] ?? ["alias", 1];
    return { canonical: c.canonical, required: c.required, source_column: alias, score, suggested_by: by };
  });
}

function validate(id: string, name: string, chosen: Record<string, Record<string, string>> | null, created_at: string): DatasetDetail {
  const mapping: Record<string, MappingRow[]> = {};
  const unmapped: Record<string, string[]> = {};
  const missing: Issue[] = [];
  for (const file of Object.keys(SCHEMA)) {
    mapping[file] = buildMapping(file, chosen?.[file] ?? null);
    const used = new Set(mapping[file].map((m) => m.source_column).filter(Boolean) as string[]);
    unmapped[file] = SOURCE_HEADERS[file].filter((h) => !used.has(h));
    mapping[file].filter((m) => m.required && !m.source_column).forEach((m) =>
      missing.push({ code: "V12", severity: "error", fix: `Map a source column to '${m.canonical}' and re-validate`, file, locator: `column=${m.canonical}`, message: `required column '${m.canonical}' is not mapped`, handling: "blocked", rows_affected: 0 }));
  }
  if (missing.length) {
    return { id, name, status: "needs_mapping", created_at, row_accounting: {}, summary: null, mapping, unmapped_source_columns: unmapped, issues: missing };
  }
  const bad = getMockSettings().badReconciliation;
  const issueCounts: Record<string, number> = {};
  ISSUES.forEach((i) => (issueCounts[i.code] = (issueCounts[i.code] ?? 0) + i.rows_affected));
  return {
    id, name, status: "validated", created_at,
    row_accounting: {
      sales: { input: 7493, loaded: bad ? 7480 : 7483, excluded: 10 },
      promotions: { input: 45, loaded: 40, excluded: 5 },
      products: { input: 11, loaded: 9, excluded: 2 },
    },
    summary: { n_skus: 9, n_retailers: 4, n_events: 40, n_weeks: 104, week_min: "2023-01-07", week_max: "2024-12-28", issue_counts: issueCounts },
    mapping, unmapped_source_columns: unmapped, issues: clone(ISSUES),
  };
}

export async function uploadDataset(files: File[], name?: string): Promise<DatasetDetail> {
  await simulate("upload");
  if (!files.length) throw new ApiError(422, "No files were uploaded");
  const id = crypto.randomUUID();
  const detail = validate(id, name?.trim() || files[0].name.replace(/\.[^.]+$/, ""), null, new Date().toISOString());
  datasets.set(id, { detail, draft: {}, nFiles: files.length });
  return clone(detail);
}

export async function getDataset(id: string): Promise<DatasetDetail> {
  await simulate();
  const d = datasets.get(id);
  if (!d) throw new ApiError(404, `Dataset ${id} not found (mock datasets are kept in memory and reset on page reload)`);
  return clone(d.detail);
}

export async function putMapping(id: string, body: MappingUpdate): Promise<DatasetDetail> {
  await simulate("upload");
  const d = datasets.get(id);
  if (!d) throw new ApiError(404, `Dataset ${id} not found`);
  d.detail = validate(id, d.detail.name, body.mapping, d.detail.created_at);
  return clone(d.detail);
}

// ---------- runs ----------
export async function createRun(datasetId: string): Promise<RunOut> {
  await simulate("upload");
  const d = datasets.get(datasetId);
  if (!d) throw new ApiError(404, `Dataset ${datasetId} not found`);
  if (d.detail.status !== "validated") throw new ApiError(409, "Dataset is not validated; fix the mapping and re-validate first");
  const now = new Date();
  const run: RunOut = {
    id: crypto.randomUUID(), dataset_id: datasetId, dataset_name: d.detail.name, status: "completed", engine_version: "1.0",
    created_at: now.toISOString(), started_at: now.toISOString(), finished_at: new Date(now.getTime() + 48200).toISOString(),
    duration_s: 48.2, message: null, n_events: EVENTS.length, llm_cost_usd: 0.0412,
  };
  createdRuns.unshift(run);
  return clone(withMode(run));
}

export async function listRuns(): Promise<RunList> {
  const empty = await simulate();
  if (empty) return { runs: [] };
  return clone({ runs: [...createdRuns, ...RUNS].map(withMode) });
}

export async function getRun(runId: string): Promise<RunOverview> {
  const empty = await simulate();
  const run = runById(runId);
  if (empty || !hasResults(run)) {
    return { run: clone(withMode(run)), headline: {}, verdict_counts: {}, executive_summary: null, top_recommendations: [] };
  }
  return clone(isScorecard() ? scorecardModeOverview(withMode(run), hasMargin()) : { ...overviewPayload(withMode(run)) });
}

export async function getScorecard(runId: string): Promise<Scorecard> {
  const empty = await simulate();
  const run = runById(runId);
  if (empty || !hasResults(run)) return { run_id: runId, rows: [] };
  return clone(isScorecard() ? scorecardModeScorecard(runId, hasMargin()) : scorecardPayload(runId));
}

export async function getEvent(runId: string, eventId: string): Promise<EventDetail> {
  await simulate();
  runById(runId);
  const e = isScorecard() ? scorecardModeEvent(eventId, hasMargin()) : eventPayload(eventId);
  if (!e) throw new ApiError(404, `Event ${eventId} not found`);
  return clone(e);
}

export async function getTactics(runId: string): Promise<TacticResponseOut> {
  const empty = await simulate();
  const run = runById(runId);
  return empty || !hasResults(run) ? { run_id: runId, cells: [] } : clone(tacticsPayload(runId));
}

export async function getRecommendations(runId: string): Promise<RecommendationsOut> {
  const empty = await simulate();
  const run = runById(runId);
  if (empty || !hasResults(run)) return { run_id: runId, mode: "template", grounding_ok: true, executive_summary: null, cards: [], shortlist: [] };
  return clone(isScorecard() ? scorecardModeRecommendations(runId) : recommendationsPayload(runId));
}

/** GET /api/runs/{id}/results.json: scorecard mode only (404 in classic mode, like the backend). */
export async function results(runId: string): Promise<ScorecardResults> {
  const empty = await simulate();
  const run = runById(runId);
  if (!isScorecard()) throw new ApiError(404, "this run has no results JSON (scorecard mode only)");
  const r = resultsPayload(runId, hasMargin());
  if (empty || !hasResults(run)) return { ...r, events: [], cuts: { by_tactic: [], by_depth_band: [], by_sku: [] }, readout: null };
  return clone(r);
}

export async function getFact(runId: string, factId: string): Promise<FactMath> {
  await simulate("facts");
  runById(runId);
  const f = FACTS.get(factId);
  if (!f) throw new ApiError(404, `Fact ${factId} not found`);
  return clone(f);
}

export const MOCK_DEFAULT_RUN = MAIN_RUN_ID;
export const MOCK_CARD_COUNT = CARDS.length;
