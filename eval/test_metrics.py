"""Unit tests for the scoring helpers in eval/metrics.py, on tiny hand-made tables."""

import pandas as pd

from eval.metrics import per_event_table, score_s3, worst_events


def _truth() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "event_code": ["A", "B", "C"],
            "sku": ["S1", "S2", "S3"],
            "retailer": ["R", "R", "R"],
            "tactic": ["TPR", "BOGO", "Feature"],
            "gross_incremental_units": [100.0, 200.0, 300.0],
            "roi": [0.6, -0.2, 0.1],
            "verdict": ["Strong", "Loser", "Profitable"],
        }
    )


def _est(rois: list[float], gross: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "event_code": ["A", "B", "C"],
            "gross_incremental_units": gross,
            "roi": rois,
            "verdict": ["Strong", "Loser", "Profitable"],
        }
    )


def test_roi_sign_accuracy_counts_matching_signs():
    table = per_event_table(_truth(), _est([0.4, 0.3, 0.2], [110, 190, 330]))
    s3 = score_s3(table)
    assert s3["n_events"] == 3
    assert s3["value"] == round(
        2 / 3, 4
    )  # event B flipped from Loser to a positive ROI
    assert s3["status"] == "FAIL"  # target is 0.90


def test_worst_events_sorted_by_gross_error():
    table = per_event_table(_truth(), _est([0.6, -0.2, 0.1], [100, 100, 330]))
    worst = worst_events(table, 2)
    assert list(worst["event_code"]) == ["B", "C"]  # 50% and 10% error; A is exact


def test_events_without_an_estimate_are_kept_in_the_table():
    est = _est([0.6, -0.2, 0.1], [100, 200, 300]).iloc[:2]
    table = per_event_table(_truth(), est)
    assert len(table) == 3  # nothing silently dropped
    assert pd.isna(table.loc[table["event_code"] == "C", "est_gross"]).all()
