"""Tactic cells and shortlist rows must accept a promotion with no known depth ("n/a"), as uploads from a TPM
export often have (the /tactics endpoint answered 500 on it)."""

from app.schemas import api as S

METRIC = {"value": None, "unit": "pct", "fact_id": None, "label": "x"}


def test_tactic_cell_accepts_unknown_depth_band():
    for band in ("<=15%", "16-25%", ">25%", "n/a", "Unknown depth", "<15%"):
        S.TacticCell(
            subcategory="Pouches",
            tactic="TPR",
            depth_band=band,
            n_events=1,
            avg_lift_pct=METRIC,
            avg_roi=METRIC,
            low_evidence=True,
        )
