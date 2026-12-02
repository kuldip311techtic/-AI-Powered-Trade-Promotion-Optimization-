"""M2 hand-computed fixture.

Expected values are typed by hand from the formulas in CLAUDE.md, independent of the generator.

3 SKUs, 1 retailer, 24 weeks of flat demand
(< 26 clean weeks, so every series uses the median fallback and the numbers are exact):
 A (Fruit, m = 5.00-3.00 = 2.00) base 100/wk | B (Fruit, m = 4.00-2.50 = 1.50) base 50/wk
 C (Crackers) base 80/wk
 Event E1: A, TPR, promo weeks 8-9, discount $1.00, fee $100: actual 250, 250;
           post-promo weeks 10-11 actual 60, 100
           victim B in weeks 8-9 actual 40, 45 (shortfalls 10, 5);
           C (other subcategory) dips to 70 in week 8 -> ignored
 Event E2: B, Feature, promo week 16, discount $0.60, fee $0: actual 120;
           victim A in week 16 actual 95 (shortfall 5)
A second block checks the regression path on long flat series.
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from app.config import default_config
from app.engine.analysis import run_engine

CFG = default_config()
W0 = date(2023, 1, 7)
N = 24


def wk(i):
    return W0 + timedelta(days=7 * i)


def build():
    units = {"A": [100.0] * N, "B": [50.0] * N, "C": [80.0] * N}
    units["A"][8] = units["A"][9] = 250.0
    units["A"][10], units["A"][11] = 60.0, 100.0
    units["B"][8], units["B"][9] = 40.0, 45.0
    units["C"][8] = 70.0
    units["B"][16] = 120.0
    units["A"][16] = 95.0
    price = {"A": 5.0, "B": 4.0, "C": 3.0}
    rows = []
    for s in "ABC":
        for i in range(N):
            p = price[s] - (1.0 if s == "A" and i in (8, 9) else 0.0) - (0.6 if s == "B" and i == 16 else 0.0)
            rows.append(
                {
                    "sku": s,
                    "retailer": "R1",
                    "we": wk(i),
                    "units": units[s][i],
                    "avg_price": p,
                    "acv": 80.0,
                    "flags": [],
                }
            )
    products = pd.DataFrame(
        [
            {"sku": "A", "subcategory": "Fruit", "list_price": 5.0, "unit_cogs": 3.0, "flags": []},
            {"sku": "B", "subcategory": "Fruit", "list_price": 4.0, "unit_cogs": 2.5, "flags": []},
            {"sku": "C", "subcategory": "Crackers", "list_price": 3.0, "unit_cogs": 1.5, "flags": []},
        ]
    )
    promos = pd.DataFrame(
        [
            {
                "event_code": "E1",
                "sku": "A",
                "retailer": "R1",
                "tactic": "TPR",
                "start": wk(8) - timedelta(days=6),
                "end": wk(9),
                "discount_per_unit": 1.0,
                "fixed_fee": 100.0,
                "flags": [],
            },
            {
                "event_code": "E2",
                "sku": "B",
                "retailer": "R1",
                "tactic": "Feature",
                "start": wk(16) - timedelta(days=6),
                "end": wk(16),
                "discount_per_unit": 0.6,
                "fixed_fee": 0.0,
                "flags": [],
            },
        ]
    )
    return products, pd.DataFrame(rows), promos


@pytest.fixture(scope="module")
def res():
    return run_engine(*build(), CFG)


def ev(res, code):
    return res.events.set_index("event_code").loc[code]


def test_baseline_method_is_stored_per_series_and_flat(res):
    b = res.baseline
    a = b[b.sku == "A"]
    assert (
        set(a["method"]) == {"fallback_median"} and a["n_clean_weeks"].iloc[0] == 20
    )  # 24 - 2 promo - 2 post-promo
    assert np.allclose(a["baseline_units"], 100.0, atol=1e-6)
    assert a["is_promo"].sum() == 2 and a["is_post_promo"].sum() == 2
    assert list(a[a.is_post_promo]["week_ending"]) == [wk(10), wk(11)]


def test_event1_numbers(res):
    e = ev(res, "E1")
    assert e.baseline_units == pytest.approx(200.0, abs=1e-4)
    assert e.gross_incremental_units == pytest.approx(300.0, abs=1e-4)
    assert e.lift_pct == pytest.approx(1.5, abs=1e-6)
    assert e.post_promo_dip_units == pytest.approx(40.0, abs=1e-4)  # week 10: 100-60; week 11: 0
    assert e.cannibalized_units == pytest.approx(15.0, abs=1e-4)  # B: 10 + 5; C is another subcategory
    assert e.net_units == pytest.approx(245.0, abs=1e-4)
    assert e.trade_spend == pytest.approx(600.0, abs=1e-4)  # 1.00 x 500 + 100
    assert e.incremental_margin == pytest.approx(497.5, abs=1e-3)  # 300x2.00 - 15x1.50 - 40x2.00
    assert e.roi == pytest.approx(-0.1708333, abs=1e-5)
    assert e.verdict == "Loser"
    assert e.depth == pytest.approx(0.20, abs=1e-6) and e.depth_band == "16-25%"


def test_event2_numbers_and_band_edge(res):
    e = ev(res, "E2")
    assert e.baseline_units == pytest.approx(50.0, abs=1e-4)
    assert e.gross_incremental_units == pytest.approx(70.0, abs=1e-4)
    assert e.lift_pct == pytest.approx(1.4, abs=1e-6)
    assert e.post_promo_dip_units == pytest.approx(0.0, abs=1e-4)
    assert e.cannibalized_units == pytest.approx(5.0, abs=1e-4)  # victim A in week 16
    assert e.net_units == pytest.approx(65.0, abs=1e-4)
    assert e.trade_spend == pytest.approx(72.0, abs=1e-4)  # 0.60 x 120
    assert e.incremental_margin == pytest.approx(95.0, abs=1e-3)  # 70x1.50 - 5x2.00
    assert e.roi == pytest.approx(0.3194444, abs=1e-5)
    assert e.verdict == "Profitable"
    assert (
        e.depth == pytest.approx(0.15, abs=1e-6) and e.depth_band == "<=15%"
    )  # exactly 15% belongs to the lowest band


def test_cannibal_pairs(res):
    c = res.cannibal.set_index(["event_code", "victim_sku"])
    assert c.loc[("E1", "B"), "cannibalized_units"] == pytest.approx(15.0, abs=1e-4)
    assert c.loc[("E2", "A"), "cannibalized_units"] == pytest.approx(5.0, abs=1e-4)
    assert ("E1", "C") not in c.index
    assert 0 <= c["confidence"].min() and c["confidence"].max() <= 1


def test_tactic_response_low_evidence(res):
    t = res.tactic_response.set_index(["subcategory", "tactic", "depth_band"])
    assert t.loc[("Fruit", "TPR", "16-25%"), "n_events"] == 1 and bool(
        t.loc[("Fruit", "TPR", "16-25%"), "low_evidence"]
    )
    assert t.loc[("Fruit", "Feature", "<=15%"), "avg_roi"] == pytest.approx(0.3194444, abs=1e-5)


def test_every_number_has_a_fact_with_math(res):
    f = res.findings.set_index("fact_id")
    for m in (
        "baseline_units",
        "gross",
        "lift_pct",
        "dip",
        "cannibalized",
        "net",
        "trade_spend",
        "incremental_margin",
        "roi",
        "depth",
    ):
        assert f"evt:E1:{m}" in f.index, m
    assert f.loc["evt:E1:roi", "value"] == pytest.approx(-0.1708333, abs=1e-5)
    math = f.loc["evt:E1:roi", "math"]
    assert "trade spend" in math["formula"].lower() and len(math["inputs"]) == 2 and math["steps"]
    assert {i["fact_id"] for i in math["inputs"]} == {"evt:E1:incremental_margin", "evt:E1:trade_spend"}
    assert f.loc["evt:E1:lift_pct", "unit"] == "pct" and f.loc["evt:E1:lift_pct", "value"] == pytest.approx(
        150.0, abs=1e-4
    )
    assert f.loc["portfolio:trade_spend", "value"] == pytest.approx(672.0, abs=1e-3)
    assert f.loc["portfolio:incremental_margin", "value"] == pytest.approx(592.5, abs=1e-3)
    assert f.loc["portfolio:roi", "value"] == pytest.approx((592.5 - 672.0) / 672.0, abs=1e-5)
    assert all(f["math"].map(lambda m: bool(m.get("formula"))))


def test_v12_sku_gets_roi_na_but_units_still_computed():
    products, sales, promos = build()
    products.loc[products.sku == "A", "unit_cogs"] = np.nan
    products.at[0, "flags"] = ["V12"]
    r = run_engine(products, sales, promos, CFG)
    e = ev(r, "E1")
    assert e.gross_incremental_units == pytest.approx(300.0, abs=1e-4) and e.trade_spend == pytest.approx(
        600.0, abs=1e-4
    )
    assert pd.isna(e.roi) and e.verdict == "n/a" and pd.isna(e.incremental_margin)
    assert pd.isna(ev(r, "E2").roi)  # victim A has no valid margin -> E2 margin cannot be valued


# ---------------- regression path (long flat series, no victims)
def long_series(n=60, noisy=False):
    u = [(90.0 if i % 2 else 110.0) if noisy else 100.0 for i in range(n)]
    rows = [
        {"sku": "A", "retailer": "R1", "we": wk(i), "units": u[i], "avg_price": 5.0, "acv": 80.0, "flags": []}
        for i in range(n)
    ]
    sales = pd.DataFrame(rows)
    promos = pd.DataFrame(
        [
            {
                "event_code": "E1",
                "sku": "A",
                "retailer": "R1",
                "tactic": "TPR",
                "start": wk(30) - timedelta(days=6),
                "end": wk(31),
                "discount_per_unit": 1.0,
                "fixed_fee": 0.0,
                "flags": [],
            }
        ]
    )
    products = pd.DataFrame(
        [{"sku": "A", "subcategory": "Fruit", "list_price": 5.0, "unit_cogs": 3.0, "flags": []}]
    )
    return products, sales, promos


def test_regression_baseline_is_exact_on_flat_data_and_predicts_at_regular_price():
    products, sales, promos = long_series()
    sales.loc[[30, 31], "units"] = 250.0
    sales.loc[[30, 31], "avg_price"] = 4.0
    sales.loc[32, "units"] = 60.0
    r = run_engine(products, sales, promos, CFG)
    a = r.baseline
    assert set(a["method"]) == {"regression"} and a["n_clean_weeks"].iloc[0] == 56
    assert np.allclose(a["baseline_units"], 100.0, atol=1e-6)
    e = r.events.iloc[0]
    assert e.gross_incremental_units == pytest.approx(
        300.0, abs=1e-4
    ) and e.post_promo_dip_units == pytest.approx(40.0, abs=1e-4)


def test_noise_band_ignores_small_dips_and_counts_big_ones():
    products, sales, promos = long_series(noisy=True)
    sales.loc[[30, 31], "units"] = 250.0
    sales.loc[32, "units"] = 92.0  # shortfall ~8, inside the 1.5 x std band (~15)
    sales.loc[33, "units"] = 40.0  # second post-promo week, shortfall ~60: counted
    r = run_engine(products, sales, promos, CFG)
    e = r.events.iloc[0]
    assert 50 <= e.post_promo_dip_units <= 70
    assert 0.05 < r.baseline["residual_std"].iloc[0] < 0.15


def test_v6_flagged_weeks_are_not_used_in_the_fit():
    products, sales, promos = long_series()
    sales.loc[[30, 31], "units"] = 250.0
    sales.loc[5, "units"] = 0.0
    sales.at[5, "flags"] = ["V6"]
    r = run_engine(products, sales, promos, CFG)
    b = r.baseline
    assert b.loc[b.week_ending == wk(5), "is_excluded"].iloc[0]
    assert np.allclose(
        b[b.is_promo]["baseline_units"], 100.0, atol=1e-6
    )  # the outlier did not drag the baseline down
