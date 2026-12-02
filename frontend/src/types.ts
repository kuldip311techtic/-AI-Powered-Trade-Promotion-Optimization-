// TypeScript mirrors of the pydantic models in backend/app/schemas/api.py (see docs/api_contract.md).

export type Unit = "usd" | "pct" | "units" | "ratio" | "count" | "weeks";
export type Verdict = "Strong" | "Profitable" | "Loser";
export type Confidence = "High" | "Medium" | "Low";
export type Severity = "error" | "warning" | "info";

/** Every number on screen is a Metric; fact_id resolves to the "show the math" view. */
export interface Metric {
  label: string;
  value: number;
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
  verdict_counts: Partial<Record<Verdict, number>>;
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
