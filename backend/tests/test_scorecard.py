"""Scorecard mode: verdicts, margin and ROI rules, flags, per-store baseline, cuts, results JSON.

Synthetic data only. Marked `scorecard`: these run in the shipped default mode (the other tests pin classic).
"""

import copy
import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from test_client_import import ACCOUNT, build, cons_rows, consumption, tpm

from app.config import default_config
from app.engine.analysis import _resolve_margin, _scorecard_roi, _scorecard_verdict, run_engine
from app.engine.client_import import build_client_data
from app.engine.scorecard import depth_band, run_scorecard

pytestmark = pytest.mark.scorecard


def cfg():
    return default_config()


def scorecard(c=None, **kw):
    data, ccfg = build()
    if c is not None:
        ccfg = c(ccfg)
    return (
        data,
        ccfg,
        run_scorecard(data.products, data.sales, data.promotions, ccfg, issues=data.issues, **kw),
    )


# --------------------------------------------------------------------------- mode switch
def test_scorecard_is_the_shipped_default_and_classic_is_one_switch_away(monkeypatch):
    assert cfg()["mode"] == "scorecard"
    monkeypatch.setenv("TPO_MODE", "classic")
    assert cfg()["mode"] == "classic"
    monkeypatch.setenv("TPO_MODE", "bogus")
    with pytest.raises(ValueError, match="unknown mode"):
        cfg()


# --------------------------------------------------------------------------- verdicts
@pytest.mark.parametrize(
    ("roi", "label"),
    [
        (0.2001, "Worked"),
        (0.2, "Broke even"),
        (0.0, "Broke even"),
        (-0.2, "Broke even"),
        (-0.2001, "Lost money"),
        (float("nan"), "n/a"),
    ],
)
def test_verdict_thresholds_and_labels(roi, label):
    assert _scorecard_verdict(roi, cfg()["scorecard"]["verdicts"]) == label


def test_verdict_thresholds_and_labels_come_from_config():
    v = copy.deepcopy(cfg()["scorecard"]["verdicts"])
    v.update(worked_above=0.5, lost_below=-0.5)
    v["labels"]["worked"] = "Great"
    assert _scorecard_verdict(0.3, v) == "Broke even" and _scorecard_verdict(0.6, v) == "Great"


# --------------------------------------------------------------------------- margin and ROI
def prod(**kw):
    return pd.Series({"list_price": 10.0, "unit_cogs": 6.0, "unit_margin": float("nan"), "flags": [], **kw})


def test_margin_precedence_unit_margin_then_cogs_then_margin_pct_then_none():
    c = cfg()
    assert _resolve_margin(prod(unit_margin=1.5), 5.0, c) == (1.5, "unit_margin")
    assert _resolve_margin(prod(), 5.0, c) == (4.0, "list_price_minus_cogs")
    no_cost = prod(unit_cogs=float("nan"), flags=["V12"])
    assert _resolve_margin(no_cost, 5.0, c)[1] == "none"
    c["scorecard"]["margin_pct"] = 0.4
    assert _resolve_margin(no_cost, 5.0, c) == (2.0, "margin_pct")
    assert _resolve_margin(no_cost, float("nan"), c)[1] == "none"  # no price to apply the percentage to


def test_standard_and_plan_roi_formulas_and_the_funding_flag():
    sc = copy.deepcopy(cfg()["scorecard"])
    # incr 200 x margin 2 = 400; baseline 200 x discount 1 = 200; spend 300
    inc, roi, why = _scorecard_roi(200, 200, 2.0, 300.0, 1.0, sc)
    assert (inc, round(roi, 4), why) == (400.0, round(100 / 300, 4), None)  # standard: (400 - 300) / 300
    sc["roi_formula"] = "plan"
    inc, roi, _ = _scorecard_roi(200, 200, 2.0, 300.0, 1.0, sc)
    assert inc == 200.0 and roi == pytest.approx(-100 / 300)  # (400 - 200 - 300) / 300
    sc["spend_includes_discount_funding"] = True  # the middle term is dropped
    inc, roi, _ = _scorecard_roi(200, 200, 2.0, 300.0, 1.0, sc)
    assert inc == 400.0 and roi == pytest.approx(100 / 300)


def test_roi_is_null_with_a_reason_when_margin_spend_or_discount_is_missing():
    sc = copy.deepcopy(cfg()["scorecard"])
    assert _scorecard_roi(200, 200, float("nan"), 300.0, 1.0, sc)[2] == "needs margin data"
    assert _scorecard_roi(200, 200, 2.0, float("nan"), 1.0, sc)[2] == "needs spend data"
    assert _scorecard_roi(200, 200, 2.0, 0.0, 1.0, sc)[2] == "needs spend data"
    sc["roi_formula"] = "plan"
    assert _scorecard_roi(200, 200, 2.0, 300.0, float("nan"), sc)[2] == "needs discount data"


def test_no_margin_data_means_null_roi_and_rankings_by_units_and_lift():
    _, _, sc = scorecard()
    S = sc.results["summary"]
    assert S["roi_available"] is False and S["roi"] is None
    assert S["ranking_basis"] == "incremental_units_and_lift"
    assert S["events_without_roi"]["needs margin data"] == 3  # the margin is checked before the spend
    assert all(e["roi"] is None and e["verdict"] == "n/a" for e in sc.results["events"])
    reasons = {e["sku"]: e["roi_reason"] for e in sc.results["events"]}
    assert reasons["A1"] == reasons["A2"] == reasons["B1"] == "needs margin data"
    rows = sc.results["cuts"]["by_sku"]
    assert [r["sku"] for r in rows] == ["A2", "A1", "B1"]  # most extra units first
    assert [r["rank"] for r in rows] == [1, 2, 3]
    assert any(c["id"] == "needs_margin_data" for c in sc.results["caveats"])


def test_margin_pct_in_config_gives_roi_and_the_worked_verdict():
    def with_pct(c):
        c["scorecard"]["margin_pct"] = 0.4
        return c

    _, _, sc = scorecard(with_pct)
    ev = {e["sku"]: e for e in sc.results["events"]}
    # incremental 200 x margin (0.4 x $5) = 400; spend 300 -> ROI 0.333 -> Worked
    assert ev["A1"]["roi"] == pytest.approx(1 / 3, abs=0.01) and ev["A1"]["verdict"] == "Worked"
    assert ev["A1"]["margin_source"] == "margin_pct"
    assert ev["B1"]["roi"] is None and ev["B1"]["roi_reason"] == "needs spend data"
    S = sc.results["summary"]
    assert S["roi_available"] and S["ranking_basis"] == "roi" and S["n_events_with_roi"] == 2
    assert S["verdict_counts"] == {"Worked": 2, "Broke even": 0, "Lost money": 0, "n/a": 1}
    tactic_rows = sc.results["cuts"]["by_tactic"]
    assert tactic_rows[0]["tactic"] == "TPR" and tactic_rows[0]["avg_roi"] == pytest.approx(1 / 3, abs=0.01)
    assert tactic_rows[-1]["avg_roi"] is None  # Unknown tactic: no spend -> no ROI, ranked last


def test_plan_formula_through_the_engine_and_the_funding_flag():
    def plan(funding):
        def f(c):
            c["scorecard"].update(margin_pct=0.4, roi_formula="plan", spend_includes_discount_funding=funding)
            return c

        return f

    _, _, a = scorecard(plan(False))
    _, _, b = scorecard(plan(True))
    ea = {e["sku"]: e for e in a.results["events"]}["A1"]
    eb = {e["sku"]: e for e in b.results["events"]}["A1"]
    # discount per unit = 20% depth x $5 = $1; baseline units 200 -> middle term $200
    assert ea["roi"] == pytest.approx(-1 / 3, abs=0.01) and ea["verdict"] == "Lost money"
    assert eb["roi"] == pytest.approx(1 / 3, abs=0.01)


def test_unit_margin_per_sku_is_used_over_margin_pct():
    data, ccfg = build_client_data(consumption(), tpm(), cfg(), ACCOUNT, margins={"A1": 3.0, "A2": 3.0})
    ccfg["scorecard"]["margin_pct"] = 0.4
    sc = run_scorecard(data.products, data.sales, data.promotions, ccfg)
    ev = {e["sku"]: e for e in sc.results["events"]}
    assert ev["A1"]["margin_source"] == "unit_margin" and ev["A1"]["roi"] == pytest.approx(1.0, abs=0.02)
    assert ev["B1"]["margin_source"] == "margin_pct"


def test_cannibalization_is_not_part_of_the_scorecard_results():
    _, _, sc = scorecard()
    assert "cannibalized_units" not in sc.results["events"][0]
    assert "cannibalization" not in json.dumps(sc.results["cuts"]).lower()


# --------------------------------------------------------------------------- baseline flag
def test_series_with_fewer_than_26_clean_weeks_are_flagged_and_carried_into_the_caveats():
    raw = pd.DataFrame(
        cons_rows("A1", "Fam A", "G", promo_weeks={8, 9}, n=20, units=100)
        + cons_rows("A2", "Fam A", "G", promo_weeks={8, 9}, n=40, units=100)
    )
    data, ccfg = build_client_data(raw, tpm(), cfg(), ACCOUNT)
    sc = run_scorecard(data.products, data.sales, data.promotions, ccfg)
    ev = {e["sku"]: e for e in sc.results["events"]}
    assert ev["A1"]["limited_baseline"] is True and ev["A1"]["baseline_method"] == "fallback_median"
    assert (
        ev["A1"]["n_clean_weeks"] < 26 <= ev["A2"]["n_clean_weeks"] and ev["A2"]["limited_baseline"] is False
    )
    assert sc.results["baseline"]["events_with_limited_baseline"] == 1
    cav = {c["id"]: c for c in sc.results["caveats"]}["not_enough_baseline_data"]
    assert "Not enough baseline data" in cav["text"] and "qa:events_limited_baseline" in cav["fact_ids"]
    assert [r["limited_baseline_events"] for r in sc.results["cuts"]["by_sku"] if r["sku"] == "A1"] == [1]


# --------------------------------------------------------------------------- per-store baseline
def frames(units, stores, bench, promo_weeks=(10, 11, 25, 26), n=40):
    rng = np.random.default_rng(1)
    st = stores(rng, n, promo_weeks)
    start = date(2023, 1, 7)  # a Saturday: the default week-ending day
    we = [start + timedelta(days=7 * i) for i in range(n)]
    sales = pd.DataFrame(
        {
            "sku": "A",
            "retailer": "R",
            "we": we,
            "units": [float(units(s, i in promo_weeks)) for i, s in enumerate(st)],
            "avg_price": 5.0,
            "acv": np.nan,
            "stores": st.astype(float),
            "benchmark_baseline": [float(bench(s)) for s in st],
            "flags": [[] for _ in we],
        }
    )
    products = pd.DataFrame(
        [
            {
                "sku": "A",
                "subcategory": "G",
                "list_price": 5.0,
                "unit_cogs": 3.0,
                "unit_margin": np.nan,
                "flags": [],
            }
        ]
    )
    promos = pd.DataFrame(
        [
            {
                "event_code": f"E{w}",
                "sku": "A",
                "retailer": "R",
                "tactic": "TPR",
                "start": we[w] - timedelta(days=6),
                "end": we[w + 1],
                "discount_per_unit": 0.5,
                "fixed_fee": 0.0,
                "flags": [],
            }
            for w in (10, 25)
        ]
    )
    return products, sales, promos


def stores_jump_in_promos(rng, n, promo_weeks):
    return np.array([200 if i in promo_weeks else 100 for i in range(n)])


def test_per_store_baseline_is_kept_when_it_is_closer_to_the_benchmark_baseline():
    # units scale with stores selling and more stores sell during promos; the source baseline scales too
    products, sales, promos = frames(lambda s, p: 10 * s, stores_jump_in_promos, lambda s: 10 * s)
    sc = run_scorecard(products, sales, promos, cfg())
    ps = sc.results["baseline"]["per_store"]
    assert ps["per_store_used"] is True
    assert ps["wape_with_per_store"]["overall"]["wape"] < ps["wape_without_per_store"]["overall"]["wape"]
    assert ps["wape_without_per_store"]["overall"]["wape"] > 0.3
    # the plain baseline missed the store gain; the per-store baseline shows ~0 lift
    assert abs(sc.results["summary"]["avg_lift_pct"]) < 5


def test_plain_baseline_is_kept_when_it_is_closer():
    noisy = lambda rng, n, pw: rng.integers(50, 250, n)  # noqa: E731
    products, sales, promos = frames(lambda s, p: 1000, noisy, lambda s: 1000)
    sc = run_scorecard(products, sales, promos, cfg())
    ps = sc.results["baseline"]["per_store"]
    assert ps["per_store_used"] is False
    assert ps["wape_without_per_store"]["overall"]["wape"] < ps["wape_with_per_store"]["overall"]["wape"]


def test_per_store_switch_on_off_and_missing_inputs():
    products, sales, promos = frames(lambda s, p: 1000, lambda r, n, pw: np.full(n, 100), lambda s: 1000)

    def run(mode, s=sales):
        c = cfg()
        c["scorecard"]["per_store"]["mode"] = mode
        return run_scorecard(products, s, promos, c).results["baseline"]["per_store"]

    assert run("on")["per_store_used"] is True
    off = run("off")
    assert off["per_store_used"] is False and off["wape_with_per_store"] is None
    no_stores = run("auto", sales.drop(columns="stores"))
    assert no_stores["per_store_used"] is False and "no stores column" in no_stores["reason"]
    no_bench = run("auto", sales.drop(columns="benchmark_baseline"))
    assert no_bench["per_store_used"] is False and "no benchmark" in no_bench["reason"]


def test_run_engine_default_ignores_the_stores_column():
    products, sales, promos = frames(lambda s, p: 10 * s, stores_jump_in_promos, lambda s: 10 * s)
    a = run_engine(products, sales, promos, cfg())
    b = run_engine(products, sales.drop(columns=["stores", "benchmark_baseline"]), promos, cfg())
    pd.testing.assert_frame_equal(a.baseline, b.baseline)


# --------------------------------------------------------------------------- cuts
@pytest.mark.parametrize(
    ("depth", "label"),
    [
        (0.149, "<15%"),
        (0.15, "15-25%"),
        (0.25, "15-25%"),
        (0.251, ">25%"),
        (float("nan"), "Unknown depth"),
        (None, "Unknown depth"),
    ],
)
def test_depth_bands_are_under_15_15_to_25_over_25(depth, label):
    assert depth_band(depth, cfg()) == label


def test_cuts_by_tactic_depth_band_and_sku_with_counts_and_low_evidence():
    _, _, sc = scorecard()
    cuts = sc.results["cuts"]
    tac = {r["tactic"]: r for r in cuts["by_tactic"]}
    assert tac["TPR"]["n_events"] == 2 and tac["TPR"]["low_evidence"] is False
    assert tac["Unknown"]["n_events"] == 1 and tac["Unknown"]["low_evidence"] is True
    assert tac["TPR"]["total_incremental_units"] == pytest.approx(800, rel=0.02)  # A1 200 + A2 600
    assert tac["TPR"]["avg_incremental_units"] == pytest.approx(400, rel=0.02)
    assert tac["TPR"]["avg_lift_pct"] == pytest.approx(100.0, abs=3)
    bands = {r["depth_band"]: r for r in cuts["by_depth_band"]}
    assert bands["15-25%"]["n_events"] == 2 and bands["Unknown depth"]["low_evidence"] is True
    assert [r["depth_band"] for r in cuts["by_depth_band"]] == ["15-25%", "Unknown depth"]
    assert {r["sku"]: r["low_evidence"] for r in cuts["by_sku"]} == {"A1": True, "A2": True, "B1": True}
    for rows in cuts.values():
        for r in rows:
            assert {
                "n_events",
                "avg_lift_pct",
                "avg_incremental_units",
                "avg_roi",
                "low_evidence",
                "rank",
            } <= set(r)


# --------------------------------------------------------------------------- results JSON
def test_results_json_is_plain_json_with_events_cuts_warnings_and_caveats():
    _, _, sc = scorecard(run_id="run-1", engine_version="x")
    text = json.dumps(sc.results, allow_nan=False)  # no NaN anywhere
    r = json.loads(text)
    assert r["schema"] == "scorecard_results_v1" and r["mode"] == "scorecard" and r["run_id"] == "run-1"
    assert {"settings", "units", "summary", "events", "cuts", "baseline", "data_quality", "caveats"} <= set(r)
    assert len(r["events"]) == 3 == r["summary"]["n_events"]
    e = r["events"][0]
    assert {"event_code", "sku", "tactic", "depth_band", "incremental_units", "lift_pct", "roi", "roi_reason",
            "verdict", "limited_baseline", "baseline_method"} <= set(e)  # fmt: skip
    codes = {w["code"] for w in r["data_quality"]["warnings"]}
    assert {"V12", "T5"} <= codes
    assert (
        r["settings"]["verdicts"]["worked_above"] == 0.2 and r["settings"]["verdicts"]["lost_below"] == -0.2
    )
    assert r["baseline"]["benchmark"]["overall"]["weeks"] > 0
    assert any(c["id"] == "unmatched_events" for c in r["caveats"])


def test_results_for_an_analysis_with_no_events_are_empty_not_an_error():
    data, ccfg = build()
    sc = run_scorecard(data.products, data.sales, data.promotions.iloc[0:0], ccfg)
    r = json.loads(json.dumps(sc.results, allow_nan=False))
    assert r["summary"]["n_events"] == 0 and r["events"] == [] and r["cuts"]["by_tactic"] == []
    assert [c["id"] for c in r["caveats"]] == ["no_events"]
