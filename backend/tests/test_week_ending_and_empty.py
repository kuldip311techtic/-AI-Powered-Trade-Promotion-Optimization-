"""Week-ending day comes from config (not hard-coded Saturday); no events does not crash the analysis."""

import copy
from datetime import date, timedelta

import pandas as pd
import pytest
from test_engine_fixture import build

from app.config import default_config
from app.engine import ingest as eng
from app.engine.analysis import _tactic_response, run_engine


def cfg_for(day: str) -> dict:
    cfg = copy.deepcopy(default_config())
    cfg["ingestion"]["week_ending_day"] = day
    return cfg


def test_promo_weeks_use_the_configured_week_ending_day_sunday():
    # Mon 2024-01-01 .. Sun 2024-01-14 is exactly two Monday-Sunday weeks, ending Sun Jan 7 and Sun Jan 14
    got = eng.promo_weeks(date(2024, 1, 1), date(2024, 1, 14), cfg_for("Sunday"))
    assert got == [date(2024, 1, 7), date(2024, 1, 14)]
    assert all(d.weekday() == 6 for d in got)


def test_promo_weeks_saturday_default_is_unchanged():
    got = eng.promo_weeks(date(2024, 1, 1), date(2024, 1, 14), cfg_for("Saturday"))
    assert all(d.weekday() == 5 for d in got)
    assert got == [date(2024, 1, 6), date(2024, 1, 13)]


def test_sunday_alignment_applies_the_four_day_rule():
    cfg = cfg_for("Sunday")
    # Wed Jan 3 .. Sat Jan 6 = 4 days of the week ending Sun Jan 7: counts
    assert eng.promo_weeks(date(2024, 1, 3), date(2024, 1, 6), cfg) == [date(2024, 1, 7)]
    # Thu Jan 4 .. Sat Jan 6 = 3 days: does not count
    assert eng.promo_weeks(date(2024, 1, 4), date(2024, 1, 6), cfg) == []


def test_week_ending_weekday_rejects_a_bad_name():
    with pytest.raises(eng.IngestError):
        eng.week_ending_weekday(cfg_for("Funday"))


def test_sunday_week_ending_sales_and_promos_end_to_end():
    """Sunday-ending sales plus a Monday-Sunday promo give promo weeks that exist in the sales data."""
    cfg = cfg_for("Sunday")
    first_sunday = date(2023, 1, 8)
    weeks = [first_sunday + timedelta(days=7 * i) for i in range(30)]
    sales = pd.DataFrame(
        {
            "week_ending": [w.isoformat() for w in weeks],
            "sku": "A",
            "retailer": "R1",
            "units": 100.0,
            "avg_price": 5.0,
        }
    )
    promo_start, promo_end = weeks[10] - timedelta(days=6), weeks[11]
    promos = pd.DataFrame(
        [
            {
                "event_code": "E1",
                "sku": "A",
                "retailer": "R1",
                "tactic": "TPR",
                "start_date": promo_start.isoformat(),
                "end_date": promo_end.isoformat(),
                "discount_per_unit": 1.0,
                "fixed_fee": 0.0,
            }
        ]
    )
    products = pd.DataFrame(
        [{"sku": "A", "subcategory": "Fruit", "list_price": 5.0, "unit_cogs": 3.0, "product_name": "A"}]
    )
    res = eng.validate_and_normalize({"products": products, "sales": sales, "promotions": promos}, cfg)
    assert [i for i in res.issues if i["code"] == "V2"] == []  # Sunday dates are on the week-ending day
    assert len(res.sales) == 30
    assert eng.promo_weeks(promo_start, promo_end, cfg) == [weeks[10], weeks[11]]


def test_tactic_response_with_no_events_returns_an_empty_frame():
    M = default_config()["metrics"]
    for empty in (pd.DataFrame(), pd.DataFrame(columns=["subcategory", "tactic", "depth_band", "roi"])):
        out = _tactic_response(empty, M)
        assert out.empty
        assert list(out.columns) == [
            "subcategory",
            "tactic",
            "depth_band",
            "n_events",
            "avg_lift_pct",
            "avg_roi",
            "low_evidence",
            "spend",
            "margin",
        ]


def test_run_engine_with_no_promotions_does_not_crash():
    products, sales, promos = build()
    res = run_engine(products, sales, promos.iloc[0:0], default_config())
    assert res.events.empty
    assert res.tactic_response.empty
