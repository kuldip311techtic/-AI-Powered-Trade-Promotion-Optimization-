// TypeScript mirrors of the pydantic models in backend/app/schemas/api.py (see docs/api_contract.md).

export type Unit = "usd" | "pct" | "units" | "ratio" | "count" | "weeks";
/** Classic labels (Strong/Profitable/Loser) and scorecard labels (Worked/Broke even/Lost money), plus "n/a" when ROI is null.
 *  The backend sends a free string, so any other label must still render (see components/Badges.tsx). */
export type KnownVerdict = "Strong" | "Profitable" | "Loser" | "Worked" | "Broke even" | "Lost money" | "n/a";
export type Verdict = KnownVerdict | (string & {});
/** App-wide mode from GET /api/health (config `mode`). */
export type AppMode = "scorecard" | "classic";
export type Confidence = "High" | "Medium" | "Low";
export type Severity = "error" | "warning" | "info";

/** Every number on screen is a Metric; fact_id resolves to the "show the math" view. */
export interface Metric {
  label: string;
  /** null when the number cannot be computed (e.g. ROI without margin data): show "n/a", never 0 or NaN */
  value: number | null;
  unit: Unit;
  fact_id: string;
}

export interface FactInput {
  name: string;
  value: number;
  unit: Unit;
  /** null/absent for raw inputs that have no fact of their own */
  fact_id?: string | null;
}

export interface FactMath {
  fact_id: string;
  label: string;
  value: number;
  unit: Unit;
  formula: string;
  inputs: FactInput[];
  steps: string[];
}

export interface HealthOut {
  status: string;
  version: string;
  database: string;
  tenant_id: string;
  engine_version: string;
  llm_mode: string;
  /** absent on an older backend: treated as "classic" */
  mode?: AppMode;
}

// ---- Datasets (M1) ----
export interface RowAccounting {
  input: number;
  loaded: number;
  excluded: number;
}

export interface MappingRow {
  canonical: string;
  required: boolean;
  source_column: string | null;
  score: number;
  /** alias | saved | fuzzy | exact | none | manual (free string from the backend) */
  suggested_by: string;
}

export interface Issue {
  code: string; // V1..V13
  severity: Severity;
  fix: string;
  file: string;
  locator: string;
  message: string;
  handling: string;
  rows_affected: number;
}

export interface DatasetSummary {
  n_skus: number;
  n_retailers: number;
  n_events: number;
  n_weeks: number;
  week_min: string;
  week_max: string;
  issue_counts: Record<string, number>;
}

export interface DatasetDetail {
  id: string;
  name: string;
  /** "validated" is the only runnable status; others (e.g. needs_mapping, failed) are shown as-is */
  status: string;
  created_at: string;
  row_accounting: Record<string, RowAccounting>;
  summary: DatasetSummary | null;
  mapping: Record<string, MappingRow[]>;
  unmapped_source_columns: Record<string, string[]>;
  issues: Issue[];
}

export interface MappingUpdate {
  mapping: Record<string, Record<string, string>>;
}

// ---- Runs ----
export interface RunOut {
  id: string;
  dataset_id: string;
  dataset_name: string;
  status: string;
  engine_version: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  duration_s: number | null;
  message: string | null;
  n_events: number;
  llm_cost_usd: number | null;
  mode?: AppMode;
}

export interface RunList {
  runs: RunOut[];
}

export interface ExecutiveSummary {
  text: string;
  fact_ids: string[];
  source: "llm" | "template";
  grounding_ok: boolean;
}

export interface RecommendationCard {
  rank: number;
  rule_id: string; // R1..R6
  title: string;
  action: string;
  why: string;
  expected_impact: string;
  fact_ids: string[];
  caveats: string[];
  confidence: Confidence;
  priority: number;
  source: "llm" | "template";
  grounding_ok: boolean;
}

export interface Headline {
  trade_spend?: Metric;
  incremental_margin?: Metric;
  roi?: Metric;
  n_events?: Metric;
}

export interface RunOverview {
  run: RunOut;
  /** may be an empty object for a run whose engine produced no rows */
  headline: Headline;
  verdict_counts: Record<string, number>;
  executive_summary: ExecutiveSummary | null;
  top_recommendations: RecommendationCard[];
}

// ---- Scorecard / event detail ----
export interface ScorecardRow {
  event_id: string;
  event_code: string;
  sku: string;
  product_name: string;
  subcategory: string;
  retailer: string;
  tactic: string;
  depth: Metric;
  start_date: string;
  end_date: string;
  n_weeks: number;
  lift_pct: Metric;
  gross_incremental_units: Metric;
  net_units: Metric;
  trade_spend: Metric;
  incremental_margin: Metric;
  roi: Metric;
  verdict: Verdict;
  flags: string[];
}

export interface Scorecard {
  run_id: string;
  rows: ScorecardRow[];
}

export type WeekPhase = "clean" | "promo" | "post_promo" | string;

export interface WeeklyPoint {
  week_ending: string;
  actual_units: number;
  baseline_units: number;
  phase: WeekPhase;
}

export interface CannibalPair {
  victim_sku: string;
  victim_name: string;
  cannibalized_units: Metric;
  confidence: number;
}

export interface EventMetrics {
  baseline_units: Metric;
  gross_incremental_units: Metric;
  lift_pct: Metric;
  post_promo_dip_units: Metric;
  cannibalized_units: Metric;
  net_units: Metric;
  trade_spend: Metric;
  incremental_margin: Metric;
  roi: Metric;
}

export interface EventDetail {
  event_id: string;
  event_code: string;
  sku: string;
  retailer: string;
  tactic: string;
  tactic_raw: string;
  start_date: string;
  end_date: string;
  baseline_method: "regression" | "fallback_median" | string;
  residual_std: number | null;
  verdict: Verdict;
  metrics: EventMetrics;
  weekly: WeeklyPoint[];
  cannibal_pairs: CannibalPair[];
  flags: string[];
}

// ---- Tactic response ----
export interface TacticCell {
  subcategory: string;
  tactic: string;
  depth_band: string;
  n_events: number;
  avg_lift_pct: Metric;
  avg_roi: Metric;
  low_evidence: boolean;
}

export interface TacticResponseOut {
  run_id: string;
  cells: TacticCell[];
}

// ---- Recommendations ----
export interface ShortlistRow {
  rank: number;
  sku: string;
  retailer: string;
  tactic: string;
  depth_band: string;
  n_events: number;
  avg_roi: Metric;
  roi_min: Metric;
  roi_max: Metric;
}

export interface RecommendationsOut {
  run_id: string;
  mode: "llm" | "template" | string;
  grounding_ok: boolean;
  executive_summary: ExecutiveSummary | null;
  cards: RecommendationCard[];
  shortlist: ShortlistRow[];
}

// ---- Scorecard mode: GET /api/runs/{id}/results.json (ScorecardResults, docs/api_contract.md section 13) ----
export interface ResultsEvent {
  event_code: string;
  sku: string;
  sku_name?: string | null;
  retailer: string;
  subcategory?: string | null;
  tactic: string;
  start?: string;
  end?: string;
  n_weeks?: number;
  depth_pct: number | null;
  depth_band: string;
  baseline_units: number;
  actual_units?: number;
  incremental_units: number;
  /** a percent number: 25.3 means 25.3% */
  lift_pct: number | null;
  trade_spend: number | null;
  incremental_margin?: number | null;
  /** a ratio: 0.2 means 20%; null when margin or spend is missing */
  roi: number | null;
  roi_reason: string | null;
  verdict: Verdict;
  margin_source?: string;
  baseline_method?: string;
  n_clean_weeks?: number;
  limited_baseline: boolean;
  flags?: string[];
  /** {field_name: fact_id} for every non-null numeric field (depth_pct, baseline_units, actual_units, incremental_units,
   *  lift_pct, trade_spend, incremental_margin, roi). A null value has no fact id. */
  fact_ids?: Record<string, string>;
}

export interface CutRow {
  tactic?: string;
  depth_band?: string;
  sku?: string;
  rank: number;
  n_events: number;
  avg_lift_pct: number | null;
  total_incremental_units: number;
  avg_incremental_units: number;
  avg_roi: number | null;
  total_spend?: number | null;
  low_evidence: boolean;
  limited_baseline_events?: number;
  /** {field_name: fact_id}: n_events, avg_lift_pct, total_incremental_units, avg_incremental_units, avg_roi, total_spend */
  fact_ids?: Record<string, string>;
}

export interface ResultsSummary {
  n_events: number;
  n_skus?: number;
  total_incremental_units: number;
  avg_lift_pct: number | null;
  overall_lift_pct?: number | null;
  total_spend?: number | null;
  roi: number | null;
  roi_available: boolean;
  ranking_basis: "roi" | "incremental_units_and_lift" | string;
  verdict_counts?: Record<string, number>;
  events_without_roi?: Record<string, number>;
  /** {field_name: fact_id}: n_events, n_skus, total_incremental_units, avg_lift_pct, overall_lift_pct, total_spend, roi */
  fact_ids?: Record<string, string>;
}

export interface DataQualityWarning {
  code: string;
  severity: Severity;
  message: string;
  issues?: number;
  rows_affected?: number;
  handling?: string;
}

export interface ReadoutItem {
  text: string;
  fact_ids: string[];
}

export interface Readout {
  source: "llm" | "template" | string;
  grounding_ok: boolean;
  prompt_version?: string;
  attempts?: number;
  notes?: string[];
  headline: ReadoutItem;
  takeaways: ReadoutItem[];
  try_next: ReadoutItem[];
  caveats: (ReadoutItem & { caveat_id: string })[];
}

export interface ScorecardResults {
  schema: string;
  mode: "scorecard";
  run_id: string | null;
  engine_version?: string;
  settings: { verdicts?: { worked_above: number; lost_below: number; labels: Record<string, string> }; depth_bands?: string[]; low_evidence_below_events?: number } & Record<string, unknown>;
  units: Record<string, string>;
  summary: ResultsSummary;
  events: ResultsEvent[];
  cuts: { by_tactic: CutRow[]; by_depth_band: CutRow[]; by_sku: CutRow[] };
  baseline: { method_counts?: Record<string, number>; events_with_limited_baseline?: number; min_clean_weeks?: number } & Record<string, unknown>;
  data_quality: { warnings: DataQualityWarning[]; row_accounting?: Record<string, RowAccounting> };
  caveats: { id: string; text: string; fact_ids: string[] }[];
  readout: Readout | null;
}
