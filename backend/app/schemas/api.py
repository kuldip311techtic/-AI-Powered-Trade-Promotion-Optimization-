"""Pydantic response schemas for the 11 API endpoints. Examples live in schemas/examples.py.

Every number shown on screen is a Metric: value + unit + fact_id (rule 13). fact_id resolves through
GET /api/runs/{run_id}/facts/{fact_id} to the "show the math" view.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Unit = Literal["usd", "pct", "units", "ratio", "count", "weeks"]
# classic: Strong | Profitable | Loser | n/a. scorecard: the labels in config scorecard.verdicts.labels
# (Worked | Broke even | Lost money | n/a by default), so this is a plain string.
Verdict = str
Confidence = Literal["High", "Medium", "Low"]


class Metric(BaseModel):
    label: str
    value: float | None = None
    unit: Unit
    fact_id: str | None = None


# ---- 1. GET /api/health
class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: Literal["ok", "unreachable"]
    tenant_id: str
    engine_version: str
    llm_mode: Literal["llm", "template"]
    mode: Literal[
        "scorecard", "classic"
    ]  # config `mode`: scorecard hides cannibalization, R1-R6 cards, shortlist, Past runs


# ---- 2/3. POST /api/datasets, GET /api/datasets/{dataset_id}
class RowAccounting(BaseModel):
    input: int
    loaded: int
    excluded: int


class IssueOut(BaseModel):
    code: str
    severity: Literal["error", "warning", "info"]
    fix: str
    file: str  # sales | promotions | products, or consumption | tpm for the client layout
    locator: str
    message: str
    handling: str
    rows_affected: int


class DatasetSummary(BaseModel):
    n_skus: int
    n_retailers: int
    n_events: int
    n_weeks: int
    week_min: date | None = None
    week_max: date | None = None
    issue_counts: dict[str, int] = Field(default_factory=dict)
    needs_mapping: bool = False


class MappingEntry(BaseModel):
    canonical: str
    required: bool
    source_column: str | None = None
    score: float = 0.0
    suggested_by: Literal["exact", "alias", "similarity", "saved", "manual", "none"] = "none"


class MappingUpdate(BaseModel):
    """{file_kind: {canonical_column: source_column}} - overrides the auto-suggested mapping and
    re-validates."""

    mapping: dict[Literal["sales", "promotions", "products"], dict[str, str]]


class DatasetDetail(BaseModel):
    id: str
    name: str
    status: Literal["uploaded", "validated", "rejected"]
    created_at: datetime
    row_accounting: dict[str, RowAccounting]
    summary: DatasetSummary
    mapping: dict[str, list[MappingEntry]] = Field(default_factory=dict)
    unmapped_source_columns: dict[str, list[str]] = Field(default_factory=dict)
    issues: list[IssueOut]


# ---- 4/5. POST /api/runs, GET /api/runs
class RunOut(BaseModel):
    id: str
    dataset_id: str
    dataset_name: str | None = None
    status: Literal["created", "running", "completed", "failed"]
    engine_version: str
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_s: float | None = None
    message: str | None = None
    n_events: int = 0
    llm_cost_usd: float = 0.0
    mode: Literal["scorecard", "classic"] = "classic"


class RunList(BaseModel):
    runs: list[RunOut]


class RunCreate(BaseModel):
    dataset_id: str


# ---- 6. GET /api/runs/{run_id}  (Overview)
class RecommendationCard(BaseModel):
    rank: int
    rule_id: Literal["R1", "R2", "R3", "R4", "R5", "R6"]
    title: str
    action: str
    why: str
    expected_impact: str
    fact_ids: list[str]
    caveats: list[str] = Field(default_factory=list)
    confidence: Confidence
    priority: float
    source: Literal["llm", "template"]
    grounding_ok: bool


class ExecutiveSummary(BaseModel):
    text: str
    fact_ids: list[str]
    source: Literal["llm", "template"]
    grounding_ok: bool


class RunOverview(BaseModel):
    run: RunOut
    headline: dict[str, Metric]
    verdict_counts: dict[str, int]
    executive_summary: ExecutiveSummary | None = None
    top_recommendations: list[RecommendationCard]


# ---- 7. GET /api/runs/{run_id}/scorecard
class ScorecardRow(BaseModel):
    event_id: str
    event_code: str
    sku: str
    product_name: str | None = None
    subcategory: str | None = None
    retailer: str
    tactic: str
    depth: Metric
    start_date: date
    end_date: date
    n_weeks: int
    lift_pct: Metric
    gross_incremental_units: Metric
    net_units: Metric
    trade_spend: Metric
    incremental_margin: Metric
    roi: Metric
    verdict: Verdict
    flags: list[str] = Field(default_factory=list)


class Scorecard(BaseModel):
    run_id: str
    rows: list[ScorecardRow]


# ---- 8. GET /api/runs/{run_id}/events/{event_id}
class WeekPoint(BaseModel):
    week_ending: date
    actual_units: float | None
    baseline_units: float | None
    phase: Literal["clean", "promo", "post_promo", "excluded"]


class CannibalPairOut(BaseModel):
    victim_sku: str
    victim_name: str | None = None
    cannibalized_units: Metric
    confidence: float


class EventDetail(BaseModel):
    event_id: str
    event_code: str
    sku: str
    retailer: str
    tactic: str
    tactic_raw: str | None = None
    start_date: date
    end_date: date
    baseline_method: Literal["regression", "fallback_median"]
    residual_std: float | None = None
    verdict: Verdict
    metrics: dict[str, Metric]
    weekly: list[WeekPoint]
    cannibal_pairs: list[CannibalPairOut]
    flags: list[str] = Field(default_factory=list)


# ---- 9. GET /api/runs/{run_id}/tactics
class TacticCell(BaseModel):
    subcategory: str
    tactic: str
    depth_band: str  # a band label from config, or "n/a" when the promotion has no known depth
    n_events: int
    avg_lift_pct: Metric
    avg_roi: Metric
    low_evidence: bool


class TacticResponseOut(BaseModel):
    run_id: str
    cells: list[TacticCell]


# ---- 10. GET /api/runs/{run_id}/recommendations
class ShortlistRow(BaseModel):
    rank: int
    sku: str
    retailer: str
    tactic: str
    depth_band: str  # a band label from config, or "n/a" when the promotion has no known depth
    n_events: int
    avg_roi: Metric
    roi_min: Metric
    roi_max: Metric


class RecommendationsOut(BaseModel):
    run_id: str
    mode: Literal["llm", "template", "none"]
    grounding_ok: bool | None = None
    executive_summary: ExecutiveSummary | None = None
    cards: list[RecommendationCard]
    shortlist: list[ShortlistRow]


# ---- 11. GET /api/runs/{run_id}/facts/{fact_id}   ("show the math")
class FactInput(BaseModel):
    name: str
    value: float | str
    unit: str | None = None
    fact_id: str | None = None


class FactMath(BaseModel):
    fact_id: str
    label: str
    value: float
    unit: Unit
    formula: str
    inputs: list[FactInput]
    steps: list[str]


class ErrorOut(BaseModel):
    detail: str


# Registry used by routes, docs and tests: (method, path, summary, response model)
class ScorecardResults(BaseModel):
    """GET /api/runs/{run_id}/results.json: the scorecard-mode results export (scorecard_results_v1)."""

    schema_: str = Field(alias="schema")
    mode: Literal["scorecard"]
    run_id: str | None = None
    engine_version: str | None = None
    settings: dict
    units: dict
    summary: dict
    events: list[dict]
    cuts: dict
    baseline: dict
    data_quality: dict
    caveats: list[dict]
    readout: dict | None = None
    context: dict | None = None

    model_config = ConfigDict(populate_by_name=True)


ENDPOINTS: list[tuple[str, str, str, type[BaseModel]]] = [
    ("GET", "/api/health", "Service health", HealthOut),
    (
        "POST",
        "/api/datasets",
        "Upload three files or one workbook; validate (M1). Nothing is computed.",
        DatasetDetail,
    ),
    (
        "GET",
        "/api/datasets/{dataset_id}",
        "Validation report and row accounting for a dataset",
        DatasetDetail,
    ),
    (
        "PUT",
        "/api/datasets/{dataset_id}/mapping",
        "Override the column mapping and re-validate (addition to the 11 in the spec)",
        DatasetDetail,
    ),
    ("POST", "/api/runs", "Run analysis on a validated dataset (synchronous)", RunOut),
    ("GET", "/api/runs", "Past runs list", RunList),
    (
        "GET",
        "/api/runs/{run_id}",
        "Overview: headline numbers, executive summary, top recommendations",
        RunOverview,
    ),
    ("GET", "/api/runs/{run_id}/scorecard", "Event scorecard: one row per promotion", Scorecard),
    (
        "GET",
        "/api/runs/{run_id}/events/{event_id}",
        "Event detail: actual vs baseline, dip, cannibalization",
        EventDetail,
    ),
    (
        "GET",
        "/api/runs/{run_id}/tactics",
        "Tactic response: subcategory x tactic x depth band",
        TacticResponseOut,
    ),
    (
        "GET",
        "/api/runs/{run_id}/recommendations",
        "Recommendation cards, executive summary, next-quarter shortlist",
        RecommendationsOut,
    ),
    ("GET", "/api/runs/{run_id}/facts/{fact_id}", "Show the math for any fact_id", FactMath),
    (
        "GET",
        "/api/runs/{run_id}/results.json",
        "Scorecard mode: the run's results JSON (events, cuts, data-quality warnings, caveats, AI readout)",
        ScorecardResults,
    ),
]
