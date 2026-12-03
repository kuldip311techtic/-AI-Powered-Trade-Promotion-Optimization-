"""Scorecard-mode facts with the math behind them ("show the math" for every number on the scorecard).

Pure. `scorecard_findings(results, cfg)` returns rows
{fact_id, value, unit, label, math{formula, inputs, steps}} for the summary (sum:*), every cut (cut:*),
the data-quality counts (qa:*) and every event (evt:{code}:*).
The ids are the ones listed under `fact_ids` in the results JSON.
"""

from __future__ import annotations

from app.engine.scorecard import CUT_FACT_METRICS, CUT_FIELDS, EVENT_FACTS, cut_prefix
from app.engine.scorecard_readout import results_facts


def _usd(v):
    return f"-${abs(v):,.2f}" if v < 0 else f"${v:,.2f}"


def _n(v):
    return f"{v:,.1f}"


def _inp(name, value, unit=None, fact_id=None):
    v = value if isinstance(value, str) else float(value)
    return {"name": name, "value": v, "unit": unit, "fact_id": fact_id}


EVENT_LABELS = {
    "depth": ("pct", "Depth"),
    "baseline_units": ("units", "Baseline units (promo weeks)"),
    "promo_week_units": ("units", "Actual units in promo weeks"),
    "gross": ("units", "Extra (incremental) units"),
    "dip": ("units", "Post-promo dip (units)"),
    "lift_pct": ("pct", "Lift"),
    "trade_spend": ("usd", "Trade spend"),
    "incremental_margin": ("usd", "Incremental margin"),
    "roi": ("ratio", "ROI"),
}
BASELINE_FORMULA = (
    "Baseline units = sum of the weekly baseline over the promo weeks. The baseline is what the SKU "
    "would normally have sold: fitted on non-promo weeks only, leaving out the weeks right after each promo."
)
SPEND_FORMULA = (
    "Trade spend = the event's total cost as recorded (actual, else latest estimate, else forecast); "
    "when no total is given, discount per unit x units + fixed fee"
)


def _event_math(e: dict, results: dict) -> dict[str, dict]:
    """fact suffix -> math, for one event row of the results JSON."""
    ids = e.get("fact_ids", {})
    S = results["settings"]
    out: dict[str, dict] = {}
    disc, reg = e.get("discount_per_unit"), e.get("regular_price")
    if disc is None and e["depth_pct"] is not None and reg is not None:
        disc = e["depth_pct"] / 100 * reg

    out["depth"] = {
        "formula": "Depth = 1 - promoted shelf price / everyday shelf price (from the trade-promotion "
        "record); or discount per unit / regular price when only a discount is given",
        "inputs": ([_inp("Regular price", reg, "usd")] if reg is not None else [])
        + ([_inp("Discount per unit", disc, "usd")] if disc is not None else []),
        "steps": [f"Depth = {(e['depth_pct'] or 0):.1f}% (band {e['depth_band']})"],
    }
    steps = [
        f"Sum of the weekly baseline over {e['n_weeks']} promo week(s) = {_n(e['baseline_units'])} units"
    ]
    if e["limited_baseline"]:
        steps.append("Not enough baseline data: fewer clean weeks than the minimum, so this is less reliable")
    out["baseline_units"] = {
        "formula": BASELINE_FORMULA,
        "inputs": [
            _inp("Baseline method", e["baseline_method"]),
            _inp("Promo weeks", e["n_weeks"], "weeks"),
            _inp("Clean weeks in the history", e["n_clean_weeks"], "weeks"),
        ],
        "steps": steps,
    }
    out["promo_week_units"] = {
        "formula": "Actual units = sum of the units sold over the promo weeks",
        "inputs": [_inp("Promo weeks", e["n_weeks"], "weeks")],
        "steps": [f"Sum of actual units = {_n(e['actual_units'])}"],
    }
    dip = e.get("post_promo_dip_units")
    gross_inputs = [
        _inp("Actual units", e["actual_units"], "units", ids.get("actual_units")),
        _inp("Baseline units", e["baseline_units"], "units", ids.get("baseline_units")),
    ]
    gross_formula = "Incremental (extra) units = actual units - baseline units over the promo weeks"
    gross_steps = [
        f"{_n(e['actual_units'])} - {_n(e['baseline_units'])} = {_n(e['actual_units'] - e['baseline_units'])}"
    ]
    if dip is not None:
        out["dip"] = {
            "formula": "Post-promo dip = how far sales fall below the baseline in the 2 weeks after the "
            "event (shoppers stocked up during the promotion). Only weeks clearly below normal variation "
            "count.",
            "inputs": [],
            "steps": [f"Dip over the 2 weeks after the event = {_n(dip)} units"],
        }
        gross_formula += " - the post-promo dip"
        gross_inputs.append(_inp("Post-promo dip", dip, "units", ids.get("post_promo_dip_units")))
        gross_steps.append(f"minus the dip {_n(dip)}")
    gross_steps.append(f"Incremental units = {_n(e['incremental_units'])}")
    out["gross"] = {"formula": gross_formula, "inputs": gross_inputs, "steps": gross_steps}
    if e["lift_pct"] is not None:
        out["lift_pct"] = {
            "formula": "Lift % = incremental units / baseline units (extra sales compared with normal sales)",
            "inputs": [
                _inp("Incremental units", e["incremental_units"], "units", ids.get("incremental_units")),
                _inp("Baseline units", e["baseline_units"], "units", ids.get("baseline_units")),
            ],
            "steps": [f"{_n(e['incremental_units'])} / {_n(e['baseline_units'])} = {e['lift_pct']:.1f}%"],
        }
    spend = e["trade_spend"]
    if spend is not None:
        out["trade_spend"] = {
            "formula": SPEND_FORMULA,
            "inputs": [],
            "steps": [f"Trade spend = {_usd(spend)}"],
        }
    plan = S["roi_formula"] == "plan" and not S["spend_includes_discount_funding"]
    margin = e.get("unit_margin")
    if e["incremental_margin"] is not None and margin is not None:
        inputs = [
            _inp("Incremental units", e["incremental_units"], "units", ids.get("incremental_units")),
            _inp(f"Unit margin ({e['margin_source']})", margin, "usd"),
        ]
        steps = [f"{_n(e['incremental_units'])} x {_usd(margin)} = {_usd(e['incremental_units'] * margin)}"]
        formula = "Incremental margin = incremental units x unit margin"
        if plan and disc is not None:
            formula += " - baseline units x discount per unit"
            inputs.append(_inp("Discount per unit", disc, "usd"))
            steps.append(
                f"minus baseline units x discount per unit: {_n(e['baseline_units'])} x {_usd(disc)}"
                f" = {_usd(e['baseline_units'] * disc)}"
            )
        steps.append(f"Incremental margin = {_usd(e['incremental_margin'])}")
        out["incremental_margin"] = {"formula": formula, "inputs": inputs, "steps": steps}
    if e["roi"] is not None and spend is not None:
        formula = "ROI = (incremental margin - trade spend) / trade spend (profit earned per dollar spent)"
        if S["spend_includes_discount_funding"]:
            formula += "; spend already includes the discount funding, so there is no discount term"
        out["roi"] = {
            "formula": formula,
            "inputs": [
                _inp("Incremental margin", e["incremental_margin"], "usd", ids.get("incremental_margin")),
                _inp("Trade spend", spend, "usd", ids.get("trade_spend")),
            ],
            "steps": [
                f"({_usd(e['incremental_margin'])} - {_usd(spend)}) / {_usd(spend)} "
                f"= {e['roi'] * 100:.1f}% -> {e['verdict']}"
            ],
        }
    return out


SUM_FORMULA = {
    "n_events": "Promotions analysed = one event per run of consecutive promo weeks for a SKU",
    "n_skus": "SKUs with promotions = distinct SKUs among the events",
    "total_incremental_units": "Extra units = sum of every event's incremental units",
    "avg_lift_pct": "Average lift = mean of the events' lift %",
    "overall_lift_pct": "Overall lift = total incremental units / total baseline units",
    "total_spend": "Trade spend on record = sum of the events that have a spend figure",
    "roi": "ROI = (sum of incremental margin - sum of trade spend) / sum of trade spend, "
    "over events that have both a margin and a spend figure",
}
CUT_FORMULA = {
    "n_events": "Events in this group",
    "avg_lift_pct": "Average lift = mean of the group's event lifts",
    "total_incremental_units": "Extra units = sum of the group's incremental units",
    "avg_incremental_units": "Extra units per event = total extra units / events",
    "avg_roi": "ROI = (sum of incremental margin - sum of spend) / sum of spend, "
    "over events with a margin and a spend figure",
    "total_spend": "Trade spend = sum of the group's recorded spend",
}


def scorecard_findings(results: dict, cfg: dict) -> list[dict]:
    rows: list[dict] = []
    base = results_facts(results, cfg)
    S, V = results["summary"], results["settings"]["verdicts"]

    def add(fid, formula, inputs=(), steps=()):
        fact = base.get(fid)
        if fact:
            rows.append({**fact, "math": {"formula": formula, "inputs": list(inputs), "steps": list(steps)}})

    def eq(fid):
        return f"{base[fid]['label']} = {base[fid]['value']:,.1f}"

    n_in = [_inp("Promotions", S["n_events"], "count", "sum:n_events")]
    for k, formula in SUM_FORMULA.items():
        fid = f"sum:{k}"
        if fid in base:
            add(fid, formula, n_in if k != "n_events" else [], [eq(fid)])
    w, lo = f"{V['worked_above']:.0%}", f"{V['lost_below']:.0%}"
    for key, lab in V["labels"].items():
        fid = f"sum:verdict:{key}"
        add(
            fid,
            f"Promotions rated '{lab}'. ROI above {w} = Worked, between {lo} and {w} = Broke even, "
            f"below {lo} = Lost money; no ROI = not rated",
            [],
            [f"{lab}: {S['verdict_counts'].get(lab, 0)} events"],
        )
    for dim, field in CUT_FIELDS.items():
        for r in results["cuts"][dim]:
            pre = cut_prefix(field, r[field])
            note = ["Low evidence: fewer events than the minimum"] if r["low_evidence"] else []
            ev_in = [_inp("Events", r["n_events"], "count", f"{pre}:n_events")]
            for m in CUT_FACT_METRICS:
                fid = f"{pre}:{m}"
                if fid in base:
                    add(
                        fid,
                        CUT_FORMULA[m],
                        ev_in if m != "n_events" else [],
                        [f"{r[field]}: {eq(fid)}"] + note,
                    )
    for fid in base:
        if fid.startswith("qa:"):
            add(fid, base[fid]["label"] + " (a data-quality count from this run)", [], [eq(fid)])
    for e in results["events"]:
        maths = _event_math(e, results)
        for field, suffix in EVENT_FACTS.items():
            if e.get(field) is None or suffix not in maths:
                continue
            unit, label = EVENT_LABELS[suffix]
            rows.append(
                {
                    "fact_id": f"evt:{e['event_code']}:{suffix}",
                    "value": float(e[field]),
                    "unit": unit,
                    "label": label,
                    "math": maths[suffix],
                }
            )
    return rows
