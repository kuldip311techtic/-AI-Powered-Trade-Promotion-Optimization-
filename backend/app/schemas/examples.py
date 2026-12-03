"""Example JSON per endpoint.

tests/backend/test_api_contract.py validates each against its schema and checks docs/api_contract.md.

Numbers are internally consistent for one event (PR-482913):
 baseline 1,200 · gross 960 (lift 80.0%) · dip 150 · cannibalized 130 · net 680 · promo-week units 2,160
 trade spend = 0.72 x 2,160 + 0 = $1,555.20 · margin m = $1.85 (victim $1.70)
 incremental margin = 960 x 1.85 - 130 x 1.70 - 150 x 1.85 = $1,277.50
 ROI = (1,277.50 - 1,555.20) / 1,555.20 = -17.9% -> Loser
"""

from __future__ import annotations

TENANT = "00000000-0000-0000-0000-000000000001"
DS = "6f1d2c4e-3b7a-4c55-9a0e-2d8f5b1c7a10"
RUN = "b3a9e8d2-71c4-4f0a-8e66-0c5d9a2f4b31"
EVT = "d41c7e90-5a2b-4b8d-b6f3-91e0a7c3d852"

RUN_OUT = {
    "id": RUN,
    "dataset_id": DS,
    "dataset_name": "dev workbook",
    "status": "completed",
    "engine_version": "1.0",
    "created_at": "2026-12-02T10:15:00Z",
    "started_at": "2026-12-02T10:15:01Z",
    "finished_at": "2026-12-02T10:15:49Z",
    "duration_s": 48.2,
    "message": None,
    "n_events": 150,
    "llm_cost_usd": 0.0412,
    "mode": "scorecard",
}


def m(label, value, unit, fact_id):
    return {"label": label, "value": value, "unit": unit, "fact_id": fact_id}


CARD = {
    "rank": 1,
    "rule_id": "R1",
    "title": "Stop the 18% TPR on Berry Bites at Mass A",
    "action": "Stop TPR promotions on SS4821 at Mass A",
    "why": "Two of the last three TPR events lost money (ROI -17.9% and -9.4%).",
    "expected_impact": "About $18,400 of annual trade spend no longer committed at a negative return.",
    "fact_ids": ["evt:PR-482913:roi", "rule:R1:SS4821:Mass A:TPR:annual_spend"],
    "caveats": [],
    "confidence": "Medium",
    "priority": 4120.5,
    "source": "llm",
    "grounding_ok": True,
}
SUMMARY = {
    "text": "Across 150 events, trade spend was $412,300 and incremental margin $301,900, "
    "a portfolio ROI of -26.8%. "
    "40.0% of events lost money; the largest leak is TPR at Mass A.",
    "fact_ids": ["portfolio:trade_spend", "portfolio:incremental_margin", "portfolio:roi"],
    "source": "llm",
    "grounding_ok": True,
}
EVENT_METRICS = {
    "baseline_units": m("Baseline units (promo weeks)", 1200, "units", "evt:PR-482913:baseline_units"),
    "gross_incremental_units": m("Gross incremental units", 960, "units", "evt:PR-482913:gross"),
    "lift_pct": m("Lift", 80.0, "pct", "evt:PR-482913:lift_pct"),
    "post_promo_dip_units": m("Post-promo dip units", 150, "units", "evt:PR-482913:dip"),
    "cannibalized_units": m("Cannibalized units", 130, "units", "evt:PR-482913:cannibalized"),
    "net_units": m("Net units", 680, "units", "evt:PR-482913:net"),
    "trade_spend": m("Trade spend", 1555.20, "usd", "evt:PR-482913:trade_spend"),
    "incremental_margin": m("Incremental margin", 1277.50, "usd", "evt:PR-482913:incremental_margin"),
    "roi": m("ROI", -0.179, "ratio", "evt:PR-482913:roi"),
}

EXAMPLES: dict[tuple[str, str], dict] = {
    ("GET", "/api/health"): {
        "status": "ok",
        "version": "0.1.0",
        "database": "ok",
        "tenant_id": TENANT,
        "engine_version": "1.0",
        "llm_mode": "template",
        "mode": "scorecard",
    },
    ("POST", "/api/datasets"): None,  # same shape as GET below
    ("PUT", "/api/datasets/{dataset_id}/mapping"): None,
    ("GET", "/api/datasets/{dataset_id}"): {
        "id": DS,
        "name": "dev workbook",
        "status": "validated",
        "created_at": "2026-12-02T10:14:12Z",
        "row_accounting": {
            "sales": {"input": 7493, "loaded": 7483, "excluded": 10},
            "promotions": {"input": 155, "loaded": 150, "excluded": 5},
            "products": {"input": 20, "loaded": 18, "excluded": 2},
        },
        "summary": {
            "n_skus": 18,
            "n_retailers": 4,
            "n_events": 150,
            "n_weeks": 104,
            "week_min": "2023-01-07",
            "week_max": "2024-12-28",
            "issue_counts": {"V1": 3, "V2": 3, "V3": 3},
        },
        "mapping": {
            "sales": [
                {
                    "canonical": "week_ending",
                    "required": True,
                    "source_column": "Week Ending Date",
                    "score": 1.0,
                    "suggested_by": "alias",
                },
                {
                    "canonical": "sku",
                    "required": True,
                    "source_column": "UPC/Item",
                    "score": 1.0,
                    "suggested_by": "saved",
                },
                {
                    "canonical": "acv",
                    "required": False,
                    "source_column": None,
                    "score": 0.0,
                    "suggested_by": "none",
                },
            ],
        },
        "unmapped_source_columns": {"sales": ["Store Count"]},
        "issues": [
            {
                "code": "V1",
                "severity": "warning",
                "fix": "Duplicate row excluded; first occurrence kept",
                "file": "sales",
                "locator": "sku=SS4821;retailer=Mass A;week_ending=2023-05-06",
                "message": "duplicate sku/retailer/week; first occurrence kept",
                "handling": "exclude_row",
                "rows_affected": 1,
            },
            {
                "code": "V8",
                "severity": "warning",
                "fix": "Start and end dates swapped",
                "file": "promotions",
                "locator": "event_code=PR-482913",
                "message": "end_date before start_date; dates swapped",
                "handling": "auto_fix_swap",
                "rows_affected": 1,
            },
        ],
    },
    ("POST", "/api/runs"): RUN_OUT,
    ("GET", "/api/runs"): {"runs": [RUN_OUT]},
    ("GET", "/api/runs/{run_id}"): {
        "run": RUN_OUT,
        "headline": {
            "trade_spend": m("Total trade spend", 412300.0, "usd", "portfolio:trade_spend"),
            "incremental_margin": m(
                "Total incremental margin", 301900.0, "usd", "portfolio:incremental_margin"
            ),
            "roi": m("Portfolio ROI", -0.268, "ratio", "portfolio:roi"),
            "n_events": m("Events analysed", 150, "count", "portfolio:n_events"),
        },
        "verdict_counts": {"Strong": 15, "Profitable": 45, "Loser": 90},
        "executive_summary": SUMMARY,
        "top_recommendations": [CARD],
    },
    ("GET", "/api/runs/{run_id}/scorecard"): {
        "run_id": RUN,
        "rows": [
            {
                "event_id": EVT,
                "event_code": "PR-482913",
                "sku": "SS4821",
                "product_name": "SproutSnacks Berry Bites",
                "subcategory": "Fruit Snacks",
                "retailer": "Mass A",
                "tactic": "TPR",
                "depth": m("Depth", 18.0, "pct", "evt:PR-482913:depth"),
                "start_date": "2024-03-03",
                "end_date": "2024-03-16",
                "n_weeks": 2,
                "lift_pct": EVENT_METRICS["lift_pct"],
                "gross_incremental_units": EVENT_METRICS["gross_incremental_units"],
                "net_units": EVENT_METRICS["net_units"],
                "trade_spend": EVENT_METRICS["trade_spend"],
                "incremental_margin": EVENT_METRICS["incremental_margin"],
                "roi": EVENT_METRICS["roi"],
                "verdict": "Loser",
                "flags": [],
            }
        ],
    },
    ("GET", "/api/runs/{run_id}/events/{event_id}"): {
        "event_id": EVT,
        "event_code": "PR-482913",
        "sku": "SS4821",
        "retailer": "Mass A",
        "tactic": "TPR",
        "tactic_raw": "Price Cut",
        "start_date": "2024-03-03",
        "end_date": "2024-03-16",
        "baseline_method": "regression",
        "residual_std": 31.4,
        "verdict": "Loser",
        "metrics": EVENT_METRICS,
        "weekly": [
            {"week_ending": "2024-02-24", "actual_units": 590, "baseline_units": 600, "phase": "clean"},
            {"week_ending": "2024-03-09", "actual_units": 1110, "baseline_units": 600, "phase": "promo"},
            {"week_ending": "2024-03-16", "actual_units": 1050, "baseline_units": 600, "phase": "promo"},
            {"week_ending": "2024-03-23", "actual_units": 470, "baseline_units": 600, "phase": "post_promo"},
        ],
        "cannibal_pairs": [
            {
                "victim_sku": "SS4822",
                "victim_name": "SproutSnacks Tropical Twists",
                "cannibalized_units": m(
                    "Cannibalized units from SS4822", 130, "units", "evt:PR-482913:cannibal:SS4822"
                ),
                "confidence": 0.72,
            }
        ],
        "flags": [],
    },
    ("GET", "/api/runs/{run_id}/tactics"): {
        "run_id": RUN,
        "cells": [
            {
                "subcategory": "Fruit Snacks",
                "tactic": "TPR",
                "depth_band": "16-25%",
                "n_events": 9,
                "avg_lift_pct": m("Average lift", 95.0, "pct", "tactic:Fruit Snacks:TPR:16-25%:lift"),
                "avg_roi": m("Average ROI", -0.12, "ratio", "tactic:Fruit Snacks:TPR:16-25%:roi"),
                "low_evidence": False,
            },
            {
                "subcategory": "Fruit Snacks",
                "tactic": "BOGO",
                "depth_band": ">25%",
                "n_events": 1,
                "avg_lift_pct": m("Average lift", 310.0, "pct", "tactic:Fruit Snacks:BOGO:>25%:lift"),
                "avg_roi": m("Average ROI", -0.31, "ratio", "tactic:Fruit Snacks:BOGO:>25%:roi"),
                "low_evidence": True,
            },
        ],
    },
    ("GET", "/api/runs/{run_id}/recommendations"): {
        "run_id": RUN,
        "mode": "llm",
        "grounding_ok": True,
        "executive_summary": SUMMARY,
        "cards": [CARD],
        "shortlist": [
            {
                "rank": 1,
                "sku": "SS4830",
                "retailer": "Club D",
                "tactic": "Display",
                "depth_band": "16-25%",
                "n_events": 3,
                "avg_roi": m("Average ROI", 0.84, "ratio", "short:1:avg_roi"),
                "roi_min": m("Lowest ROI", 0.52, "ratio", "short:1:roi_min"),
                "roi_max": m("Highest ROI", 1.12, "ratio", "short:1:roi_max"),
            }
        ],
    },
    ("GET", "/api/runs/{run_id}/facts/{fact_id}"): {
        "fact_id": "evt:PR-482913:roi",
        "label": "ROI",
        "value": -0.179,
        "unit": "ratio",
        "formula": "ROI = (incremental margin - trade spend) / trade spend",
        "inputs": [
            {
                "name": "Incremental margin",
                "value": 1277.50,
                "unit": "usd",
                "fact_id": "evt:PR-482913:incremental_margin",
            },
            {"name": "Trade spend", "value": 1555.20, "unit": "usd", "fact_id": "evt:PR-482913:trade_spend"},
        ],
        "steps": [
            "Incremental margin = 960 x $1.85 - 130 x $1.70 - 150 x $1.85 = $1,277.50",
            "Trade spend = $0.72 x 2,160 + $0.00 = $1,555.20",
            "ROI = ($1,277.50 - $1,555.20) / $1,555.20 = -17.9%",
        ],
    },
}
EXAMPLES[("GET", "/api/runs/{run_id}/results.json")] = {
    "schema": "scorecard_results_v1",
    "mode": "scorecard",
    "run_id": RUN,
    "engine_version": "1.0",
    "settings": {
        "verdicts": {
            "worked_above": 0.2,
            "lost_below": -0.2,
            "labels": {
                "worked": "Worked",
                "broke_even": "Broke even",
                "lost": "Lost money",
                "unrated": "n/a",
            },
        },
        "roi_formula": "standard",
        "spend_includes_discount_funding": False,
        "margin_pct": None,
        "margin_sources": {"none": 12},
        "depth_bands": ["<15%", "15-25%", ">25%"],
        "low_evidence_below_events": 2,
    },
    "units": {
        "lift_pct": "percent (25.3 = 25.3%)",
        "roi": "ratio (0.2 = 20%); null when margin or spend is missing",
    },
    "summary": {
        "n_events": 12,
        "total_incremental_units": 5400.0,
        "avg_lift_pct": 31.5,
        "roi": None,
        "roi_available": False,
        "ranking_basis": "incremental_units_and_lift",
    },
    "events": [
        {
            "event_code": "E-1",
            "sku": "SKU-A",
            "retailer": "Retailer 1",
            "tactic": "TPR",
            "depth_pct": 20.0,
            "depth_band": "15-25%",
            "baseline_units": 1000.0,
            "incremental_units": 450.0,
            "lift_pct": 45.0,
            "trade_spend": 900.0,
            "roi": None,
            "roi_reason": "needs margin data",
            "verdict": "n/a",
            "limited_baseline": False,
        }
    ],
    "cuts": {
        "by_tactic": [
            {
                "tactic": "TPR",
                "rank": 1,
                "n_events": 8,
                "avg_lift_pct": 33.0,
                "avg_roi": None,
                "low_evidence": False,
            }
        ],
        "by_depth_band": [],
        "by_sku": [],
    },
    "baseline": {"method_counts": {"regression": 3, "fallback_median": 2}, "min_clean_weeks": 26},
    "data_quality": {
        "warnings": [{"code": "V12", "severity": "warning", "message": "no unit cost", "issues": 1}]
    },
    "caveats": [
        {"id": "needs_margin_data", "text": "ROI is not shown ...", "fact_ids": ["qa:events_no_margin"]}
    ],
    "readout": {
        "source": "llm",
        "headline": {"text": "12 promotions sold 5,400 extra units ...", "fact_ids": ["sum:n_events"]},
        "takeaways": [],
        "try_next": [],
        "caveats": [],
    },
}
EXAMPLES[("POST", "/api/datasets")] = EXAMPLES[("GET", "/api/datasets/{dataset_id}")]
EXAMPLES[("PUT", "/api/datasets/{dataset_id}/mapping")] = EXAMPLES[("GET", "/api/datasets/{dataset_id}")]
