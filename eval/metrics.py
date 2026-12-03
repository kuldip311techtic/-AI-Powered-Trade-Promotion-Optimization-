"""Pure scoring helpers for the eval harness. Truth in, engine estimates in, tables out."""

from __future__ import annotations

import math

import pandas as pd


def per_event_table(truth: pd.DataFrame, est: pd.DataFrame) -> pd.DataFrame:
    """One row per truth event.

    est has columns event_code, gross_incremental_units, roi, verdict (may be empty).
    """
    cols = [
        "event_code",
        "sku",
        "retailer",
        "tactic",
        "truth_gross",
        "est_gross",
        "gross_error_pct",
        "truth_roi",
        "est_roi",
        "roi_sign_match",
        "truth_verdict",
        "est_verdict",
    ]
    est = (
        est.set_index("event_code")
        if len(est)
        else pd.DataFrame(
            columns=["gross_incremental_units", "roi", "verdict"]
        ).rename_axis("event_code")
    )
    rows = []
    for t in truth.itertuples():
        e = est.loc[t.event_code] if t.event_code in est.index else None
        est_gross = None if e is None else float(e["gross_incremental_units"])
        est_roi = None if e is None else float(e["roi"])
        err = (
            None
            if est_gross is None or t.gross_incremental_units == 0
            else abs(est_gross - t.gross_incremental_units)
            / abs(t.gross_incremental_units)
        )
        rows.append(
            {
                "event_code": t.event_code,
                "sku": t.sku,
                "retailer": t.retailer,
                "tactic": t.tactic,
                "truth_gross": round(float(t.gross_incremental_units), 2),
                "est_gross": None if est_gross is None else round(est_gross, 2),
                "gross_error_pct": None if err is None else round(err * 100, 2),
                "truth_roi": round(float(t.roi), 4),
                "est_roi": None if est_roi is None else round(est_roi, 4),
                "roi_sign_match": None
                if est_roi is None
                else bool(math.copysign(1, est_roi) == math.copysign(1, t.roi)),
                "truth_verdict": t.verdict,
                "est_verdict": None if e is None else str(e["verdict"]),
            }
        )
    return pd.DataFrame(rows, columns=cols)


def worst_events(table: pd.DataFrame, n: int = 10) -> pd.DataFrame:
    scored = table[table["gross_error_pct"].notna()]
    return scored.sort_values("gross_error_pct", ascending=False).head(n)


# ---------------------------------------------------------------- S1 (M1 ingestion)
def score_s1(
    issues_truth: pd.DataFrame,
    found: list[dict],
    accounting: dict,
    target: float = 0.95,
) -> dict:
    expected = set(zip(issues_truth["code"], issues_truth["locator"], strict=False))
    got = {(i["code"], i["locator"]) for i in found}
    hit = expected & got
    missed = sorted(expected - got)
    silent = 0
    for kind, a in accounting.items():
        err_rows = sum(
            i["rows_affected"]
            for i in found
            if i["file"] == kind and i["handling"] == "exclude_row"
        )
        silent += abs(a["input"] - a["loaded"] - a["excluded"]) + abs(
            a["excluded"] - err_rows
        )
    recall = len(hit) / len(expected) if expected else 1.0
    by_code = {}
    for c in sorted({c for c, _ in expected}, key=lambda x: int(x[1:])):
        e = {x for x in expected if x[0] == c}
        by_code[c] = f"{len(e & got)}/{len(e)}"
    return {
        "value": round(recall, 4),
        "planted": len(expected),
        "found": len(hit),
        "missed": missed,
        "by_code": by_code,
        "extra_findings": len(got - expected),
        "silently_dropped_rows": silent,
        "status": "PASS" if recall >= target and silent == 0 else "FAIL",
    }


# ---------------------------------------------------------------- S2-S5 (M2 engine)
def _status(ok: bool) -> str:
    return "PASS" if ok else "FAIL"


def score_s2(
    table: pd.DataFrame,
    total_tol: float = 0.10,
    event_tol: float = 0.20,
    event_share: float = 0.80,
) -> dict:
    t = table[table["est_gross"].notna()]
    if t.empty:
        return {"value": None, "status": "not yet scored"}
    tot_err = abs(t["est_gross"].sum() - t["truth_gross"].sum()) / abs(
        t["truth_gross"].sum()
    )
    within = float((t["gross_error_pct"] <= event_tol * 100).mean())
    return {
        "value": round(1 - tot_err, 4),
        "total_error_pct": round(tot_err * 100, 2),
        "events_within_20pct": round(within, 4),
        "n_events": len(t),
        "status": _status(tot_err <= total_tol and within >= event_share),
    }


def score_s3(table: pd.DataFrame, target: float = 0.90) -> dict:
    t = table[table["roi_sign_match"].notna()]
    if t.empty:
        return {"value": None, "status": "not yet scored"}
    v = float(t["roi_sign_match"].astype(bool).mean())
    near_zero = int((t["truth_roi"].abs() < 0.10).sum())
    return {
        "value": round(v, 4),
        "n_events": len(t),
        "events_with_abs_truth_roi_lt_0.10": near_zero,
        "verdict_agreement": round(
            float((t["truth_verdict"] == t["est_verdict"]).mean()), 4
        ),
        "status": _status(v >= target),
    }


def _spearman(a, b) -> float | None:
    from scipy.stats import spearmanr

    if len(a) < 3:
        return None
    r = spearmanr(a, b).statistic
    return None if r != r else float(r)


def score_s4(
    truth: pd.DataFrame,
    est_events: pd.DataFrame,
    target: float = 0.80,
    min_events: int = 2,
) -> dict:
    """Rank agreement of cell ROI.

    Cells are the engine's (tactic x depth band); truth ROI is aggregated over the SAME events.
    """
    if est_events.empty:
        return {"value": None, "status": "not yet scored"}
    m = est_events.merge(
        truth[["event_code", "trade_spend", "incremental_margin"]].rename(
            columns={"trade_spend": "t_spend", "incremental_margin": "t_margin"}
        ),
        on="event_code",
    )
    m = m[m["roi"].notna()]

    def cells(keys):
        rows = []
        for k, g in m.groupby(keys):
            if len(g) < min_events:
                continue
            rows.append(
                {
                    "cell": k,
                    "n": len(g),
                    "est": (g["incremental_margin"].sum() - g["trade_spend"].sum())
                    / g["trade_spend"].sum(),
                    "truth": (g["t_margin"].sum() - g["t_spend"].sum())
                    / g["t_spend"].sum(),
                }
            )
        return pd.DataFrame(rows)

    main, fine = (
        cells(["tactic", "depth_band"]),
        cells(["subcategory", "tactic", "depth_band"]),
    )
    v = _spearman(main["est"], main["truth"]) if len(main) else None
    return {
        "value": None if v is None else round(v, 4),
        "cells": len(main),
        "min_events_per_cell": min_events,
        "spearman_subcategory_tactic_band": None
        if not len(fine)
        else (
            None
            if _spearman(fine["est"], fine["truth"]) is None
            else round(_spearman(fine["est"], fine["truth"]), 4)
        ),
        "cells_subcategory_tactic_band": len(fine),
        "definition": "Spearman of cell ROI over tactic x depth band (pooled subcategories)",
        "status": "FAIL" if v is None else _status(v >= target),
    }


def score_s5(
    truth_pairs: pd.DataFrame,
    events_truth: pd.DataFrame,
    found: pd.DataFrame,
    min_conf: float,
    min_share: float,
    recall_t: float = 0.80,
    precision_t: float = 0.70,
) -> dict:
    if found is None:
        return {"value": None, "status": "not yet scored"}
    any_truth = set(
        zip(truth_pairs["event_code"], truth_pairs["victim_sku"], strict=False)
    )
    required = truth_pairs[truth_pairs["share_of_event_gross"] >= min_share]
    req = set(zip(required["event_code"], required["victim_sku"], strict=False))
    hit = found[found["confidence"] >= min_conf]
    got = set(zip(hit["event_code"], hit["victim_sku"], strict=False))
    recall = len(req & got) / len(req) if req else 1.0
    precision = len(got & any_truth) / len(got) if got else 1.0
    return {
        "value": round(recall, 4),
        "recall": round(recall, 4),
        "precision": round(precision, 4),
        "required_pairs": len(req),
        "found_pairs": len(got),
        "true_positive_required": len(req & got),
        "min_confidence": min_conf,
        "planted_min_share_of_gross": min_share,
        "status": _status(recall >= recall_t and precision >= precision_t),
    }


# ---------------------------------------------------------------- S6 (M4 narrative)
def score_s6(
    recs: list[dict],
    summary: dict | None,
    facts: dict,
    names,
    bands: list[str],
    mode: str,
    cost_usd: float,
) -> dict:
    """Re-run the grounding checker on what is STORED (not on what the generator claimed).

    recs: {candidate, card, rule_id, source}.
    """
    from app.engine import narrative as N

    total, grounded, unsupported, template_cards, detail = 0, 0, 0, 0, []
    for r in recs:
        card = N.CardOut(rule_id=r["rule_id"], **r["card"])
        errs = N.check_card(card, r["candidate"], facts, names)
        total += 1
        grounded += not errs
        unsupported += len(errs)
        template_cards += r["source"] == "template"
        if errs:
            detail.append(errs[:3])
    if summary:
        errs = N.check_summary(
            N.SummaryOut(text=summary["text"], fact_ids=summary["fact_ids"]),
            facts,
            names,
            [r["candidate"]["action"] for r in recs],
            bands,
        )
        total += 1
        grounded += not errs
        unsupported += len(errs)
        if errs:
            detail.append(errs[:3])
    v = grounded / total if total else None
    return {
        "value": None if v is None else round(v, 4),
        "items_checked": total,
        "grounded": grounded,
        "unsupported_claims": unsupported,
        "template_cards": template_cards,
        "mode": mode,
        "llm_cost_usd": round(cost_usd, 6),
        "failures": detail[:5],
        "status": "FAIL"
        if v is None
        else ("PASS" if v == 1.0 and unsupported == 0 else "FAIL"),
        "note": "template mode: no LLM API key, so S6 verifies the template text only "
        "(LLM grounding not exercised)"
        if mode == "template"
        else None,
    }
