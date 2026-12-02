"""M3 rules. Pure. Rules decide; the LLM only explains. Actions come ONLY from here.

R1 Stop            ROI < 0 in >= 2 of the last 3 events (sku x retailer x tactic)
R2 Scale           ROI >= 0.5 in >= 2 events, below the frequency cap (sku x retailer x tactic)
R3 Change tactic   tactic A beats tactic B by >= 0.3 ROI, both with >= 2 events (subcategory x retailer)
R4 Reduce depth    deeper depth band has lower ROI than a shallower band (subcategory x tactic)
R5 Cannibalization cannibalized >= 30% of gross (sku x retailer x tactic)
R6 Re-time         post-promo dip >= 25% of gross, or events < 4 weeks apart (sku x retailer)
priority = annual trade spend at stake x ROI gap.  Output: top 10 candidates + next-quarter shortlist.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from app.engine.analysis import num, pct, usd

BANDS_ORDER = 3


@dataclass
class RulesResult:
    candidates: list[dict]
    shortlist: list[dict]
    findings: pd.DataFrame
    all_candidates: int = 0


def confidence(n: int, cfg: dict) -> str:
    c = cfg["rules"]["confidence"]
    return "High" if n >= c["high_min_events"] else "Medium" if n >= c["medium_min_events"] else "Low"


def roi_of(g: pd.DataFrame) -> float:
    spend = float(g["trade_spend"].sum())
    return (float(g["incremental_margin"].sum()) - spend) / spend if spend > 0 else float("nan")


def _band_rank(band: str, labels: list[str]) -> int:
    return labels.index(band) if band in labels else 0


def run_rules(
    events: pd.DataFrame, cannibal: pd.DataFrame, window_weeks: float, as_of, cfg: dict
) -> RulesResult:
    R, M = cfg["rules"], cfg["metrics"]
    ev = events[events["roi"].notna()].copy()
    ev["start"] = pd.to_datetime(ev["start"])
    ev["end"] = pd.to_datetime(ev["end"])
    annual = 52.0 / max(window_weeks, 1.0)
    b1, b2 = M["depth_bands"]
    band_labels = [
        f"<={round(b1 * 100)}%",
        f"{round(b1 * 100) + 1}-{round(b2 * 100)}%",
        f">{round(b2 * 100)}%",
    ]
    cands: list[dict] = []
    facts: dict[str, dict] = {}

    def fact(fid, value, unit, label, formula, steps=(), inputs=()):
        facts[fid] = {
            "fact_id": fid,
            "value": float(value),
            "unit": unit,
            "label": label,
            "math": {"formula": formula, "inputs": list(inputs), "steps": list(steps)},
        }
        return fid

    def candidate(
        rid,
        key_parts,
        action,
        scope,
        evidence: pd.DataFrame,
        n_events,
        spend_in_window,
        gap,
        extra: list[str],
        gap_formula,
        why_data,
    ):
        key = ":".join([rid, *[str(p) for p in key_parts]])
        annual_spend = spend_in_window * annual
        prio = annual_spend * gap
        f_spend = fact(
            f"rule:{key}:annual_spend",
            annual_spend,
            "usd",
            "Annual trade spend at stake",
            "Annual spend at stake = spend of the rule's events in the data window x 52 / window weeks",
            [f"{usd(spend_in_window)} x 52 / {window_weeks:.0f} weeks = {usd(annual_spend)}"],
        )
        f_gap = fact(f"rule:{key}:roi_gap", gap, "ratio", "ROI gap", gap_formula[0], [gap_formula[1]])
        f_n = fact(
            f"rule:{key}:n_events",
            n_events,
            "count",
            "Events behind this recommendation",
            "Count of events used by the rule",
            [f"{int(n_events)} event(s)"],
        )
        f_p = fact(
            f"rule:{key}:priority",
            prio,
            "usd",
            "Priority score",
            "Priority = annual trade spend at stake x ROI gap",
            [f"{usd(annual_spend)} x {gap:.3f} = {prio:,.0f}"],
            [
                {"name": "Annual spend at stake", "value": annual_spend, "unit": "usd", "fact_id": f_spend},
                {"name": "ROI gap", "value": gap, "unit": "ratio", "fact_id": f_gap},
            ],
        )
        conf = confidence(int(n_events), cfg)
        codes = list(evidence["event_code"])[: R["max_evidence_facts"]]
        cands.append(
            {
                "rule_id": rid,
                "action": action,
                "scope": scope,
                "priority": prio,
                "annual_spend": annual_spend,
                "roi_gap": gap,
                "n_events": int(n_events),
                "confidence": conf,
                "caveat": None if conf != "Low" else f"low evidence: based on {int(n_events)} event(s)",
                "event_codes": codes,
                "evidence_why": why_data,
                "fact_ids": [f"evt:{c}:roi" for c in codes] + extra + [f_n, f_spend, f_gap],
                "rule_fact_ids": {
                    "n_events": f_n,
                    "annual_spend": f_spend,
                    "roi_gap": f_gap,
                    "priority": f_p,
                },
                "key": key,
            }
        )

    # ---------------- R1 Stop / R2 Scale (sku x retailer x tactic)
    for (sku, ret, tac), g in ev.groupby(["sku", "retailer", "tactic"]):
        g = g.sort_values("start")
        last = g.tail(R["R1"]["last_n_events"])
        losing = last[last["roi"] < R["R1"]["roi_below"]]
        if len(losing) >= R["R1"]["min_losing_events"]:
            mean_roi = roi_of(last)
            candidate(
                "R1",
                [sku, ret, tac],
                f"Stop {tac} promotions on {sku} at {ret}",
                {"sku": sku, "retailer": ret, "tactic": tac},
                last,
                len(last),
                float(last["trade_spend"].sum()),
                max(0.0 - mean_roi, 0.0),
                [],
                (
                    "ROI gap = 0 - ROI of the last events in this sku x retailer x tactic",
                    f"0 - {pct(mean_roi)} = {pct(-mean_roi)}",
                ),
                {"losing": len(losing), "of": len(last), "roi": mean_roi},
            )
        good = g[g["roi"] >= R["R2"]["roi_at_least"]]
        recent = g[g["end"] >= pd.Timestamp(as_of) - pd.Timedelta(days=R["frequency_window_days"])]
        if len(good) >= R["R2"]["min_events"] and len(recent) < R["frequency_cap_events_per_52_weeks"]:
            port = roi_of(ev)
            mean_roi = roi_of(good)
            candidate(
                "R2",
                [sku, ret, tac],
                f"Run {tac} on {sku} at {ret} more often",
                {"sku": sku, "retailer": ret, "tactic": tac},
                good,
                len(good),
                float(good["trade_spend"].sum()),
                max(mean_roi - port, 0.0),
                [],
                (
                    "ROI gap = ROI of these events - portfolio ROI",
                    f"{pct(mean_roi)} - {pct(port)} = {pct(mean_roi - port)}",
                ),
                {
                    "good": len(good),
                    "roi": mean_roi,
                    "recent": len(recent),
                    "cap": R["frequency_cap_events_per_52_weeks"],
                },
            )

    # ---------------- R3 Change tactic (subcategory x retailer)
    for (sub, ret), g in ev.groupby(["subcategory", "retailer"]):
        rows = [
            (tac, len(t), roi_of(t), float(t["trade_spend"].sum()))
            for tac, t in g.groupby("tactic")
            if len(t) >= R["R3"]["min_events_each"]
        ]
        if len(rows) >= 2:
            a, b = max(rows, key=lambda r: r[2]), min(rows, key=lambda r: r[2])
            if a[2] - b[2] >= R["R3"]["min_roi_gap"]:
                ev_b = g[g["tactic"] == b[0]]
                fa = fact(
                    f"rule:R3:{sub}:{ret}:{a[0]}:roi",
                    a[2],
                    "ratio",
                    f"ROI of {a[0]} for {sub} at {ret}",
                    "ROI = (sum incremental margin - sum trade spend) / sum trade spend",
                    [f"{a[1]} events: {pct(a[2])}"],
                )
                fb = fact(
                    f"rule:R3:{sub}:{ret}:{b[0]}:roi",
                    b[2],
                    "ratio",
                    f"ROI of {b[0]} for {sub} at {ret}",
                    "ROI = (sum incremental margin - sum trade spend) / sum trade spend",
                    [f"{b[1]} events: {pct(b[2])}"],
                )
                candidate(
                    "R3",
                    [sub, ret, a[0], b[0]],
                    f"Switch {sub} promotions at {ret} from {b[0]} to {a[0]}",
                    {"subcategory": sub, "retailer": ret, "from_tactic": b[0], "to_tactic": a[0]},
                    ev_b,
                    min(a[1], b[1]),
                    b[3],
                    a[2] - b[2],
                    [fa, fb],
                    (
                        "ROI gap = ROI of the better tactic - ROI of the worse tactic",
                        f"{pct(a[2])} - {pct(b[2])} = {pct(a[2] - b[2])}",
                    ),
                    {"a": a[0], "b": b[0], "roi_a": a[2], "roi_b": b[2], "n_a": a[1], "n_b": b[1]},
                )

    # ---------------- R4 Reduce depth (subcategory x tactic)
    for (sub, tac), g in ev.groupby(["subcategory", "tactic"]):
        cells = [
            (band, len(t), roi_of(t), float(t["trade_spend"].sum()))
            for band, t in g.groupby("depth_band")
            if len(t) >= R["R4"]["min_events_each"]
        ]
        best = None
        for sh in cells:
            for dp in cells:
                if _band_rank(dp[0], band_labels) > _band_rank(sh[0], band_labels) and dp[2] < sh[2]:
                    if best is None or sh[2] - dp[2] > best[0][2] - best[1][2]:
                        best = (sh, dp)
        if best:
            sh, dp = best
            base = f"tactic:{sub}:{tac}"
            ex = [f"{base}:{sh[0]}:roi", f"{base}:{dp[0]}:roi"]
            candidate(
                "R4",
                [sub, tac, dp[0], sh[0]],
                f"Reduce {tac} depth on {sub} from the {dp[0]} band to the {sh[0]} band",
                {"subcategory": sub, "tactic": tac, "from_band": dp[0], "to_band": sh[0]},
                g[g["depth_band"] == dp[0]],
                min(sh[1], dp[1]),
                dp[3],
                sh[2] - dp[2],
                ex,
                (
                    "ROI gap = ROI of the shallower band - ROI of the deeper band",
                    f"{pct(sh[2])} - {pct(dp[2])} = {pct(sh[2] - dp[2])}",
                ),
                {"shallow": sh[0], "deep": dp[0], "roi_shallow": sh[2], "roi_deep": dp[2]},
            )

    # ---------------- R5 Cannibalization (sku x retailer x tactic)
    vic = cannibal.merge(ev[["event_code", "sku", "tactic"]], on="event_code") if len(cannibal) else cannibal
    for (sku, ret, tac), g in ev.groupby(["sku", "retailer", "tactic"]):
        gross, cann = float(g["gross_incremental_units"].sum()), float(g["cannibalized_units"].sum())
        if gross > 0 and cann / gross >= R["R5"]["cannibalized_share_of_gross"]:
            lost = (
                float(
                    vic[vic["event_code"].isin(g["event_code"])]
                    .eval("cannibalized_units * victim_margin")
                    .sum()
                )
                if len(vic)
                else 0.0
            )
            spend = float(g["trade_spend"].sum())
            f_share = fact(
                f"rule:R5:{sku}:{ret}:{tac}:cannibal_share",
                cann / gross * 100,
                "pct",
                "Cannibalized share of gross",
                "Cannibalized share = cannibalized units / gross incremental units",
                [f"{num(cann)} / {num(gross)} = {pct(cann / gross)}"],
            )
            candidate(
                "R5",
                [sku, ret, tac],
                f"Cut back {tac} on {sku} at {ret} to limit cannibalization",
                {"sku": sku, "retailer": ret, "tactic": tac},
                g,
                len(g),
                spend,
                lost / spend if spend > 0 else 0.0,
                [f_share],
                (
                    "ROI gap = margin lost to cannibalized sister SKUs / trade spend",
                    f"{usd(lost)} / {usd(spend)} = {pct(lost / spend if spend else 0)}",
                ),
                {"share": cann / gross},
            )

    # ---------------- R6 Re-time (sku x retailer)
    for (sku, ret), g in ev.groupby(["sku", "retailer"]):
        g = g.sort_values("start")
        gross, dip = float(g["gross_incremental_units"].sum()), float(g["post_promo_dip_units"].sum())
        gaps = [(g["start"].iloc[i + 1] - g["end"].iloc[i]).days / 7 for i in range(len(g) - 1)]
        close = [x for x in gaps if x < R["R6"]["min_weeks_between_events"]]
        dip_trig = gross > 0 and dip / gross >= R["R6"]["dip_share_of_gross"]
        if dip_trig or close:
            spend = float(g["trade_spend"].sum())
            m_own = float(g["m_own"].iloc[0])
            min_gap = R["R6"]["min_roi_gap"]
            gap = max(dip * m_own / spend if spend > 0 else 0.0, min_gap)
            extra = []
            if gross > 0:
                extra.append(
                    fact(
                        f"rule:R6:{sku}:{ret}:dip_share",
                        dip / gross * 100,
                        "pct",
                        "Post-promo dip share of gross",
                        "Dip share = post-promo dip units / gross incremental units",
                        [f"{num(dip)} / {num(gross)} = {pct(dip / gross)}"],
                    )
                )
            candidate(
                "R6",
                [sku, ret],
                f"Re-time promotions on {sku} at {ret}: space events further apart",
                {"sku": sku, "retailer": ret},
                g,
                len(g),
                spend,
                gap,
                extra,
                (
                    "ROI gap = margin lost to the post-promo dip / trade spend "
                    f"(minimum {min_gap:g} when only the spacing rule fires)",
                    f"max({usd(dip * m_own)} / {usd(spend)}, {min_gap:g}) = {pct(gap)}",
                ),
                {
                    "dip_share": dip / gross if gross else 0.0,
                    "close_gaps": len(close),
                    "min_gap_weeks": min(close) if close else None,
                },
            )

    cands.sort(key=lambda c: -c["priority"])
    top = cands[: R["top_n"]]
    for i, c in enumerate(top, 1):
        c["rank"] = i
    # ---------------- next-quarter shortlist: sku x retailer x tactic x depth band, >= 2 events
    short = []
    for (sku, ret, tac, band), g in ev.groupby(["sku", "retailer", "tactic", "depth_band"]):
        if len(g) >= 2:
            avg = roi_of(g)
            if avg >= R["shortlist_min_avg_roi"]:
                short.append(
                    {
                        "sku": sku,
                        "retailer": ret,
                        "tactic": tac,
                        "depth_band": band,
                        "n_events": len(g),
                        "avg_roi": avg,
                        "roi_min": float(g["roi"].min()),
                        "roi_max": float(g["roi"].max()),
                    }
                )
    short.sort(key=lambda r: -r["avg_roi"])
    short = short[: R["shortlist_n"]]
    for i, r in enumerate(short, 1):
        r["rank"] = i
        for k, label in (
            ("avg_roi", "Average ROI"),
            ("roi_min", "Lowest event ROI"),
            ("roi_max", "Highest event ROI"),
        ):
            fact(
                f"short:{i}:{k}",
                r[k],
                "ratio",
                f"{label}: {r['sku']} {r['retailer']} {r['tactic']} {r['depth_band']}",
                "ROI = (sum incremental margin - sum trade spend) / sum trade spend"
                if k == "avg_roi"
                else f"{label} among the events in this combination",
                [f"{r['n_events']} event(s)"],
            )
        fact(f"short:{i}:n_events", r["n_events"], "count", "Events in combination", "Count of events", [])
    keep = {f for c in top for f in c["rule_fact_ids"].values()} | {
        f for c in top for f in c["fact_ids"] if f.startswith(("rule:", "tactic:"))
    }
    out_facts = [v for k, v in facts.items() if k in keep or k.startswith("short:")]
    for c in top:  # the facts of non-top candidates are dropped, so every cited fact exists
        c["fact_ids"] = list(dict.fromkeys(c["fact_ids"]))
    return RulesResult(
        top, short, pd.DataFrame(out_facts, columns=["fact_id", "value", "unit", "label", "math"]), len(cands)
    )
