"""M3 rules on small hand-built event tables (independent of the generator)."""

from datetime import date, timedelta

import pandas as pd
import pytest

from app.config import default_config
from app.engine.rules import run_rules

CFG = default_config()
D0 = date(2023, 3, 5)


def ev(
    code,
    sku="A",
    ret="R1",
    tac="TPR",
    sub="Fruit",
    start_wk=0,
    n_weeks=1,
    band="16-25%",
    spend=1000.0,
    roi=-0.3,
    gross=500.0,
    cann=0.0,
    dip=0.0,
    m_own=2.0,
):
    s = D0 + timedelta(weeks=start_wk)
    return {
        "event_code": code,
        "sku": sku,
        "retailer": ret,
        "tactic": tac,
        "subcategory": sub,
        "start": s,
        "end": s + timedelta(days=7 * n_weeks - 1),
        "depth_band": band,
        "trade_spend": spend,
        "incremental_margin": spend * (1 + roi),
        "roi": roi,
        "gross_incremental_units": gross,
        "cannibalized_units": cann,
        "post_promo_dip_units": dip,
        "m_own": m_own,
        "verdict": "x",
    }


NOCAN = pd.DataFrame(
    columns=["event_code", "victim_sku", "retailer", "cannibalized_units", "confidence", "victim_margin"]
)


def rules(rows, cannibal=NOCAN, weeks=104.0, as_of=date(2024, 12, 28)):
    return run_rules(pd.DataFrame(rows), cannibal, weeks, as_of, CFG)


def by_rule(res, rid):
    return [c for c in res.candidates if c["rule_id"] == rid]


def test_R1_stop_needs_two_losers_in_last_three_and_priority_is_spend_times_gap():
    rows = [ev("e1", roi=0.6, start_wk=0), ev("e2", roi=-0.2, start_wk=10), ev("e3", roi=-0.4, start_wk=20)]
    res = rules(rows)
    (c,) = by_rule(res, "R1")
    assert (
        c["action"] == "Stop TPR promotions on A at R1" and c["n_events"] == 3 and c["confidence"] == "High"
    )
    mean_roi = (sum(r["incremental_margin"] for r in rows) - 3000) / 3000  # spend-weighted ROI of the last 3
    annual = 3000 * 52 / 104
    assert c["roi_gap"] == pytest.approx(-mean_roi) and c["annual_spend"] == pytest.approx(annual)
    assert c["priority"] == pytest.approx(annual * -mean_roi)
    assert not by_rule(
        rules([ev("e1", roi=-0.2), ev("e2", roi=0.3, start_wk=10), ev("e3", roi=0.2, start_wk=20)]), "R1"
    )
    old = [
        ev("o1", roi=-0.5, start_wk=0),
        ev("o2", roi=-0.5, start_wk=8),
        ev("e1", roi=0.4, start_wk=20),
        ev("e2", roi=0.4, start_wk=30),
        ev("e3", roi=0.4, start_wk=40),
    ]
    assert not by_rule(rules(old), "R1")  # only the LAST three events count


def test_R2_scale_and_frequency_cap():
    rows = [ev("e1", roi=0.7, start_wk=60), ev("e2", roi=0.9, start_wk=70), ev("e3", roi=0.1, start_wk=80)]
    res = rules(rows)
    (c,) = by_rule(res, "R2")
    assert (
        c["action"] == "Run TPR on A at R1 more often" and c["n_events"] == 2 and c["confidence"] == "Medium"
    )
    crowded = rows + [
        ev(f"x{i}", roi=0.0, start_wk=82 + 3 * i) for i in range(2)
    ]  # 5 events in the last 52 weeks >= cap 4
    assert not by_rule(rules(crowded), "R2")
    assert not by_rule(
        rules([ev("e1", roi=0.7), ev("e2", roi=0.4, start_wk=10)]), "R2"
    )  # needs two events at >= 0.5


def test_R3_change_tactic_needs_gap_and_two_events_each():
    rows = [
        ev("a1", tac="Display", roi=0.5),
        ev("a2", tac="Display", roi=0.6, start_wk=10),
        ev("b1", tac="BOGO", roi=-0.1, start_wk=20),
        ev("b2", tac="BOGO", roi=-0.2, start_wk=30),
    ]
    (c,) = by_rule(rules(rows), "R3")
    assert (
        c["action"] == "Switch Fruit promotions at R1 from BOGO to Display"
        and c["roi_gap"] == pytest.approx(0.7, abs=0.01)
        and c["n_events"] == 2
    )
    one_each = [ev("a1", tac="Display", roi=0.5), ev("b1", tac="BOGO", roi=-0.1, start_wk=20)]
    assert not by_rule(rules(one_each), "R3")
    small = [
        ev("a1", tac="Display", roi=0.1),
        ev("a2", tac="Display", roi=0.1, start_wk=10),
        ev("b1", tac="BOGO", roi=-0.1, start_wk=20),
        ev("b2", tac="BOGO", roi=-0.1, start_wk=30),
    ]
    assert not by_rule(rules(small), "R3")  # gap 0.2 < 0.3


def test_R4_reduce_depth_when_deeper_band_is_worse():
    rows = [
        ev("s1", band="<=15%", roi=0.4),
        ev("s2", band="<=15%", roi=0.5, start_wk=10),
        ev("d1", band=">25%", roi=-0.3, start_wk=20),
        ev("d2", band=">25%", roi=-0.2, start_wk=30),
    ]
    (c,) = by_rule(rules(rows), "R4")
    assert c["action"] == "Reduce TPR depth on Fruit from the >25% band to the <=15% band"
    assert c["fact_ids"][0] == "tactic:Fruit:TPR:<=15%:roi" or "tactic:Fruit:TPR:<=15%:roi" in c["fact_ids"]
    better_deep = [
        ev("s1", band="<=15%", roi=-0.4),
        ev("s2", band="<=15%", roi=-0.5, start_wk=10),
        ev("d1", band=">25%", roi=0.3, start_wk=20),
        ev("d2", band=">25%", roi=0.2, start_wk=30),
    ]
    assert not by_rule(rules(better_deep), "R4")


def test_R5_cannibalization_share_threshold_is_30_percent():
    cann = pd.DataFrame(
        [
            {
                "event_code": "e1",
                "victim_sku": "B",
                "retailer": "R1",
                "cannibalized_units": 160.0,
                "confidence": 0.9,
                "victim_margin": 1.5,
            }
        ]
    )
    assert by_rule(rules([ev("e1", gross=500, cann=160)], cann), "R5")  # 32%
    assert not by_rule(rules([ev("e1", gross=500, cann=140)], cann), "R5")  # 28%
    c = by_rule(rules([ev("e1", gross=500, cann=160)], cann), "R5")[0]
    assert c["roi_gap"] == pytest.approx(160 * 1.5 / 1000)


def test_R6_retime_on_dip_or_close_spacing():
    assert by_rule(rules([ev("e1", gross=500, dip=130)]), "R6")  # 26% dip
    assert not by_rule(rules([ev("e1", gross=500, dip=100)]), "R6")  # 20%
    close = [
        ev("e1", start_wk=0, n_weeks=2),
        ev("e2", start_wk=5, n_weeks=1),
    ]  # gap between events = 3 weeks (< 4)
    c = by_rule(rules(close), "R6")
    assert c and c[0]["roi_gap"] == pytest.approx(0.05)
    far = [ev("e1", start_wk=0, n_weeks=2), ev("e2", start_wk=8, n_weeks=1)]
    assert not by_rule(rules(far), "R6")


def test_confidence_levels_and_low_evidence_caveat():
    one = rules([ev("e1", gross=500, dip=200)])
    c = by_rule(one, "R6")[0]
    assert c["confidence"] == "Low" and "low evidence" in c["caveat"]
    two = by_rule(rules([ev("e1", gross=500, dip=200), ev("e2", start_wk=20, gross=500, dip=200)]), "R6")[0]
    assert two["confidence"] == "Medium" and two["caveat"] is None
    three = by_rule(rules([ev(f"e{i}", start_wk=20 * i, gross=500, dip=200) for i in range(3)]), "R6")[0]
    assert three["confidence"] == "High"


def test_top_10_cap_ordering_and_fact_ids_exist():
    rows = []
    for i in range(14):
        rows += [
            ev(f"a{i}", sku=f"S{i}", roi=-0.2 - i * 0.01, start_wk=0, spend=1000 + 100 * i),
            ev(f"b{i}", sku=f"S{i}", roi=-0.3, start_wk=10, spend=1000),
        ]
    res = rules(rows)
    assert len(res.candidates) == 10 and res.all_candidates >= 14
    pr = [c["priority"] for c in res.candidates]
    assert pr == sorted(pr, reverse=True) and [c["rank"] for c in res.candidates] == list(range(1, 11))
    known = set(res.findings["fact_id"]) | {f"evt:{r['event_code']}:roi" for r in rows}
    assert all(f in known for c in res.candidates for f in c["fact_ids"])


def test_shortlist_top5_needs_two_events_and_reports_min_max():
    rows = []
    for i, roi in enumerate([0.9, 0.7, 0.5, 0.3, 0.2, 0.1, 0.6]):
        rows += [
            ev(f"p{i}", sku=f"S{i}", roi=roi + 0.1, start_wk=0),
            ev(f"q{i}", sku=f"S{i}", roi=roi - 0.1, start_wk=10),
        ]
    rows.append(ev("solo", sku="SOLO", roi=5.0))  # one event: not eligible
    rows += [
        ev("n1", sku="NEG", roi=-0.4),
        ev("n2", sku="NEG", roi=-0.3, start_wk=10),
    ]  # loses money on average: not shortlisted
    res = rules(rows)
    assert [r["sku"] for r in res.shortlist] == ["S0", "S1", "S6", "S2", "S3"] and len(res.shortlist) == 5
    top = res.shortlist[0]
    assert (
        top["n_events"] == 2
        and top["roi_min"] == pytest.approx(0.8)
        and top["roi_max"] == pytest.approx(1.0)
        and top["avg_roi"] == pytest.approx(0.9)
    )
    assert {"short:1:avg_roi", "short:1:roi_min", "short:1:roi_max"} <= set(res.findings["fact_id"])
