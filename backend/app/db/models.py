"""All tables. Every table has id, tenant_id, created_at. One seeded tenant for the POC."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _id() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TenantMixin:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class Tenant(TenantMixin, Base):
    __tablename__ = "tenant"
    name: Mapped[str] = mapped_column(String(200))


class AppUser(TenantMixin, Base):
    __tablename__ = "app_user"
    email: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(200), default="revenue_manager")


class TenantConfig(TenantMixin, Base):
    __tablename__ = "tenant_config"
    key: Mapped[str] = mapped_column(String(200))
    value: Mapped[object] = mapped_column(JSON)


class Dataset(TenantMixin, Base):
    __tablename__ = "dataset"
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(30), default="uploaded")  # uploaded | validated | rejected
    source_files: Mapped[object] = mapped_column(JSON, default=list)  # [{name, storage_key, bytes}]
    row_accounting: Mapped[object] = mapped_column(JSON, default=dict)  # {file: {input, loaded, excluded}}
    summary: Mapped[object] = mapped_column(JSON, default=dict)
    mapping: Mapped[object] = mapped_column(JSON, default=dict)  # {kind: {entries, unmapped, complete}}


class Product(TenantMixin, Base):
    __tablename__ = "product"
    dataset_id: Mapped[str] = mapped_column(ForeignKey("dataset.id"), index=True)
    sku: Mapped[str] = mapped_column(String(200))
    product_name: Mapped[str] = mapped_column(String(200), nullable=True)
    subcategory: Mapped[str] = mapped_column(String(100), nullable=True)
    pack_size: Mapped[str] = mapped_column(String(200), nullable=True)
    list_price: Mapped[float] = mapped_column(Float, nullable=True)
    unit_cogs: Mapped[float] = mapped_column(Float, nullable=True)
    unit_margin: Mapped[float] = mapped_column(
        Float, nullable=True
    )  # optional: profit per unit (scorecard mode)
    flags: Mapped[object] = mapped_column(JSON, default=list)


class SalesWeek(TenantMixin, Base):
    __tablename__ = "sales_week"
    dataset_id: Mapped[str] = mapped_column(ForeignKey("dataset.id"), index=True)
    sku: Mapped[str] = mapped_column(String(200), index=True)
    retailer: Mapped[str] = mapped_column(String(100), index=True)
    week_ending: Mapped[date] = mapped_column(Date)
    units: Mapped[float] = mapped_column(Float)
    avg_price: Mapped[float] = mapped_column(Float, nullable=True)
    acv: Mapped[float] = mapped_column(Float, nullable=True)
    stores: Mapped[float] = mapped_column(Float, nullable=True)  # stores selling (client layout, optional)
    benchmark_baseline: Mapped[float] = mapped_column(Float, nullable=True)  # the source's own baseline
    flags: Mapped[object] = mapped_column(JSON, default=list)  # issue codes, e.g. ["V6"]
    source_row: Mapped[int] = mapped_column(Integer, nullable=True)


class PromoEvent(TenantMixin, Base):
    __tablename__ = "promo_event"
    dataset_id: Mapped[str] = mapped_column(ForeignKey("dataset.id"), index=True)
    event_code: Mapped[str] = mapped_column(String(200), index=True)
    sku: Mapped[str] = mapped_column(String(200))
    retailer: Mapped[str] = mapped_column(String(100))
    tactic_raw: Mapped[str] = mapped_column(String(200), nullable=True)
    tactic: Mapped[str] = mapped_column(String(200))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    discount_per_unit: Mapped[float] = mapped_column(Float)
    fixed_fee: Mapped[float] = mapped_column(Float, default=0.0)
    depth: Mapped[float] = mapped_column(Float, nullable=True)  # share of the regular price, when given
    trade_spend: Mapped[float] = mapped_column(Float, nullable=True)  # total event cost, when given
    flags: Mapped[object] = mapped_column(JSON, default=list)
    source_row: Mapped[int] = mapped_column(Integer, nullable=True)


class ValidationIssue(TenantMixin, Base):
    __tablename__ = "validation_issue"
    dataset_id: Mapped[str] = mapped_column(ForeignKey("dataset.id"), index=True)
    code: Mapped[str] = mapped_column(String(10))
    severity: Mapped[str] = mapped_column(String(10), default="warning")  # error | warning | info
    fix: Mapped[str] = mapped_column(String(200), default="")
    file: Mapped[str] = mapped_column(String(30))
    locator: Mapped[str] = mapped_column(String(300))
    message: Mapped[str] = mapped_column(Text)
    handling: Mapped[str] = mapped_column(String(40))  # exclude_row | auto_fix | flag_only | ...
    rows_affected: Mapped[int] = mapped_column(Integer, default=1)


class AnalysisRun(TenantMixin, Base):
    __tablename__ = "analysis_run"
    dataset_id: Mapped[str] = mapped_column(ForeignKey("dataset.id"), index=True)
    status: Mapped[str] = mapped_column(
        String(30), default="created"
    )  # created | running | completed | failed
    engine_version: Mapped[str] = mapped_column(String(30), default="stub")
    config_snapshot: Mapped[object] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    timings: Mapped[object] = mapped_column(JSON, default=dict)
    message: Mapped[str] = mapped_column(Text, nullable=True)
    narrative: Mapped[object] = mapped_column(JSON, default=dict)  # executive_summary + shortlist (M4 output)
    results: Mapped[object] = mapped_column(
        JSON, nullable=True
    )  # scorecard mode: the results JSON (incl. AI readout)


class BaselineWeek(TenantMixin, Base):
    """One row per sku x retailer x week. method / residual_std are per series, repeated on each row."""

    __tablename__ = "baseline_week"
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_run.id"), index=True)
    sku: Mapped[str] = mapped_column(String(200), index=True)
    retailer: Mapped[str] = mapped_column(String(100), index=True)
    week_ending: Mapped[date] = mapped_column(Date)
    actual_units: Mapped[float] = mapped_column(Float)
    baseline_units: Mapped[float] = mapped_column(Float, nullable=True)
    is_promo: Mapped[bool] = mapped_column(Boolean, default=False)
    is_post_promo: Mapped[bool] = mapped_column(Boolean, default=False)
    is_excluded: Mapped[bool] = mapped_column(Boolean, default=False)  # V6-flagged / not used in the fit
    method: Mapped[str] = mapped_column(String(40))  # regression | fallback_median
    n_clean_weeks: Mapped[int] = mapped_column(Integer)
    residual_std: Mapped[float] = mapped_column(Float, nullable=True)


class ColumnMapping(TenantMixin, Base):
    """The tenant's last saved mapping per file kind: canonical column -> source header."""

    __tablename__ = "column_mapping"
    kind: Mapped[str] = mapped_column(String(20))
    mapping: Mapped[object] = mapped_column(JSON, default=dict)


class EventResult(TenantMixin, Base):
    __tablename__ = "event_result"
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_run.id"), index=True)
    promotion_id: Mapped[str] = mapped_column(ForeignKey("promo_event.id"))
    event_code: Mapped[str] = mapped_column(String(200), index=True)
    sku: Mapped[str] = mapped_column(String(200))
    retailer: Mapped[str] = mapped_column(String(100))
    tactic: Mapped[str] = mapped_column(String(200))
    depth: Mapped[float] = mapped_column(Float, nullable=True)
    depth_band: Mapped[str] = mapped_column(String(20), nullable=True)
    baseline_units: Mapped[float] = mapped_column(Float)
    gross_incremental_units: Mapped[float] = mapped_column(Float)
    lift_pct: Mapped[float] = mapped_column(Float, nullable=True)
    post_promo_dip_units: Mapped[float] = mapped_column(Float)
    cannibalized_units: Mapped[float] = mapped_column(Float)
    net_units: Mapped[float] = mapped_column(Float)
    trade_spend: Mapped[float] = mapped_column(Float)
    incremental_margin: Mapped[float] = mapped_column(Float, nullable=True)
    roi: Mapped[float] = mapped_column(Float, nullable=True)  # null = "n/a" (V12 SKU: margin invalid)
    verdict: Mapped[str] = mapped_column(String(20))  # Strong | Profitable | Loser | n/a
    fact_ids: Mapped[object] = mapped_column(JSON, default=dict)


class CannibalPair(TenantMixin, Base):
    __tablename__ = "cannibal_pair"
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_run.id"), index=True)
    event_result_id: Mapped[str] = mapped_column(ForeignKey("event_result.id"))
    event_code: Mapped[str] = mapped_column(String(200), index=True)
    victim_sku: Mapped[str] = mapped_column(String(200))
    retailer: Mapped[str] = mapped_column(String(100))
    cannibalized_units: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)


class TacticResponse(TenantMixin, Base):
    __tablename__ = "tactic_response"
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_run.id"), index=True)
    subcategory: Mapped[str] = mapped_column(String(100))
    tactic: Mapped[str] = mapped_column(String(200))
    depth_band: Mapped[str] = mapped_column(String(20))
    n_events: Mapped[int] = mapped_column(Integer)
    avg_lift_pct: Mapped[float] = mapped_column(Float, nullable=True)
    avg_roi: Mapped[float] = mapped_column(Float, nullable=True)
    low_evidence: Mapped[bool] = mapped_column(Boolean, default=False)
    fact_id: Mapped[str] = mapped_column(String(255), nullable=True)


class Finding(TenantMixin, Base):
    """A fact: the only thing the LLM may cite. fact_id, value, unit, label + the math behind it."""

    __tablename__ = "finding"
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_run.id"), index=True)
    fact_id: Mapped[str] = mapped_column(String(255), index=True)
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(20))  # usd | pct | units | ratio | count | weeks
    label: Mapped[str] = mapped_column(String(300))
    math: Mapped[object] = mapped_column(JSON, default=dict)  # inputs + formula for "show the math"


class Recommendation(TenantMixin, Base):
    __tablename__ = "recommendation"
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_run.id"), index=True)
    rank: Mapped[int] = mapped_column(Integer)
    rule_id: Mapped[str] = mapped_column(String(10))
    priority: Mapped[float] = mapped_column(Float)
    confidence: Mapped[str] = mapped_column(String(10))
    candidate: Mapped[object] = mapped_column(JSON, default=dict)  # rule output (action, scope, fact_ids)
    card: Mapped[object] = mapped_column(
        JSON, default=dict
    )  # title, action, why, expected_impact, fact_ids, caveats
    source: Mapped[str] = mapped_column(String(20), default="template")  # llm | template
    grounding_ok: Mapped[bool] = mapped_column(Boolean, default=False)


class LLMCall(TenantMixin, Base):
    __tablename__ = "llm_call"
    run_id: Mapped[str] = mapped_column(String(36), nullable=True, index=True)
    purpose: Mapped[str] = mapped_column(String(200))
    model: Mapped[str] = mapped_column(String(100))
    temperature: Mapped[float] = mapped_column(Float)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="ok")  # ok | error | invalid_json
    error: Mapped[str] = mapped_column(Text, nullable=True)
    prompt_text: Mapped[str] = mapped_column(Text, nullable=True)  # full system + user prompt as sent
    response_text: Mapped[str] = mapped_column(Text, nullable=True)  # full raw response text
