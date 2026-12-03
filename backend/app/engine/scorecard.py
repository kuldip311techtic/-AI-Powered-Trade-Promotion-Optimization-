"""Scorecard mode, pure parts: engine run (per-store baseline choice), results JSON, cuts and caveats.

No FastAPI, no database, no LLM. `run_scorecard` returns the engine result and the results JSON; the AI
readout
(`scorecard_readout.py`, `services/scorecard.py`) only ever reads that JSON.

Results JSON conventions (also listed under `units` in the JSON itself):
 lift_pct, depth_pct   percent numbers (25.3 = 25.3%)
 roi                   a ratio (0.2 = 20%); null when margin or spend is missing, with `roi_reason`
 incremental_units     actual - baseline units over the promo weeks, less the dip below baseline just after
Nothing here is a forecast: every number describes promotions that already ran.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.engine.analysis import EngineResult, run_engine
from app.engine.client_import import benchmark_wape

SCHEMA = "scorecard_results_v1"
UNITS_NOTE = {
    "lift_pct": "percent (25.3 = 25.3%)",
    "depth_pct": "percent of the regular shelf price",
    "roi": "ratio (0.2 = 20%); null when margin or spend data is missing (see roi_reason)",
    "incremental_units": "actual minus baseline units in the promo weeks, less any dip just after",
    "baseline_units": "units the SKU would normally have sold in the promo weeks",
}


@dataclass
class ScorecardRun:
    engine: EngineResult
    results: dict


# --------------------------------------------------------------------------- helpers
def _clean(v):
    """JSON-safe: NaN/inf -> None, numpy scalars -> python, dates -> iso strings."""
    if v is None:
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return f if math.isfinite(f) else None
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    return v


def _tok(key) -> str:
    """A key inside a fact id: short ones as is, long ones cut plus a short hash (ids stay <= 80 chars)."""
    s = str(key)
    return s if len(s) <= 24 else f"{s[:16]}~{hashlib.sha1(s.encode()).hexdigest()[:6]}"


def cut_prefix(field: str, key) -> str:
    return f"cut:{field}:{_tok(key)}"


EVENT_FACTS = {  # results-JSON event field -> fact id suffix
    "depth_pct": "depth",
    "baseline_units": "baseline_units",
    "actual_units": "promo_week_units",
    "incremental_units": "gross",
    "post_promo_dip_units": "dip",
    "lift_pct": "lift_pct",
    "trade_spend": "trade_spend",
    "incremental_margin": "incremental_margin",
    "roi": "roi",
}
CUT_FIELDS = {"by_tactic": "tactic", "by_depth_band": "depth_band", "by_sku": "sku"}
CUT_FACT_METRICS = [
    "n_events",
    "avg_lift_pct",
    "total_incremental_units",
    "avg_incremental_units",
    "avg_roi",
    "total_spend",
]
SUMMARY_FACTS = [
    "n_events",
    "n_skus",
    "total_incremental_units",
    "avg_lift_pct",
    "overall_lift_pct",
    "total_spend",
    "roi",
]


def attach_fact_ids(results: dict) -> None:
    """Add `fact_ids` {field: fact_id} to the summary, each event and each cut row (non-null numbers only).

    The ids resolve through GET /api/runs/{id}/facts/{fact_id} to the show-the-math view.
    """
    S = results["summary"]
    S["fact_ids"] = {k: f"sum:{k}" for k in SUMMARY_FACTS if S.get(k) is not None}
    for e in results["events"]:
        e["fact_ids"] = {
            f: f"evt:{e['event_code']}:{suffix}" for f, suffix in EVENT_FACTS.items() if e.get(f) is not None
        }
    for dim, field in CUT_FIELDS.items():
        for r in results["cuts"][dim]:
            r["fact_ids"] = {
                m: f"{cut_prefix(field, r[field])}:{m}" for m in CUT_FACT_METRICS if r.get(m) is not None
            }


def depth_band_labels(cfg: dict) -> list[str]:
    b1, b2 = cfg["scorecard"]["cuts"]["depth_bands"]
    return [f"<{round(b1 * 100)}%", f"{round(b1 * 100)}-{round(b2 * 100)}%", f">{round(b2 * 100)}%"]


def depth_band(depth: float, cfg: dict) -> str:
    """<15%, 15-25% (both ends inclusive), >25%; an unknown depth gets its own label."""
    C = cfg["scorecard"]["cuts"]
    if depth is None or depth != depth:
        return C["unknown_depth_label"]
    b1, b2 = C["depth_bands"]
    lo, mid, hi = depth_band_labels(cfg)
    return lo if depth < b1 - 1e-9 else mid if depth <= b2 + 1e-9 else hi


# --------------------------------------------------------------------------- engine run
def _wape_total(res: EngineResult, sales: pd.DataFrame, cfg: dict) -> dict:
    return benchmark_wape(res.baseline, sales, cfg)


def run_scorecard(
    products: pd.DataFrame,
    sales: pd.DataFrame,
    promos: pd.DataFrame,
    cfg: dict,
    *,
    issues: list[dict] | None = None,
    accounting: dict | None = None,
    run_id: str | None = None,
    engine_version: str | None = None,
    extra: dict | None = None,
) -> ScorecardRun:
    """Run the engine and build the results JSON. Picks the baseline variant (per store or not) per config."""
    mode = cfg["scorecard"]["per_store"]["mode"]
    has_stores = "stores" in sales.columns and bool((sales["stores"] > 0).any())
    has_bench = "benchmark_baseline" in sales.columns and bool((sales["benchmark_baseline"] > 0).any())
    choice: dict = {
        "mode": mode,
        "has_stores_column": has_stores,
        "has_benchmark_baseline": has_bench,
        "per_store_used": False,
        "wape_without_per_store": None,
        "wape_with_per_store": None,
    }
    plain = run_engine(products, sales, promos, cfg)
    res = plain
    if mode == "off" or not has_stores:
        choice["reason"] = (
            "per-store baseline is off" if mode == "off" else "no stores column in the sales data"
        )
    else:
        per_store = run_engine(products, sales, promos, cfg, per_store=True)
        if mode == "on":
            res, choice["per_store_used"], choice["reason"] = per_store, True, "per-store baseline forced on"
        elif not has_bench:
            choice["reason"] = "no benchmark baseline to compare against, so the plain baseline is kept"
        else:
            w0, w1 = _wape_total(plain, sales, cfg), _wape_total(per_store, sales, cfg)
            choice["wape_without_per_store"], choice["wape_with_per_store"] = w0, w1
            a, b = w0["overall"]["wape"], w1["overall"]["wape"]
            if b == b and (a != a or b < a):
                res, choice["per_store_used"] = per_store, True
            choice["reason"] = (
                "per-store baseline is closer to the benchmark baseline in promo weeks"
                if choice["per_store_used"]
                else "the plain baseline is closer to (or as close to) the benchmark baseline in promo weeks"
            )
    results = build_results(
        res,
        products,
        sales,
        cfg,
        issues=issues or [],
        accounting=accounting,
        choice=choice,
        run_id=run_id,
        engine_version=engine_version,
        extra=extra,
    )
    return ScorecardRun(res, results)


# --------------------------------------------------------------------------- results JSON
def sku_names(products: pd.DataFrame) -> dict[str, str]:
    """{sku: product name} where the name is present and differs from the id."""
    if "product_name" not in products.columns:
        return {}
    return {
        str(r.sku): str(r.product_name).strip()
        for r in products.itertuples()
        if isinstance(r.product_name, str) and r.product_name.strip() and r.product_name.strip() != str(r.sku)
    }


def _event_rows(res: EngineResult, cfg: dict, names: dict[str, str] | None = None) -> list[dict]:
    SC = cfg["scorecard"]
    names = names or {}
    rows = []
    for e in res.events.itertuples():
        band = depth_band(e.depth, cfg)
        rows.append(
            {
                "event_code": e.event_code,
                "sku": e.sku,
                "sku_name": names.get(e.sku),
                "retailer": e.retailer,
                "subcategory": e.subcategory,
                "tactic": e.tactic,
                "start": e.start,
                "end": e.end,
                "n_weeks": e.n_weeks,
                "depth_pct": e.depth * 100 if e.depth == e.depth else None,
                "depth_band": band,
                "baseline_units": e.baseline_units,
                "actual_units": e.actual_units,
                "incremental_units": e.gross_incremental_units,
                "post_promo_dip_units": e.post_promo_dip_units if SC["subtract_post_promo_dip"] else None,
                "lift_pct": e.lift_pct * 100 if e.lift_pct == e.lift_pct else None,
                "trade_spend": e.trade_spend,
                "incremental_margin": e.incremental_margin,
                "roi": e.roi,
                "roi_reason": e.roi_reason if e.roi != e.roi else None,
                "verdict": e.verdict,
                "margin_source": e.margin_source,
                "baseline_method": e.baseline_method,
                "n_clean_weeks": e.n_clean_weeks,
                "limited_baseline": bool(e.limited_baseline),
                "unit_margin": e.m_own if e.m_own == e.m_own else None,
                "regular_price": e.regular_price if e.regular_price == e.regular_price else None,
                "discount_per_unit": e.discount_per_unit
                if e.discount_per_unit == e.discount_per_unit
                else None,
                "flags": list(e.flags),
            }
        )
    return rows


def _cut(ev: pd.DataFrame, key: str, cfg: dict, by_roi: bool) -> list[dict]:
    low_below = cfg["scorecard"]["cuts"]["low_evidence_below_events"]
    out = []
    for k, g in ev.groupby(key, sort=True):
        rated = g[g["roi"].notna()]
        spend_r = float(rated["trade_spend"].sum())
        inc_r = float(rated["incremental_margin"].sum())
        spend_known = g["trade_spend"].dropna()
        lifts = g["lift_pct"].dropna()
        out.append(
            {
                key: k,
                "n_events": int(len(g)),
                "n_events_with_roi": int(len(rated)),
                "avg_lift_pct": float(lifts.mean()) if len(lifts) else None,
                "total_incremental_units": float(g["incremental_units"].sum()),
                "avg_incremental_units": float(g["incremental_units"].mean()),
                "avg_roi": (inc_r - spend_r) / spend_r if len(rated) and spend_r > 0 else None,
                "total_spend": float(spend_known.sum()) if len(spend_known) else None,
                "n_events_with_spend": int(len(spend_known)),
                "limited_baseline_events": int(g["limited_baseline"].sum()),
                "low_evidence": bool(len(g) < low_below),
            }
        )

    def sort_key(r):
        if by_roi:
            return (r["avg_roi"] is None, -(r["avg_roi"] or 0.0), -r["total_incremental_units"])
        return (-r["total_incremental_units"], -(r["avg_lift_pct"] or 0.0))

    out.sort(key=sort_key)
    for i, r in enumerate(out, start=1):
        r["rank"] = i
    return out


def _warnings(issues: list[dict]) -> list[dict]:
    by: dict = {}
    for i in issues:
        w = by.setdefault(
            i["code"],
            {
                "code": i["code"],
                "severity": i.get("severity"),
                "message": i["message"],
                "handling": i.get("handling"),
                "issues": 0,
                "rows_affected": 0,
            },
        )
        w["issues"] += 1
        w["rows_affected"] += int(i.get("rows_affected") or 0)
    return sorted(
        by.values(), key=lambda w: (w["severity"] != "error", w["severity"] != "warning", w["code"])
    )


def build_results(
    res: EngineResult,
    products: pd.DataFrame,
    sales: pd.DataFrame,
    cfg: dict,
    *,
    issues: list[dict],
    accounting: dict | None,
    choice: dict,
    run_id: str | None = None,
    engine_version: str | None = None,
    extra: dict | None = None,
) -> dict:
    SC = cfg["scorecard"]
    labels = SC["verdicts"]["labels"]
    names = sku_names(products)
    events = _event_rows(res, cfg, names)
    ev = pd.DataFrame(events)
    n = len(ev)
    has_roi = bool(n and ev["roi"].notna().any())
    basis = "roi" if has_roi else "incremental_units_and_lift"
    cuts = {"by_tactic": [], "by_depth_band": [], "by_sku": []}
    if n:
        cuts = {
            "by_tactic": _cut(ev, "tactic", cfg, has_roi),
            "by_depth_band": _cut(ev, "depth_band", cfg, has_roi),
            "by_sku": _cut(ev, "sku", cfg, has_roi),
        }
        for r in cuts["by_sku"]:
            r["sku_name"] = names.get(r["sku"])
        order = depth_band_labels(cfg) + [SC["cuts"]["unknown_depth_label"]]  # bands read low -> high
        cuts["by_depth_band"].sort(
            key=lambda r: order.index(r["depth_band"]) if r["depth_band"] in order else 99
        )

    rated = ev[ev["roi"].notna()] if n else ev
    spend_r, inc_r = (
        (float(rated["trade_spend"].sum()), float(rated["incremental_margin"].sum())) if n else (0, 0)
    )
    spend_known = ev["trade_spend"].dropna() if n else pd.Series(dtype=float)
    lifts = ev["lift_pct"].dropna() if n else pd.Series(dtype=float)
    tot_base = float(ev["baseline_units"].sum()) if n else 0.0
    tot_inc = float(ev["incremental_units"].sum()) if n else 0.0
    verdict_counts = {lab: int((ev["verdict"] == lab).sum()) if n else 0 for lab in labels.values()}
    series = res.baseline.drop_duplicates(["sku", "retailer"]) if len(res.baseline) else res.baseline
    method_counts = series["method"].value_counts().to_dict() if len(series) else {}

    summary = {
        "n_events": n,
        "n_skus": int(ev["sku"].nunique()) if n else 0,
        "period_start": min(ev["start"]) if n else None,
        "period_end": max(ev["end"]) if n else None,
        "total_incremental_units": tot_inc,
        "total_baseline_units": tot_base,
        "avg_lift_pct": float(lifts.mean()) if len(lifts) else None,
        "overall_lift_pct": tot_inc / tot_base * 100 if tot_base > 0 else None,
        "total_spend": float(spend_known.sum()) if len(spend_known) else None,
        "n_events_with_spend": int(len(spend_known)),
        "roi": (inc_r - spend_r) / spend_r if len(rated) and spend_r > 0 else None,
        "n_events_with_roi": int(len(rated)),
        "roi_available": has_roi,
        "ranking_basis": basis,
        "verdict_counts": verdict_counts,
        "events_without_roi": {
            reason: int(((ev["roi"].isna()) & (ev["roi_reason"] == reason)).sum()) if n else 0
            for reason in SC["roi_reasons"].values()
        },
        "events_unknown_tactic": int((ev["tactic"] == cfg["client"]["events"]["unmatched_tactic"]).sum())
        if n
        else 0,
    }

    bench = None
    if "benchmark_baseline" in sales.columns and len(res.baseline):
        bench = benchmark_wape(res.baseline, sales, cfg)
    baseline = {
        "method_counts": method_counts,
        "min_clean_weeks": cfg["baseline"]["min_clean_weeks"],
        "events_with_limited_baseline": int(ev["limited_baseline"].sum()) if n else 0,
        "series_with_limited_baseline": int(
            (series["n_clean_weeks"] < cfg["baseline"]["min_clean_weeks"]).sum()
        )
        if len(series)
        else 0,
        "per_store": choice,
        "benchmark": bench,
    }
    warnings = _warnings(issues)
    results = {
        "schema": SCHEMA,
        "mode": "scorecard",
        "run_id": run_id,
        "engine_version": engine_version,
        "settings": {
            "verdicts": {
                "worked_above": SC["verdicts"]["worked_above"],
                "lost_below": SC["verdicts"]["lost_below"],
                "labels": labels,
            },
            "roi_formula": SC["roi_formula"],
            "subtract_post_promo_dip": SC["subtract_post_promo_dip"],
            "spend_includes_discount_funding": SC["spend_includes_discount_funding"],
            "margin_pct": SC["margin_pct"],
            "margin_sources": ev["margin_source"].value_counts().to_dict() if n else {},
            "depth_bands": depth_band_labels(cfg),
            "low_evidence_below_events": SC["cuts"]["low_evidence_below_events"],
        },
        "units": UNITS_NOTE,
        "summary": summary,
        "events": events,
        "cuts": cuts,
        "baseline": baseline,
        "data_quality": {"warnings": warnings, "row_accounting": accounting or {}},
    }
    if extra:
        results["context"] = extra
    results["caveats"] = build_caveats(results, cfg)
    results = _clean(results)
    attach_fact_ids(results)
    return results


def build_caveats(results: dict, cfg: dict) -> list[dict]:
    """Plain-English caveats the AI readout must carry through. Each cites the facts behind its numbers."""
    S, B = results["summary"], results["baseline"]
    SC = cfg["scorecard"]
    R = SC["roi_reasons"]
    out: list[dict] = []

    def add(cid, text, fact_ids):
        out.append({"id": cid, "text": text, "fact_ids": fact_ids})

    n = S["n_events"]
    if n == 0:
        add("no_events", "No promotions were found in this data, so there is nothing to score.", [])
        return out
    no_margin = S["events_without_roi"].get(R["margin"], 0)
    if no_margin:
        add(
            "needs_margin_data",
            f"ROI (return on trade spend) is not shown for {no_margin} of {n} events: the data has no "
            "profit margin per unit (needs margin data), so results are ranked by extra units and lift "
            "instead.",
            ["qa:events_no_margin", "sum:n_events"],
        )
    no_spend = S["events_without_roi"].get(R["spend"], 0)
    if no_spend:
        add(
            "needs_spend_data",
            f"{no_spend} of {n} events have no trade spend on record (needs spend data), so they have "
            "no ROI.",
            ["qa:events_no_spend", "sum:n_events"],
        )
    if B["events_with_limited_baseline"]:
        add(
            "not_enough_baseline_data",
            f"Not enough baseline data: {B['events_with_limited_baseline']} of {n} events are on SKUs "
            "with fewer "
            f"than {B['min_clean_weeks']} clean weeks of sales history, so the estimate of normal sales "
            "(the baseline) is less reliable for them.",
            ["qa:events_limited_baseline", "sum:n_events", "qa:min_clean_weeks"],
        )
    n_low = sum(r["low_evidence"] for c in results["cuts"].values() for r in c)
    if n_low:
        add(
            "low_evidence",
            f"{n_low} of the groupings below rest on fewer than {SC['cuts']['low_evidence_below_events']} "
            "events, so treat them as low evidence.",
            ["qa:low_evidence_cuts", "qa:low_evidence_threshold"],
        )
    if S["events_unknown_tactic"]:
        add(
            "unmatched_events",
            f"{S['events_unknown_tactic']} of {n} promotions have no matching trade-promotion record, "
            "so their "
            "promo type and spend are unknown.",
            ["qa:events_unknown_tactic", "sum:n_events"],
        )
    bench = (B.get("benchmark") or {}).get("overall") or {}
    if bench.get("wape") is not None and bench.get("weeks"):
        add(
            "baseline_accuracy",
            f"Our estimate of normal sales differs from the source's own estimate by "
            f"{bench['wape'] * 100:.1f}% in promo weeks (weighted by volume), which sets how precise "
            "the lift "
            "figures can be.",
            ["qa:benchmark_gap_pct"],
        )
    for w in results["data_quality"]["warnings"]:
        if w["code"] == "V15" and w["rows_affected"]:
            add(
                "few_stores",
                f"{w['rows_affected']} weekly rows have very few stores selling, which can distort "
                "normal-sales "
                "estimates.",
                ["qa:low_store_weeks"],
            )
        if w["code"] == "V17" and w["rows_affected"]:
            add(
                "no_visible_price_cut",
                f"{w['rows_affected']} promotions show no visible price cut in the shelf price, so "
                "their lift "
                "may come from something other than the discount.",
                ["qa:events_no_price_cut"],
            )
    return out
