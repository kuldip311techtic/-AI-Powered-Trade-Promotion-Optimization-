"""run_analysis(run_id): the single pipeline entry point used by BOTH the app and the eval harness.

Pipeline: load validated rows -> M2 engine (baseline, event metrics, cannibalization, dip, tactic response,
facts) -> persist.
M3 (rules) and M4 (narrative) are added to this function on their own days. Nothing else computes numbers.
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone

import pandas as pd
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
    Product,
    PromoEvent,
    Recommendation,
    SalesWeek,
    TacticResponse,
    ValidationIssue,
)
from app.db.session import SessionLocal
from app.engine.analysis import run_engine
from app.engine.narrative import Names, Vocab
from app.engine.rules import run_rules
from app.engine.scorecard import run_scorecard
from app.engine.scorecard_facts import scorecard_findings
from app.services import narrative as narrative_svc
from app.services import scorecard as scorecard_svc

ENGINE_VERSION = "m4-1.0"
FACT_SUFFIX = {
    "baseline_units": "baseline_units",
    "gross_incremental_units": "gross",
    "lift_pct": "lift_pct",
    "post_promo_dip_units": "dip",
    "cannibalized_units": "cannibalized",
    "net_units": "net",
    "trade_spend": "trade_spend",
    "incremental_margin": "incremental_margin",
    "roi": "roi",
    "depth": "depth",
}


class AnalysisError(RuntimeError):
    pass


def _has_value(v) -> bool:
    """A fact needs a real number: a missing value (NaN / None) is not stored as a finding."""
    return v is not None and not (isinstance(v, float) and not math.isfinite(v))


def _json_safe(v):
    """NaN and infinity are not valid JSON (PostgreSQL refuses them): make them None."""
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, dict):
        return {k: _json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json_safe(x) for x in v]
    return v


def failure_message(exc: BaseException, limit: int = 300) -> str:
    """A short, readable reason stored on a failed run (no SQL text, no stack trace)."""
    inner = getattr(exc, "orig", None) or exc  # SQLAlchemy wraps the driver error in `.orig`
    text = " ".join(str(inner).split()) or type(inner).__name__
    return f"Analysis failed: {text[:limit]} ({type(inner).__name__})"


def create_run(session: Session, dataset_id: str, tenant_id: str | None = None) -> AnalysisRun:
    tid = tenant_id or T.current_tenant_id()
    ds = T.get_by_id(session, Dataset, dataset_id, tid)
    if ds is None:
        raise AnalysisError("dataset not found")
    if ds.status != "validated":
        raise AnalysisError("dataset is not validated; nothing is computed until a validated dataset is run")
    cfg = load_config(session, tid)
    wd = (ds.summary or {}).get(
        "week_ending_day"
    )  # a dataset whose weeks end on another day than the default
    if wd:
        cfg["ingestion"]["week_ending_day"] = wd
    run = T.new_row(
        AnalysisRun,
        tid,
        dataset_id=dataset_id,
        status="created",
        engine_version=ENGINE_VERSION,
        config_snapshot=cfg,
    )
    session.add(run)
    session.commit()
    return run


def _nan(v):
    return None if v is None or (isinstance(v, float) and v != v) else v


def load_frames(session: Session, tid: str, dataset_id: str):
    ds = T.get_by_id(session, Dataset, dataset_id, tid)
    explicit_economics = bool((ds.summary or {}).get("input_format")) if ds is not None else False
    where = lambda m: m.dataset_id == dataset_id  # noqa: E731
    products = pd.DataFrame(
        [
            {
                "sku": p.sku,
                "product_name": p.product_name,
                "subcategory": p.subcategory,
                "list_price": p.list_price if p.list_price is not None else float("nan"),
                "unit_cogs": p.unit_cogs if p.unit_cogs is not None else float("nan"),
                "unit_margin": p.unit_margin if p.unit_margin is not None else float("nan"),
                "flags": p.flags or [],
            }
            for p in T.fetch_all(session, Product, tid, where(Product))
        ]
    )
    sales = pd.DataFrame(
        [
            {
                "sku": r.sku,
                "retailer": r.retailer,
                "we": r.week_ending,
                "units": r.units,
                "avg_price": r.avg_price if r.avg_price is not None else float("nan"),
                "acv": r.acv,
                "stores": r.stores if r.stores is not None else float("nan"),
                "benchmark_baseline": r.benchmark_baseline
                if r.benchmark_baseline is not None
                else float("nan"),
                "flags": r.flags or [],
            }
            for r in T.fetch_all(session, SalesWeek, tid, where(SalesWeek))
        ]
    )
    if sales["stores"].isna().all():  # not in this dataset: the engine then treats the columns as absent
        sales = sales.drop(columns="stores")
    if sales["benchmark_baseline"].isna().all():
        sales = sales.drop(columns="benchmark_baseline")
    promo_rows = T.fetch_all(session, PromoEvent, tid, where(PromoEvent))
    promos = pd.DataFrame(
        [
            {
                "event_code": p.event_code,
                "sku": p.sku,
                "retailer": p.retailer,
                "tactic": p.tactic,
                "start": p.start_date,
                "end": p.end_date,
                "discount_per_unit": p.discount_per_unit,
                "fixed_fee": p.fixed_fee,
                "flags": p.flags or [],
                "depth": p.depth if p.depth is not None else float("nan"),
                "trade_spend": p.trade_spend if p.trade_spend is not None else float("nan"),
            }
            for p in promo_rows
        ]
    )
    if not explicit_economics:  # the synthetic layout: the engine derives depth and spend from the discount
        promos = promos.drop(columns=["depth", "trade_spend"])
    return products, sales, promos, {p.event_code: p.id for p in promo_rows}


def _persist_m2(session: Session, tid: str, run: AnalysisRun, res, promo_ids: dict) -> dict:
    add = session.add_all
    add(
        [
            T.new_row(
                BaselineWeek,
                tid,
                run_id=run.id,
                sku=r.sku,
                retailer=r.retailer,
                week_ending=r.week_ending,
                actual_units=r.actual_units,
                baseline_units=_nan(r.baseline_units),
                is_promo=r.is_promo,
                is_post_promo=r.is_post_promo,
                is_excluded=r.is_excluded,
                method=r.method,
                n_clean_weeks=r.n_clean_weeks,
                residual_std=_nan(r.residual_std),
            )
            for r in res.baseline.itertuples()
        ]
    )
    ids = {}
    for e in res.events.itertuples():
        row = T.new_row(
            EventResult,
            tid,
            run_id=run.id,
            promotion_id=promo_ids[e.event_code],
            event_code=e.event_code,
            sku=e.sku,
            retailer=e.retailer,
            tactic=e.tactic,
            depth=_nan(e.depth),
            depth_band=e.depth_band,
            baseline_units=e.baseline_units,
            gross_incremental_units=e.gross_incremental_units,
            lift_pct=_nan(e.lift_pct),
            post_promo_dip_units=e.post_promo_dip_units,
            cannibalized_units=e.cannibalized_units,
            net_units=e.net_units,
            trade_spend=e.trade_spend,
            incremental_margin=_nan(e.incremental_margin),
            roi=_nan(e.roi),
            verdict=e.verdict,
            fact_ids={k: f"evt:{e.event_code}:{v}" for k, v in FACT_SUFFIX.items()},
        )
        ids[e.event_code] = row
        session.add(row)
    session.flush()
    add(
        [
            T.new_row(
                CannibalPair,
                tid,
                run_id=run.id,
                event_result_id=ids[c.event_code].id,
                event_code=c.event_code,
                victim_sku=c.victim_sku,
                retailer=c.retailer,
                cannibalized_units=c.cannibalized_units,
                confidence=c.confidence,
            )
            for c in res.cannibal.itertuples()
        ]
    )
    add(
        [
            T.new_row(
                TacticResponse,
                tid,
                run_id=run.id,
                subcategory=t.subcategory,
                tactic=t.tactic,
                depth_band=t.depth_band,
                n_events=t.n_events,
                avg_lift_pct=_nan(t.avg_lift_pct),
                avg_roi=_nan(t.avg_roi),
                low_evidence=bool(t.low_evidence),
                fact_id=f"tactic:{t.subcategory}:{t.tactic}:{t.depth_band}",
            )
            for t in res.tactic_response.itertuples()
        ]
    )
    add(
        [
            T.new_row(
                Finding,
                tid,
                run_id=run.id,
                fact_id=f.fact_id,
                value=_json_safe(f.value),
                unit=f.unit,
                label=f.label,
                math=_json_safe(f.math),
            )
            for f in res.findings.itertuples()
            if _has_value(f.value)
        ]
    )
    return ids


def _persist_scorecard_facts(session: Session, tid: str, run: AnalysisRun, cfg: dict, results: dict) -> int:
    """Scorecard-mode facts (the numbers on the page, each with its math). The classic evt:* facts (which use
    the cannibalization-aware formulas) are replaced; the classic fact ids on event rows are cut down to the
    ones that still exist."""
    rows = [f for f in scorecard_findings(results, cfg) if _has_value(f["value"])]
    for f in T.fetch_all(session, Finding, tid, Finding.run_id == run.id, Finding.fact_id.like("evt:%")):
        session.delete(f)
    session.flush()
    session.add_all(
        [
            T.new_row(
                Finding,
                tid,
                run_id=run.id,
                fact_id=f["fact_id"],
                value=_json_safe(f["value"]),
                unit=f["unit"],
                label=f["label"],
                math=_json_safe(f["math"]),
            )
            for f in rows
        ]
    )
    have = {f["fact_id"] for f in rows}
    for er in T.fetch_all(session, EventResult, tid, EventResult.run_id == run.id):
        er.fact_ids = {
            k: f"evt:{er.event_code}:{v}"
            for k, v in FACT_SUFFIX.items()
            if f"evt:{er.event_code}:{v}" in have
        }
    return len(rows)


def _metric(label, value, fact_id):
    return {"label": label, "value": value, "unit": "ratio", "fact_id": fact_id}


def _persist_m3_m4(session, tid, run, cfg, res, sales, products, transport) -> dict:
    t = time.perf_counter()
    weeks = sorted({pd.Timestamp(w) for w in sales["we"]})
    window_weeks = (weeks[-1] - weeks[0]).days / 7 + 1
    rules = run_rules(res.events, res.cannibal, window_weeks, weeks[-1].date(), cfg)
    rules_s = time.perf_counter() - t
    session.add_all(
        [
            T.new_row(
                Finding,
                tid,
                run_id=run.id,
                fact_id=f.fact_id,
                value=_json_safe(f.value),
                unit=f.unit,
                label=f.label,
                math=_json_safe(f.math),
            )
            for f in rules.findings.itertuples()
            if _has_value(f.value)
        ]
    )
    facts = {
        f.fact_id: {"fact_id": f.fact_id, "value": f.value, "unit": f.unit, "label": f.label}
        for df in (res.findings, rules.findings)
        for f in df.itertuples()
    }
    names = Names(
        set(products["sku"]),
        set(sales["retailer"]),
        set(res.events["tactic"]),
        set(products["subcategory"].dropna()),
        Vocab.from_config(cfg),
    )
    M = cfg["metrics"]
    b1, b2 = M["depth_bands"]
    bands = [f"<={round(b1 * 100)}%", f"{round(b1 * 100) + 1}-{round(b2 * 100)}%", f">{round(b2 * 100)}%"]
    t = time.perf_counter()
    out = narrative_svc.generate(
        session,
        cfg,
        run.id,
        facts,
        rules.candidates,
        names,
        [f for f in rules.findings["fact_id"] if f.startswith("short:")],
        bands,
        tid,
        transport,
    )
    llm_s = time.perf_counter() - t
    for c, card in zip(rules.candidates, out.cards, strict=False):
        session.add(
            T.new_row(
                Recommendation,
                tid,
                run_id=run.id,
                rank=c["rank"],
                rule_id=c["rule_id"],
                priority=c["priority"],
                confidence=c["confidence"],
                candidate={k: v for k, v in c.items() if k != "evidence_why"}
                | {
                    "evidence_why": {
                        k: (v if not isinstance(v, float) else round(v, 6))
                        for k, v in c["evidence_why"].items()
                    }
                },
                card={
                    k: card[k] for k in ("title", "action", "why", "expected_impact", "fact_ids", "caveats")
                },
                source=card["source"],
                grounding_ok=card["grounding_ok"],
            )
        )
    shortlist = [
        {
            "rank": r["rank"],
            "sku": r["sku"],
            "retailer": r["retailer"],
            "tactic": r["tactic"],
            "depth_band": r["depth_band"],
            "n_events": r["n_events"],
            "avg_roi": _metric("Average ROI", r["avg_roi"], f"short:{r['rank']}:avg_roi"),
            "roi_min": _metric("Lowest event ROI", r["roi_min"], f"short:{r['rank']}:roi_min"),
            "roi_max": _metric("Highest event ROI", r["roi_max"], f"short:{r['rank']}:roi_max"),
        }
        for r in rules.shortlist
    ]
    run.narrative = {
        "mode": out.mode,
        "notes": out.notes,
        "attempts": out.attempts,
        "candidates_total": rules.all_candidates,
        "executive_summary": {k: out.summary[k] for k in ("text", "fact_ids", "source", "grounding_ok")},
        "shortlist": shortlist,
    }
    return {"rules_s": round(rules_s, 3), "narrative_s": round(llm_s, 3), "narrative_mode": out.mode}


def run_analysis(
    run_id: str, *, tenant_id: str | None = None, session: Session | None = None, llm_transport=None
) -> AnalysisRun:
    own = session is None
    session = session or SessionLocal()
    tid = tenant_id or T.current_tenant_id()
    try:
        run = T.get_by_id(session, AnalysisRun, run_id, tid)
        if run is None:
            raise AnalysisError("run not found")
        t0 = time.perf_counter()
        run.status, run.started_at, run.message = "running", datetime.now(timezone.utc), None
        session.commit()
        timings = {}
        try:
            cfg = run.config_snapshot or load_config(session, tid)
            t = time.perf_counter()
            products, sales, promos, promo_ids = load_frames(session, tid, run.dataset_id)
            timings["load_s"] = round(time.perf_counter() - t, 3)
            t = time.perf_counter()
            scorecard_mode = cfg.get("mode") == "scorecard"
            if scorecard_mode:
                ds = T.get_by_id(session, Dataset, run.dataset_id, tid)
                issues = [
                    {
                        "code": i.code,
                        "severity": i.severity,
                        "message": i.message,
                        "handling": i.handling,
                        "rows_affected": i.rows_affected,
                    }
                    for i in T.fetch_all(session, ValidationIssue, tid, ValidationIssue.dataset_id == ds.id)
                ]
                sc = run_scorecard(
                    products,
                    sales,
                    promos,
                    cfg,
                    issues=issues,
                    accounting=(ds.summary or {}).get("client_accounting") or ds.row_accounting,
                    run_id=run.id,
                    engine_version=ENGINE_VERSION,
                )
                res = sc.engine
            else:
                res = run_engine(products, sales, promos, cfg)
            timings["engine_s"] = round(time.perf_counter() - t, 3)
            t = time.perf_counter()
            _persist_m2(session, tid, run, res, promo_ids)
            timings["persist_s"] = round(time.perf_counter() - t, 3)
            if scorecard_mode:
                _persist_scorecard_facts(session, tid, run, cfg, sc.results)
                t = time.perf_counter()
                readout = scorecard_svc.generate_readout(session, cfg, run.id, sc.results, tid, llm_transport)
                timings["narrative_s"] = round(time.perf_counter() - t, 3)
                run.results = {**sc.results, "readout": readout}
                run.narrative = {"mode": readout["source"], "scorecard": True, "notes": readout["notes"]}
            else:
                timings.update(_persist_m3_m4(session, tid, run, cfg, res, sales, products, llm_transport))
            run.message = f"{len(res.events)} events analysed" + (
                f"; {len(res.skipped)} skipped ({', '.join(res.skipped[:5])}"
                f"{', ...' if len(res.skipped) > 5 else ''}; listed as V13 in the validation report)"
                if res.skipped
                else ""
            )
            run.status = "completed"
        except Exception as exc:
            session.rollback()  # nothing from the half-finished run is kept; the run row itself is
            run = T.get_by_id(session, AnalysisRun, run_id, tid)
            run.status, run.message = "failed", failure_message(exc)
            raise
        finally:
            timings["total_s"] = round(time.perf_counter() - t0, 3)
            run.timings = timings
            run.finished_at = datetime.now(timezone.utc)
            session.commit()
        return run
    finally:
        if own:
            session.close()
