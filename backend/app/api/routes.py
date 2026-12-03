"""HTTP layer. Thin: validation + response shaping only. Numbers come from the tables the pipeline wrote."""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import load_config
from app.db import tenant as T
from app.db.models import (
    AnalysisRun,
    BaselineWeek,
    CannibalPair,
    Dataset,
    EventResult,
    Finding,
    LLMCall,
    Product,
    PromoEvent,
    Recommendation,
    TacticResponse,
    ValidationIssue,
)
from app.db.session import SessionLocal
from app.llm import api_key
from app.schemas import api as S
from app.services import analysis as analysis_svc
from app.services import ingestion as ingestion_svc

router = APIRouter(prefix="/api")
APP_VERSION = "0.1.0"
METRIC_LABELS = {
    "baseline_units": ("Baseline units (promo weeks)", "units"),
    "gross_incremental_units": ("Gross incremental units", "units"),
    "lift_pct": ("Lift", "pct"),
    "post_promo_dip_units": ("Post-promo dip units", "units"),
    "cannibalized_units": ("Cannibalized units", "units"),
    "net_units": ("Net units", "units"),
    "trade_spend": ("Trade spend", "usd"),
    "incremental_margin": ("Incremental margin", "usd"),
    "roi": ("ROI", "ratio"),
    "depth": ("Depth", "pct"),
}


def get_session():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


# ---- helpers
def _pct(v):  # stored as ratio (0.8) -> percent value (80.0)
    return None if v is None else round(v * 100, 4)


def _metric(label, value, unit, fact_id=None) -> S.Metric:
    return S.Metric(label=label, value=value, unit=unit, fact_id=fact_id)


def _event_metric(em: EventResult, name: str) -> S.Metric:
    label, unit = METRIC_LABELS[name]
    raw = getattr(em, name) if name != "depth" else em.depth
    return _metric(label, _pct(raw) if unit == "pct" else raw, unit, (em.fact_ids or {}).get(name))


def _get_run(session: Session, run_id: str) -> AnalysisRun:
    run = T.get_by_id(session, AnalysisRun, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return run


def _of_dataset(model, run: AnalysisRun):
    """Filter for rows that belong to the run's own dataset (a tenant can hold many datasets, same SKUs)."""
    return model.dataset_id == run.dataset_id


def _products_of(session: Session, run: AnalysisRun) -> dict[str, Product]:
    return {p.sku: p for p in T.fetch_all(session, Product, None, _of_dataset(Product, run))}


def _run_out(session: Session, run: AnalysisRun) -> S.RunOut:
    ds = T.get_by_id(session, Dataset, run.dataset_id)
    n_events = len(T.fetch_all(session, EventResult, None, EventResult.run_id == run.id))
    cost = sum(c.cost_usd for c in T.fetch_all(session, LLMCall, None, LLMCall.run_id == run.id))
    dur = (run.finished_at - run.started_at).total_seconds() if run.finished_at and run.started_at else None
    return S.RunOut(
        id=run.id,
        dataset_id=run.dataset_id,
        dataset_name=ds.name if ds else None,
        status=run.status,
        engine_version=run.engine_version,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        duration_s=dur,
        message=run.message,
        n_events=n_events,
        llm_cost_usd=round(cost, 6),
        mode=(run.config_snapshot or {}).get("mode", "classic"),
    )


def _dataset_detail(session: Session, ds: Dataset) -> S.DatasetDetail:
    issues = T.fetch_all(session, ValidationIssue, None, ValidationIssue.dataset_id == ds.id)
    return S.DatasetDetail(
        id=ds.id,
        name=ds.name,
        status=ds.status,
        created_at=ds.created_at,
        row_accounting={k: S.RowAccounting(**v) for k, v in (ds.row_accounting or {}).items()},
        summary=S.DatasetSummary(
            **{**{"n_skus": 0, "n_retailers": 0, "n_events": 0, "n_weeks": 0}, **(ds.summary or {})}
        ),
        mapping={k: [S.MappingEntry(**e) for e in v["entries"]] for k, v in (ds.mapping or {}).items()},
        unmapped_source_columns={k: v["unmapped"] for k, v in (ds.mapping or {}).items()},
        issues=[
            S.IssueOut(
                code=i.code,
                severity=i.severity,
                fix=i.fix,
                file=i.file,
                locator=i.locator,
                message=i.message,
                handling=i.handling,
                rows_affected=i.rows_affected,
            )
            for i in issues
        ],
    )


def _card(r: Recommendation) -> S.RecommendationCard:
    c = r.card or {}
    return S.RecommendationCard(
        rank=r.rank,
        rule_id=r.rule_id,
        title=c.get("title", ""),
        action=c.get("action", ""),
        why=c.get("why", ""),
        expected_impact=c.get("expected_impact", ""),
        fact_ids=c.get("fact_ids", []),
        caveats=c.get("caveats", []),
        confidence=r.confidence,
        priority=r.priority,
        source=r.source,
        grounding_ok=r.grounding_ok,
    )


def _summary(run: AnalysisRun) -> S.ExecutiveSummary | None:
    es = (run.narrative or {}).get("executive_summary")
    return S.ExecutiveSummary(**es) if es else None


# ---- 1. health
@router.get("/health", response_model=S.HealthOut)
def health(session: Session = Depends(get_session)):
    try:
        session.execute(text("select 1"))
        db = "ok"
    except Exception:
        db = "unreachable"
    return S.HealthOut(
        status="ok" if db == "ok" else "degraded",
        version=APP_VERSION,
        database=db,
        tenant_id=T.current_tenant_id(),
        engine_version=analysis_svc.ENGINE_VERSION,
        llm_mode="llm" if api_key() else "template",
        mode=load_config().get("mode", "classic"),
    )


# ---- 2/3. datasets
@router.post("/datasets", response_model=S.DatasetDetail, responses={422: {"model": S.ErrorOut}})
async def upload_dataset(
    files: list[UploadFile] = File(...),
    name: str | None = Form(None),
    session: Session = Depends(get_session),
):
    named = [(f.filename or "upload", await f.read()) for f in files]
    try:
        ds = ingestion_svc.ingest_dataset(session, named, name=name)
    except ingestion_svc.IngestError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _dataset_detail(session, ds)


@router.get("/datasets/{dataset_id}", response_model=S.DatasetDetail, responses={404: {"model": S.ErrorOut}})
def get_dataset(dataset_id: str, session: Session = Depends(get_session)):
    ds = T.get_by_id(session, Dataset, dataset_id)
    if ds is None:
        raise HTTPException(404, "dataset not found")
    return _dataset_detail(session, ds)


@router.put(
    "/datasets/{dataset_id}/mapping",
    response_model=S.DatasetDetail,
    responses={404: {"model": S.ErrorOut}, 422: {"model": S.ErrorOut}},
)
def update_mapping(dataset_id: str, body: S.MappingUpdate, session: Session = Depends(get_session)):
    try:
        ds = ingestion_svc.remap_dataset(session, dataset_id, body.mapping)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ingestion_svc.IngestError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _dataset_detail(session, ds)


# ---- 4/5. runs
@router.post(
    "/runs",
    response_model=S.RunOut,
    responses={404: {"model": S.ErrorOut}, 409: {"model": S.ErrorOut}, 500: {"model": S.ErrorOut}},
)
def create_run(body: S.RunCreate, session: Session = Depends(get_session)):
    try:
        run = analysis_svc.create_run(session, body.dataset_id)
    except analysis_svc.AnalysisError as exc:
        raise HTTPException(404 if "not found" in str(exc) else 409, str(exc)) from exc
    run_id = run.id
    try:
        run = analysis_svc.run_analysis(run_id, session=session)
    except Exception as exc:  # the service has already stored status=failed + a readable message on the run
        session.rollback()
        failed = T.get_by_id(session, AnalysisRun, run_id)
        reason = (failed.message if failed is not None else None) or analysis_svc.failure_message(exc)
        raise HTTPException(500, f"{reason} (run {run_id})") from exc
    return _run_out(session, run)


@router.get("/runs", response_model=S.RunList)
def list_runs(session: Session = Depends(get_session)):
    runs = sorted(T.fetch_all(session, AnalysisRun), key=lambda r: r.created_at, reverse=True)
    return S.RunList(runs=[_run_out(session, r) for r in runs])


# ---- 6. overview
@router.get("/runs/{run_id}", response_model=S.RunOverview, responses={404: {"model": S.ErrorOut}})
def run_overview(run_id: str, session: Session = Depends(get_session)):
    run = _get_run(session, run_id)
    ems = T.fetch_all(session, EventResult, None, EventResult.run_id == run_id)
    facts = {
        f.fact_id: f
        for f in T.fetch_all(session, Finding, None, Finding.run_id == run_id)
        if f.fact_id.startswith("portfolio:")
    }
    headline = {k.split(":", 1)[1]: _metric(f.label, f.value, f.unit, f.fact_id) for k, f in facts.items()}
    recs = sorted(
        T.fetch_all(session, Recommendation, None, Recommendation.run_id == run_id), key=lambda r: r.rank
    )[:3]
    return S.RunOverview(
        run=_run_out(session, run),
        headline=headline,
        verdict_counts=dict(Counter(e.verdict for e in ems)),
        executive_summary=_summary(run),
        top_recommendations=[_card(r) for r in recs],
    )


# ---- 7. scorecard
@router.get("/runs/{run_id}/scorecard", response_model=S.Scorecard, responses={404: {"model": S.ErrorOut}})
def scorecard(run_id: str, session: Session = Depends(get_session)):
    run = _get_run(session, run_id)
    ems = T.fetch_all(session, EventResult, None, EventResult.run_id == run_id)
    promos = {p.id: p for p in T.fetch_all(session, PromoEvent, None, _of_dataset(PromoEvent, run))}
    prods = _products_of(session, run)
    rows = []
    for em in sorted(ems, key=lambda e: (e.roi is None, e.roi or 0.0)):
        p, pr = promos[em.promotion_id], prods.get(em.sku)
        n_weeks = max(1, round(((p.end_date - p.start_date).days + 1) / 7))
        rows.append(
            S.ScorecardRow(
                event_id=em.id,
                event_code=em.event_code,
                sku=em.sku,
                product_name=pr.product_name if pr else None,
                subcategory=pr.subcategory if pr else None,
                retailer=em.retailer,
                tactic=em.tactic,
                depth=_event_metric(em, "depth"),
                start_date=p.start_date,
                end_date=p.end_date,
                n_weeks=n_weeks,
                lift_pct=_event_metric(em, "lift_pct"),
                gross_incremental_units=_event_metric(em, "gross_incremental_units"),
                net_units=_event_metric(em, "net_units"),
                trade_spend=_event_metric(em, "trade_spend"),
                incremental_margin=_event_metric(em, "incremental_margin"),
                roi=_event_metric(em, "roi"),
                verdict=em.verdict,
                flags=p.flags or [],
            )
        )
    return S.Scorecard(run_id=run_id, rows=rows)


# ---- 8. event detail
@router.get(
    "/runs/{run_id}/events/{event_id}", response_model=S.EventDetail, responses={404: {"model": S.ErrorOut}}
)
def event_detail(run_id: str, event_id: str, session: Session = Depends(get_session)):
    run = _get_run(session, run_id)
    em = T.fetch_one(session, EventResult, None, EventResult.id == event_id, EventResult.run_id == run_id)
    if em is None:
        raise HTTPException(404, "event not found")
    p = T.fetch_one(session, PromoEvent, None, PromoEvent.id == em.promotion_id, _of_dataset(PromoEvent, run))
    window = timedelta(weeks=10)
    rows = [
        w
        for w in T.fetch_all(
            session,
            BaselineWeek,
            None,
            BaselineWeek.run_id == run_id,
            BaselineWeek.sku == em.sku,
            BaselineWeek.retailer == em.retailer,
        )
        if abs(w.week_ending - p.start_date) <= window
    ]
    rows.sort(key=lambda w: w.week_ending)
    weekly = [
        S.WeekPoint(
            week_ending=w.week_ending,
            actual_units=w.actual_units,
            baseline_units=w.baseline_units,
            phase="promo"
            if w.is_promo
            else "post_promo"
            if w.is_post_promo
            else "excluded"
            if w.is_excluded
            else "clean",
        )
        for w in rows
    ]
    bs = rows[0] if rows else None
    pairs = T.fetch_all(
        session, CannibalPair, None, CannibalPair.run_id == run_id, CannibalPair.event_code == em.event_code
    )
    names = {sku: x.product_name for sku, x in _products_of(session, run).items()}
    return S.EventDetail(
        event_id=em.id,
        event_code=em.event_code,
        sku=em.sku,
        retailer=em.retailer,
        tactic=em.tactic,
        tactic_raw=p.tactic_raw,
        start_date=p.start_date,
        end_date=p.end_date,
        baseline_method=bs.method if bs else "fallback_median",
        residual_std=bs.residual_std if bs else None,
        verdict=em.verdict,
        metrics={k: _event_metric(em, k) for k in METRIC_LABELS if k != "depth"},
        weekly=weekly,
        cannibal_pairs=[
            S.CannibalPairOut(
                victim_sku=c.victim_sku,
                victim_name=names.get(c.victim_sku),
                cannibalized_units=_metric(
                    f"Cannibalized units from {c.victim_sku}",
                    c.cannibalized_units,
                    "units",
                    f"evt:{em.event_code}:cannibal:{c.victim_sku}",
                ),
                confidence=c.confidence,
            )
            for c in pairs
        ],
        flags=p.flags or [],
    )


# ---- 9. tactics
@router.get(
    "/runs/{run_id}/tactics", response_model=S.TacticResponseOut, responses={404: {"model": S.ErrorOut}}
)
def tactics(run_id: str, session: Session = Depends(get_session)):
    _get_run(session, run_id)
    cells = [
        S.TacticCell(
            subcategory=t.subcategory,
            tactic=t.tactic,
            depth_band=t.depth_band,
            n_events=t.n_events,
            avg_lift_pct=_metric(
                "Average lift", _pct(t.avg_lift_pct), "pct", f"{t.fact_id}:lift" if t.fact_id else None
            ),
            avg_roi=_metric("Average ROI", t.avg_roi, "ratio", f"{t.fact_id}:roi" if t.fact_id else None),
            low_evidence=t.low_evidence,
        )
        for t in T.fetch_all(session, TacticResponse, None, TacticResponse.run_id == run_id)
    ]
    return S.TacticResponseOut(run_id=run_id, cells=cells)


# ---- 10. recommendations
@router.get(
    "/runs/{run_id}/recommendations",
    response_model=S.RecommendationsOut,
    responses={404: {"model": S.ErrorOut}},
)
def recommendations(run_id: str, session: Session = Depends(get_session)):
    run = _get_run(session, run_id)
    recs = sorted(
        T.fetch_all(session, Recommendation, None, Recommendation.run_id == run_id), key=lambda r: r.rank
    )
    narrative = run.narrative or {}
    shortlist = [S.ShortlistRow(**row) for row in narrative.get("shortlist", [])]
    mode = "none" if not recs else ("llm" if any(r.source == "llm" for r in recs) else "template")
    return S.RecommendationsOut(
        run_id=run_id,
        mode=mode,
        grounding_ok=all(r.grounding_ok for r in recs) if recs else None,
        executive_summary=_summary(run),
        cards=[_card(r) for r in recs],
        shortlist=shortlist,
    )


# ---- 12. scorecard results export
@router.get(
    "/runs/{run_id}/results.json",
    response_model=S.ScorecardResults,
    response_model_by_alias=True,
    responses={404: {"model": S.ErrorOut}},
)
def results_json(run_id: str, session: Session = Depends(get_session)):
    run = _get_run(session, run_id)
    if not run.results:
        raise HTTPException(404, "this run has no results JSON (scorecard mode only)")
    return run.results


# ---- 11. facts
@router.get(
    "/runs/{run_id}/facts/{fact_id:path}", response_model=S.FactMath, responses={404: {"model": S.ErrorOut}}
)
def fact_math(run_id: str, fact_id: str, session: Session = Depends(get_session)):
    _get_run(session, run_id)
    f = T.fetch_one(session, Finding, None, Finding.run_id == run_id, Finding.fact_id == fact_id)
    if f is None:
        raise HTTPException(404, "fact not found")
    m = f.math or {}
    return S.FactMath(
        fact_id=f.fact_id,
        label=f.label,
        value=f.value,
        unit=f.unit,
        formula=m.get("formula", ""),
        inputs=[S.FactInput(**i) for i in m.get("inputs", [])],
        steps=m.get("steps", []),
    )
