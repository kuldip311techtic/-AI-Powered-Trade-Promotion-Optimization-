"""Synthetic CPG sales + promo data generator for the TPO POC (fictional brand: SproutSnacks).

seed 1 = data/dev, seed 2 = data/test. Parameters are redrawn from the priors in generator_priors.yaml for
each seed.
Truth files are computed from generator parameters only (expected values, before noise); they never pass
through the app's engine and the app never reads them.

Run:  python scripts/generate_data.py
      (writes data/dev, data/test, data/demo, data/planted_cases.md)
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PRIORS_PATH = ROOT / "config" / "generator_priors.yaml"
SPLITS = {"dev": 1, "test": 2}
DEMO_SEED = 3
SEASON_COMPONENTS = [
    "back_to_school",
    "summer_dip",
    "easter",
    "halloween",
    "thanksgiving",
    "christmas",
]
SEASON_SIGMA_DAYS = {
    "back_to_school": 14,
    "summer_dip": 21,
    "easter": 7,
    "halloween": 7,
    "thanksgiving": 7,
    "christmas": 8,
}


def load_priors() -> dict:
    with open(PRIORS_PATH) as fh:
        return yaml.safe_load(fh)


# --------------------------------------------------------------------------- calendar
def easter_date(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def thanksgiving_date(year: int) -> date:
    d = date(year, 11, 1)
    first_thu = d + timedelta(days=(3 - d.weekday()) % 7)
    return first_thu + timedelta(days=21)


def season_bumps(week_endings: list[date]) -> dict[str, np.ndarray]:
    mids = [we - timedelta(days=3) for we in week_endings]
    out = {k: np.zeros(len(mids)) for k in SEASON_COMPONENTS}
    for year in sorted({m.year for m in mids}):
        centers = {
            "back_to_school": date(year, 8, 22),
            "summer_dip": date(year, 7, 15),
            "easter": easter_date(year),
            "halloween": date(year, 10, 28),
            "thanksgiving": thanksgiving_date(year),
            "christmas": date(year, 12, 20),
        }
        for k, c in centers.items():
            days = np.array([(m - c).days for m in mids], dtype=float)
            out[k] += np.exp(-0.5 * (days / SEASON_SIGMA_DAYS[k]) ** 2)
    return out


# --------------------------------------------------------------------------- world
@dataclass
class Series:
    idx: int
    sku: str
    retailer: str
    subcategory: str
    base: float
    trend: float
    acv: np.ndarray
    acv_steps: list
    reg: np.ndarray
    price_steps: list
    elasticity: float
    noise_sigma: float
    baseline: np.ndarray = None


@dataclass
class Event:
    code: str
    series: Series
    start: int
    end: int
    tactic: str
    label: str
    depth: float
    discount: float
    fee: float
    start_offset: int
    end_offset: int
    gross_wk: np.ndarray = None
    dip_frac: float = 0.0
    cannib_frac: float = 0.0
    dip_wk: np.ndarray = None
    cannib_by_victim: dict = field(
        default_factory=dict
    )  # victim series idx -> units applied


def draw_world(rng: np.random.Generator, P: dict):
    cal = P["calendar"]
    first = cal["first_week_ending"]
    if isinstance(first, str):
        first = date.fromisoformat(first)
    n_weeks = cal["n_weeks"]
    weeks = [first + timedelta(days=7 * i) for i in range(n_weeks)]
    assert all(w.weekday() == 5 for w in weeks), "weeks must end on Saturday"
    bumps = season_bumps(weeks)

    # per-seed tactic lift redraw from priors
    tactics = {}
    for name, t in P["tactics"].items():
        tactics[name] = dict(t)
        tactics[name]["base_lift"] = float(
            t["base_lift"] * math.exp(rng.normal(0, P["events"]["lift_prior_sigma"]))
        )
    retailers = []
    for r in P["retailers"]:
        r = dict(r)
        r["lift_mult"] = float(r["lift_mult"] * math.exp(rng.normal(0, 0.06)))
        retailers.append(r)

    n_sku = sum(len(s["names"]) for s in P["subcategories"].values())
    codes = rng.choice(np.arange(1000, 9999), size=n_sku, replace=False)
    products, sub_params, ci = [], {}, 0
    for sub, sp in P["subcategories"].items():
        amps = {k: float(rng.normal(*sp["season_amp"][k])) for k in SEASON_COMPONENTS}
        seas = np.exp(sum(amps[k] * bumps[k] for k in SEASON_COMPONENTS))
        sub_params[sub] = {
            "amps": amps,
            "seas": seas,
            "scale": sp["scale"],
            "elasticity_range": sp["elasticity_range"],
        }
        for name in sp["names"]:
            lp = round(float(rng.uniform(*sp["price_range"])), 2)
            cf = float(rng.uniform(*sp["cogs_frac_range"]))
            products.append(
                {
                    "sku": f"SS{int(codes[ci])}",
                    "product_name": f"{P['brand']} {name}",
                    "subcategory": sub,
                    "pack_size": sp["pack_size"],
                    "list_price": lp,
                    "unit_cogs": round(lp * cf, 2),
                    "_pop": float(math.exp(rng.normal(0, 0.3))),
                }
            )
            ci += 1
    series_list = []
    acvp, rpp = P["acv"], P["regular_price"]
    for prod in products:
        sp = sub_params[prod["subcategory"]]
        for ret in retailers:
            acv0 = float(rng.uniform(*acvp["start_range"]))
            acv = np.full(n_weeks, acv0)
            steps = []
            if rng.random() < acvp["share_with_steps"]:
                for _ in range(int(rng.integers(1, 3))):
                    w = int(rng.integers(15, n_weeks - 10))
                    delta = float(rng.uniform(*acvp["step_delta_range"]))
                    new = float(np.clip(acv[w] + delta, 0.35, 0.99))
                    acv[w:] = new
                    steps.append((w, round(new, 3)))
            reg0 = round(prod["list_price"] * ret["price_factor"], 2)
            reg = np.full(n_weeks, reg0)
            pst = []
            if rng.random() < rpp["share_with_step"]:
                w = int(rng.integers(20, 90))
                reg[w:] = np.round(reg[w:] * (1 + rng.uniform(*rpp["step_range"])), 2)
                pst.append(w)
                if (
                    rng.random()
                    < rpp["share_with_second_step"] / rpp["share_with_step"]
                ):
                    w2 = int(rng.integers(w + 10, 100)) if w + 10 < 100 else None
                    if w2:
                        reg[w2:] = np.round(
                            reg[w2:] * (1 + rng.uniform(*rpp["step_range"])), 2
                        )
                        pst.append(w2)
            e = float(rng.uniform(*sp["elasticity_range"]))
            base = (
                P["base_units"]
                * sp["scale"]
                * prod["_pop"]
                * ret["size"]
                * math.exp(rng.normal(0, 0.15))
            )
            trend = float(rng.normal(*P["trend_annual"]))
            s = Series(
                len(series_list),
                prod["sku"],
                ret["name"],
                prod["subcategory"],
                base,
                trend,
                acv,
                steps,
                reg,
                pst,
                e,
                float(rng.uniform(*P["noise_sigma_range"])),
            )
            t = np.arange(n_weeks)
            s.baseline = (
                base
                * np.exp(trend * t / 52.0)
                * sp["seas"]
                * (acv / acv[0])
                * (reg / reg[0]) ** e
            )
            series_list.append(s)
    return weeks, products, retailers, tactics, sub_params, series_list


# --------------------------------------------------------------------------- events
def _depth_curve(depth: float, tau: float, ref: float) -> float:
    return (1 - math.exp(-depth / tau)) / (1 - math.exp(-ref / tau))


def place_events(rng, P, weeks, retailers, tactics, series_list):
    E = P["events"]
    n_weeks = len(weeks)
    lo, hi = E["count_range"]
    for _attempt in range(50):
        target = int(rng.integers(lo, hi + 1))
        rw = {r["name"]: r["promo_weight"] for r in retailers}
        w = np.array(
            [rw[s.retailer] * math.exp(rng.normal(0, 0.5)) for s in series_list]
        )
        counts = np.minimum(rng.multinomial(target, w / w.sum()), E["max_per_series"])
        tnames = list(tactics)
        usage = np.array([tactics[t]["usage"] for t in tnames])
        usage = usage / usage.sum()
        durs = np.array(list(E["duration_weights"].keys()), dtype=int)
        dprob = np.array(list(E["duration_weights"].values()), dtype=float)
        dprob = dprob / dprob.sum()
        events: list[Event] = []
        for s, k in zip(series_list, counts, strict=False):
            occupied = np.zeros(n_weeks, dtype=bool)
            pref = list(rng.choice(tnames, size=2, replace=False, p=usage))
            placed: list[tuple[int, int]] = []
            for _j in range(int(k)):
                ok = False
                for _try in range(400):
                    dur = int(rng.choice(durs, p=dprob))
                    if placed and rng.random() < 0.30:
                        start = max(e for _, e in placed) + E["min_gap_weeks"]
                    else:
                        start = int(
                            rng.integers(
                                E["first_start_week"], E["last_end_week"] - dur + 2
                            )
                        )
                    end = start + dur - 1
                    if end > E["last_end_week"] or start < E["first_start_week"]:
                        continue
                    blo, bhi = (
                        max(0, start - (E["min_gap_weeks"] - 1)),
                        min(n_weeks - 1, end + (E["min_gap_weeks"] - 1)),
                    )
                    if occupied[blo : bhi + 1].any():
                        continue
                    ok = True
                    break
                if not ok:
                    continue
                occupied[start : end + 1] = True
                placed.append((start, end))
                if rng.random() < E["preferred_tactic_share"]:
                    tactic = str(rng.choice(pref))
                else:
                    tactic = str(rng.choice(tnames, p=usage))
                tp = tactics[tactic]
                depth_t = float(rng.uniform(*tp["depth"]))
                reg = float(s.reg[start])
                disc = round(reg * depth_t, 2)
                fee = float(rng.uniform(*tp["fee"])) if tp["fee"][1] > 0 else 0.0
                fee = float(round(fee / 50.0) * 50)
                so = eo = 0
                for _ in range(20):
                    so = int(rng.choice(4, p=E["start_offset_probs"]))
                    eo = int(rng.choice(4, p=E["end_offset_probs"]))
                    if dur > 1 or so + eo <= 3:
                        break
                else:
                    so = eo = 0
                events.append(
                    Event(
                        "",
                        s,
                        start,
                        end,
                        tactic,
                        str(rng.choice(tp["labels"])),
                        disc / reg,
                        disc,
                        fee,
                        so,
                        eo,
                    )
                )
        if lo <= len(events) <= hi:
            codes = set()
            for ev in events:
                while True:
                    c = f"PR-{int(rng.integers(100000, 999999))}"
                    if c not in codes:
                        codes.add(c)
                        ev.code = c
                        break
            order = rng.permutation(len(events))
            return [events[i] for i in order]
    raise RuntimeError("could not place a valid number of events")


def apply_effects(
    rng, P, tactics, retailers, sub_params, products, series_list, events, n_weeks
):
    E = P["events"]
    ret_mult = {r["name"]: r["lift_mult"] for r in retailers}
    sku_mult = {
        p["sku"]: float(math.exp(rng.normal(0, E["sku_mult_sigma"]))) for p in products
    }
    shape = E["week_shape"]
    n = len(series_list)
    gross = np.zeros((n, n_weeks))
    dip = np.zeros((n, n_weeks))
    cann = np.zeros((n, n_weeks))
    promo = np.zeros((n, n_weeks), dtype=bool)
    for ev in events:
        promo[ev.series.idx, ev.start : ev.end + 1] = True
    for ev in events:
        s = ev.series
        f = _depth_curve(ev.depth, E["depth_curve_tau"], E["depth_curve_ref"])
        ev_noise = math.exp(rng.normal(0, E["event_noise_sigma"]))
        k = ev.end - ev.start + 1
        lifts = np.array(
            [
                tactics[ev.tactic]["base_lift"]
                * f
                * ret_mult[s.retailer]
                * sku_mult[s.sku]
                * ev_noise
                * shape[j]
                for j in range(k)
            ]
        )
        ev.gross_wk = lifts * s.baseline[ev.start : ev.end + 1]
        gross[s.idx, ev.start : ev.end + 1] += ev.gross_wk
    for ev in events:  # post-promo dip
        s = ev.series
        d = (
            0.0
            if rng.random() < E["dip"]["share_zero"]
            else float(rng.uniform(*E["dip"]["range"]))
        )
        ev.dip_frac = d
        ev.dip_wk = np.zeros(2)
        total = d * ev.gross_wk.sum()
        for j, share in enumerate(E["dip"]["week_split"]):
            t = ev.end + 1 + j
            if t < n_weeks:
                amt = min(total * share, 0.6 * s.baseline[t])
                dip[s.idx, t] += amt
                ev.dip_wk[j] = amt
    by_sub_ret: dict = {}
    for s in series_list:
        by_sub_ret.setdefault((s.subcategory, s.retailer), []).append(s)
    for ev in events:  # cannibalization
        s = ev.series
        c = (
            0.0
            if rng.random() < E["cannibalization"]["share_zero"]
            else float(rng.uniform(*E["cannibalization"]["range"]))
        )
        ev.cannib_frac = c
        if c == 0:
            continue
        cands = [v for v in by_sub_ret[(s.subcategory, s.retailer)] if v.idx != s.idx]
        if not cands:
            continue
        vmin, vmax = E["cannibalization"]["victims_range"]
        m = min(len(cands), int(rng.integers(vmin, vmax + 1)))
        victims = [cands[i] for i in rng.choice(len(cands), size=m, replace=False)]
        wts = rng.dirichlet(np.ones(m))
        for v, wv in zip(victims, wts, strict=False):
            for j, t in enumerate(range(ev.start, ev.end + 1)):
                if promo[v.idx, t]:
                    continue
                want = wv * c * ev.gross_wk[j]
                cap = 0.7 * v.baseline[t] - dip[v.idx, t] - cann[v.idx, t]
                amt = float(max(0.0, min(want, cap)))
                cann[v.idx, t] += amt
                ev.cannib_by_victim[v.idx] = ev.cannib_by_victim.get(v.idx, 0.0) + amt
    base = np.array([s.baseline for s in series_list])
    expected = base + gross - dip - cann
    sigma = np.array([s.noise_sigma for s in series_list])[:, None]
    noise = np.exp(rng.normal(-0.5 * sigma**2, sigma, size=expected.shape))
    units = np.maximum(0, np.rint(expected * noise)).astype(int)
    return base, gross, dip, cann, promo, units


# --------------------------------------------------------------------------- tables
def build_clean_tables(
    weeks, products, series_list, events, units, promo, tactics_priors, P
):
    sales_rows = []
    disc_by = {}
    for ev in events:
        for t in range(ev.start, ev.end + 1):
            disc_by[(ev.series.idx, t)] = ev.discount
    for s in series_list:
        for t, we in enumerate(weeks):
            price = round(float(s.reg[t]) - disc_by.get((s.idx, t), 0.0), 2)
            sales_rows.append(
                {
                    "week_ending": we.isoformat(),
                    "sku": s.sku,
                    "retailer": s.retailer,
                    "units": int(units[s.idx, t]),
                    "avg_price": price,
                    "acv": round(float(s.acv[t]) * 100, 1),
                }
            )
    promo_rows = []
    for ev in events:
        ws = weeks[ev.start]
        we = weeks[ev.end]
        start = (ws - timedelta(days=6)) + timedelta(days=ev.start_offset)
        end = we - timedelta(days=ev.end_offset)
        promo_rows.append(
            {
                "event_code": ev.code,
                "sku": ev.series.sku,
                "retailer": ev.series.retailer,
                "tactic": ev.label,
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "discount_per_unit": ev.discount,
                "fixed_fee": ev.fee,
            }
        )
    promo_rows.sort(key=lambda r: (r["start_date"], r["event_code"]))
    prod_rows = [
        {k: v for k, v in p.items() if not k.startswith("_")} for p in products
    ]
    return sales_rows, promo_rows, prod_rows


def build_truth(weeks, products, series_list, events, base, gross, dip, cann, promo, P):
    margin = {p["sku"]: p["list_price"] - p["unit_cogs"] for p in products}
    idx_sku = {s.idx: s.sku for s in series_list}
    ev_rows, cann_rows = [], []
    for ev in events:
        s = ev.series
        sl = slice(ev.start, ev.end + 1)
        base_units = float(base[s.idx, sl].sum())
        g = float(ev.gross_wk.sum())
        d = float(ev.dip_wk.sum())
        c_tot = float(sum(ev.cannib_by_victim.values()))
        promo_units = base_units + g
        spend = ev.discount * promo_units + ev.fee
        m_own = margin[s.sku]
        inc = (
            g * m_own
            - sum(u * margin[idx_sku[v]] for v, u in ev.cannib_by_victim.items())
            - d * m_own
        )
        roi = (inc - spend) / spend if spend > 0 else float("nan")
        verdict = (
            "Strong"
            if roi >= P["truth"]["roi_strong"]
            else ("Profitable" if roi >= P["truth"]["roi_loser"] else "Loser")
        )
        ev_rows.append(
            {
                "event_code": ev.code,
                "sku": s.sku,
                "retailer": s.retailer,
                "subcategory": s.subcategory,
                "tactic": ev.tactic,
                "tactic_label_in_file": ev.label,
                "start_week_ending": weeks[ev.start].isoformat(),
                "end_week_ending": weeks[ev.end].isoformat(),
                "n_weeks": ev.end - ev.start + 1,
                "depth": round(ev.depth, 4),
                "discount_per_unit": ev.discount,
                "fixed_fee": ev.fee,
                "baseline_units": round(base_units, 3),
                "gross_incremental_units": round(g, 3),
                "lift_pct": round(g / base_units, 5),
                "post_promo_dip_units": round(d, 3),
                "cannibalized_units": round(c_tot, 3),
                "net_units": round(g - c_tot - d, 3),
                "promo_week_units": round(promo_units, 3),
                "trade_spend": round(spend, 2),
                "incremental_margin": round(inc, 2),
                "roi": round(roi, 5),
                "verdict": verdict,
                "dip_share_of_gross": round(d / g, 5) if g else 0.0,
                "cannibal_share_of_gross": round(c_tot / g, 5) if g else 0.0,
            }
        )
        for v, u in ev.cannib_by_victim.items():
            cann_rows.append(
                {
                    "event_code": ev.code,
                    "victim_sku": idx_sku[v],
                    "retailer": s.retailer,
                    "cannibalized_units": round(u, 3),
                    "victim_unit_margin": round(margin[idx_sku[v]], 2),
                    "share_of_event_gross": round(u / g, 5) if g else 0.0,
                }
            )
    base_rows = []
    post = np.zeros_like(promo)
    for ev in events:
        post[ev.series.idx, ev.end + 1 : ev.end + 3] = True
    for s in series_list:
        for t, we in enumerate(weeks):
            base_rows.append(
                {
                    "sku": s.sku,
                    "retailer": s.retailer,
                    "week_ending": we.isoformat(),
                    "baseline_units": round(float(base[s.idx, t]), 3),
                    "promo_week": bool(promo[s.idx, t]),
                    "post_promo_week": bool(post[s.idx, t]),
                }
            )
    return pd.DataFrame(ev_rows), pd.DataFrame(cann_rows), pd.DataFrame(base_rows)


# --------------------------------------------------------------------------- planted data issues
ISSUE_DESC = {
    "V1": "duplicate sales row (same sku, retailer, week)",
    "V2": "unparseable or blank week_ending date",
    "V3": "sku not present in products.csv",
    "V4": "negative units",
    "V5": "missing, zero or outlier avg_price",
    "V6": "stockout window (near-zero units while distribution is unchanged)",
    "V7": "missing week in a series (no row in file)",
    "V8": "promotion end_date before start_date",
    "V9": "overlapping promotions for the same sku and retailer",
    "V10": "invalid discount_per_unit (negative or at/above regular price)",
    "V11": "tactic label not in the tactic mapping",
    "V12": "product with missing price or unit_cogs not below list_price",
}


def plant_issues(
    rng,
    P,
    weeks,
    products,
    series_list,
    events,
    promo,
    sales_rows,
    promo_rows,
    prod_rows,
):
    n_weeks = len(weeks)
    plan = P["issues_plan"]
    issues: list[dict] = []
    skus = [p["sku"] for p in products]
    sales_idx = {
        (r["sku"], r["retailer"], r["week_ending"]): i for i, r in enumerate(sales_rows)
    }
    near_event = np.zeros_like(promo)
    for ev in events:
        near_event[ev.series.idx, max(0, ev.start - 2) : ev.end + 4] = True
    used: set = set()

    def pick_week(margin_ok=True, width=1):
        for _ in range(5000):
            s = series_list[int(rng.integers(len(series_list)))]
            t = int(rng.integers(6, n_weeks - 6 - width))
            span = range(t, t + width)
            if any(near_event[s.idx, x] or (s.idx, x) in used for x in span):
                continue
            for x in span:
                used.add((s.idx, x))
            return s, t
        raise RuntimeError("no safe week")

    def add(code, file, locator, field_, handling, affected=(), n=1):
        issues.append(
            {
                "issue_id": f"I{len(issues) + 1:03d}",
                "code": code,
                "file": file,
                "locator": locator,
                "field": field_,
                "handling": handling,
                "rows_affected": n,
                "affected_event_codes": ";".join(affected),
                "description": ISSUE_DESC[code],
            }
        )

    def loc(**kw):
        return ";".join(f"{k}={v}" for k, v in kw.items())

    inserts: list[
        tuple[int, dict]
    ] = []  # (index in clean list, row) inserted after that index
    extras_sales, extras_promo, extras_prod = [], [], []

    # V1 duplicates: 2 exact, 1 conflicting
    for j in range(plan["V1"]):
        s, t = pick_week()
        key = (s.sku, s.retailer, weeks[t].isoformat())
        i = sales_idx[key]
        row = dict(sales_rows[i])
        if j == plan["V1"] - 1:
            row["units"] = int(round(row["units"] * float(rng.uniform(0.93, 1.07)))) + 1
        inserts.append((i, row))
        add(
            "V1",
            "sales",
            loc(sku=s.sku, retailer=s.retailer, week_ending=key[2]),
            "units",
            "exclude_row",
        )
    # V2 bad dates as extra rows
    bad_dates = ["2023-02-30", "", "2024-13-07"]
    for j in range(plan["V2"]):
        s, t = pick_week()
        row = dict(sales_rows[sales_idx[(s.sku, s.retailer, weeks[t].isoformat())]])
        row["week_ending"] = bad_dates[j % len(bad_dates)]
        extras_sales.append(row)
        add(
            "V2",
            "sales",
            loc(
                sku=s.sku,
                retailer=s.retailer,
                week_ending=row["week_ending"] or "(blank)",
            ),
            "week_ending",
            "exclude_row",
        )
    # V3 unknown SKUs: 2 sales rows, then 1 promotion row (the latter is added with the V9/V10 extras below)
    unknown_codes = set()

    def new_unknown():
        while True:
            c = f"SS{int(rng.integers(1000, 9999))}"
            if c not in skus and c not in unknown_codes:
                unknown_codes.add(c)
                return c

    for j in range(plan["V3"]):
        if j < plan["V3"] - 1:
            s, t = pick_week()
            row = dict(sales_rows[sales_idx[(s.sku, s.retailer, weeks[t].isoformat())]])
            row["sku"] = new_unknown()
            extras_sales.append(row)
            add(
                "V3",
                "sales",
                loc(
                    sku=row["sku"],
                    retailer=row["retailer"],
                    week_ending=row["week_ending"],
                ),
                "sku",
                "exclude_row",
            )
    # V4 negative units (modify existing rows)
    for _ in range(plan["V4"]):
        s, t = pick_week()
        i = sales_idx[(s.sku, s.retailer, weeks[t].isoformat())]
        sales_rows[i]["units"] = -abs(int(sales_rows[i]["units"])) - 1
        add(
            "V4",
            "sales",
            loc(sku=s.sku, retailer=s.retailer, week_ending=weeks[t].isoformat()),
            "units",
            "exclude_row",
        )
    # V5 price problems: blank, zero, 10x outlier
    for j in range(plan["V5"]):
        s, t = pick_week()
        i = sales_idx[(s.sku, s.retailer, weeks[t].isoformat())]
        sales_rows[i]["avg_price"] = [
            None,
            0.0,
            round(sales_rows[i]["avg_price"] * 10, 2),
        ][j % 3]
        add(
            "V5",
            "sales",
            loc(sku=s.sku, retailer=s.retailer, week_ending=weeks[t].isoformat()),
            "avg_price",
            "flag_null_price",
        )
    # V6 stockout windows (2-3 weeks)
    for _ in range(plan["V6"]):
        width = int(rng.integers(2, 4))
        s, t = pick_week(width=width)
        for x in range(t, t + width):
            i = sales_idx[(s.sku, s.retailer, weeks[x].isoformat())]
            sales_rows[i]["units"] = int(
                sales_rows[i]["units"] * float(rng.uniform(0.0, 0.06))
            )
        add(
            "V6",
            "sales",
            loc(
                sku=s.sku,
                retailer=s.retailer,
                week_ending=weeks[t].isoformat(),
                weeks=width,
            ),
            "units",
            "flag_only",
            n=width,
        )
    # V7 deleted weeks
    deleted = set()
    for _ in range(plan["V7"]):
        s, t = pick_week()
        deleted.add(sales_idx[(s.sku, s.retailer, weeks[t].isoformat())])
        add(
            "V7",
            "sales",
            loc(sku=s.sku, retailer=s.retailer, week_ending=weeks[t].isoformat()),
            "week_ending",
            "flag_only",
            n=0,
        )
    # V8 swapped start/end (modify)
    ev_by_code = {e.code: e for e in events}
    cand = [
        r
        for r in promo_rows
        if (
            date.fromisoformat(r["end_date"]) - date.fromisoformat(r["start_date"])
        ).days
        >= 6
    ]
    chosen = list(rng.choice(len(cand), size=plan["V8"] + plan["V11"], replace=False))
    for k in range(plan["V8"]):
        r = cand[chosen[k]]
        r["start_date"], r["end_date"] = r["end_date"], r["start_date"]
        add(
            "V8",
            "promotions",
            loc(event_code=r["event_code"]),
            "start_date",
            "auto_fix_swap",
            affected=[r["event_code"]],
        )
    # V11 unknown tactic labels (modify)
    for k in range(plan["V11"]):
        r = cand[chosen[plan["V8"] + k]]
        r["tactic"] = P["unknown_tactic_labels"][k % len(P["unknown_tactic_labels"])]
        add(
            "V11",
            "promotions",
            loc(event_code=r["event_code"]),
            "tactic",
            "map_to_other_flag",
            affected=[r["event_code"]],
        )
    # V9 overlapping promos: extra row starting inside a multi-week event
    multi = [e for e in events if e.end - e.start >= 1]
    picks = rng.choice(len(multi), size=plan["V9"], replace=False)
    for k in picks:
        e = multi[int(k)]
        extra_start = weeks[e.start + 1] - timedelta(days=6)
        extra_end = weeks[e.end] - timedelta(days=0)
        code = _new_code(rng, ev_by_code, extras_promo)
        extras_promo.append(
            {
                "event_code": code,
                "sku": e.series.sku,
                "retailer": e.series.retailer,
                "tactic": "TPR",
                "start_date": extra_start.isoformat(),
                "end_date": extra_end.isoformat(),
                "discount_per_unit": round(e.series.reg[e.start] * 0.15, 2),
                "fixed_fee": 0.0,
            }
        )
        add(
            "V9",
            "promotions",
            loc(event_code=code),
            "start_date",
            "exclude_row",
            affected=[e.code],
        )

    def free_window(width=1):
        s, t = pick_week(width=width)
        return s, t

    # V10 invalid discounts on extra rows in free windows
    for j in range(plan["V10"]):
        s, t = free_window()
        code = _new_code(rng, ev_by_code, extras_promo)
        bad = (
            -round(float(s.reg[t]) * 0.1, 2)
            if j == 0
            else round(float(s.reg[t]) * 1.4, 2)
        )
        extras_promo.append(
            {
                "event_code": code,
                "sku": s.sku,
                "retailer": s.retailer,
                "tactic": "TPR",
                "start_date": (weeks[t] - timedelta(days=6)).isoformat(),
                "end_date": weeks[t].isoformat(),
                "discount_per_unit": bad,
                "fixed_fee": 0.0,
            }
        )
        add(
            "V10",
            "promotions",
            loc(event_code=code),
            "discount_per_unit",
            "exclude_row",
        )
    # V3 (promotion with unknown sku)
    s, t = free_window()
    code = _new_code(rng, ev_by_code, extras_promo)
    usku = new_unknown()
    extras_promo.append(
        {
            "event_code": code,
            "sku": usku,
            "retailer": s.retailer,
            "tactic": "Display",
            "start_date": (weeks[t] - timedelta(days=6)).isoformat(),
            "end_date": weeks[t].isoformat(),
            "discount_per_unit": 0.5,
            "fixed_fee": 400.0,
        }
    )
    add("V3", "promotions", loc(event_code=code, sku=usku), "sku", "exclude_row")
    # V12 products with invalid margin inputs (extra rows, new skus)
    for j in range(plan["V12"]):
        usku = new_unknown()
        lp = round(float(rng.uniform(3.0, 4.5)), 2)
        row = {
            "sku": usku,
            "product_name": f"{P['brand']} {['Mini Mix', 'Snack Pack'][j % 2]}",
            "subcategory": "Fruit Snacks",
            "pack_size": "10 ct",
            "list_price": None if j == 1 else lp,
            "unit_cogs": round(lp * 1.1, 2) if j == 0 else round(lp * 0.5, 2),
        }
        extras_prod.append(row)
        add(
            "V12",
            "products",
            loc(sku=usku),
            "unit_cogs" if j == 0 else "list_price",
            "exclude_row",
        )

    # ---- assemble sales rows: remove deleted, insert duplicates after originals, scatter extras
    ins_after: dict[int, list] = {}
    for i, row in inserts:
        ins_after.setdefault(i, []).append(row)
    out = []
    for i, r in enumerate(sales_rows):
        if i in deleted:
            continue
        out.append(r)
        out.extend(ins_after.get(i, []))
    for row in extras_sales:
        out.insert(int(rng.integers(0, len(out) + 1)), row)
    pout = list(promo_rows)
    for row in extras_promo:
        pout.insert(int(rng.integers(0, len(pout) + 1)), row)
    prout = list(prod_rows)
    for row in extras_prod:
        prout.insert(int(rng.integers(0, len(prout) + 1)), row)
    assert len(issues) == sum(plan.values()), (len(issues), sum(plan.values()))
    return out, pout, prout, pd.DataFrame(issues)


def _new_code(rng, ev_by_code, extras):
    taken = set(ev_by_code) | {e["event_code"] for e in extras}
    while True:
        c = f"PR-{int(rng.integers(100000, 999999))}"
        if c not in taken:
            return c


# --------------------------------------------------------------------------- output
def write_split(name: str, seed: int, out_root: Path, P: dict) -> dict:
    rng = np.random.default_rng(seed)
    weeks, products, retailers, tactics, sub_params, series_list = draw_world(rng, P)
    events = place_events(rng, P, weeks, retailers, tactics, series_list)
    base, gross, dip, cann, promo, units = apply_effects(
        rng,
        P,
        tactics,
        retailers,
        sub_params,
        products,
        series_list,
        events,
        len(weeks),
    )
    sales_rows, promo_rows, prod_rows = build_clean_tables(
        weeks, products, series_list, events, units, promo, tactics, P
    )
    ev_truth, cann_truth, base_truth = build_truth(
        weeks, products, series_list, events, base, gross, dip, cann, promo, P
    )
    sales_out, promo_out, prod_out, issues = plant_issues(
        rng,
        P,
        weeks,
        products,
        series_list,
        events,
        promo,
        sales_rows,
        promo_rows,
        prod_rows,
    )

    d = out_root / name
    (d / "truth").mkdir(parents=True, exist_ok=True)
    sales_df = pd.DataFrame(
        sales_out,
        columns=["week_ending", "sku", "retailer", "units", "avg_price", "acv"],
    )
    promo_df = pd.DataFrame(
        promo_out,
        columns=[
            "event_code",
            "sku",
            "retailer",
            "tactic",
            "start_date",
            "end_date",
            "discount_per_unit",
            "fixed_fee",
        ],
    )
    prod_df = pd.DataFrame(
        prod_out,
        columns=[
            "sku",
            "product_name",
            "subcategory",
            "pack_size",
            "list_price",
            "unit_cogs",
        ],
    )
    sales_df.to_csv(d / "sales.csv", index=False)
    promo_df.to_csv(d / "promotions.csv", index=False)
    prod_df.to_csv(d / "products.csv", index=False)
    with pd.ExcelWriter(d / "workbook.xlsx", engine="openpyxl") as xw:
        sales_df.to_excel(xw, sheet_name="Sales", index=False)
        promo_df.to_excel(xw, sheet_name="Promotions", index=False)
        prod_df.to_excel(xw, sheet_name="Products", index=False)
    ev_truth.to_csv(d / "truth" / "events_truth.csv", index=False)
    cann_truth.to_csv(d / "truth" / "cannibal_truth.csv", index=False)
    base_truth.to_csv(d / "truth" / "baseline_truth.csv", index=False)
    issues.to_csv(d / "truth" / "issues_truth.csv", index=False)

    ev_by = ev_truth
    gaps = []
    for _, g in ev_truth.groupby(["sku", "retailer"]):
        g = g.sort_values("start_week_ending")
        s_ = pd.to_datetime(g["start_week_ending"]).tolist()
        e_ = pd.to_datetime(g["end_week_ending"]).tolist()
        gaps += [(s_[i + 1] - e_[i]).days // 7 for i in range(len(g) - 1)]
    summary = {
        "seed": seed,
        "split": name,
        "n_skus": len(products),
        "n_retailers": len(retailers),
        "n_weeks": len(weeks),
        "sales_rows_clean": len(series_list) * len(weeks),
        "sales_rows_in_file": len(sales_df),
        "promo_rows_in_file": len(promo_df),
        "product_rows_in_file": len(prod_df),
        "n_events": len(ev_truth),
        "events_by_tactic": ev_by["tactic"].value_counts().to_dict(),
        "events_by_verdict": ev_by["verdict"].value_counts().to_dict(),
        "events_dip_ge_25pct_of_gross": int(
            (ev_by["dip_share_of_gross"] >= 0.25).sum()
        ),
        "events_cannibal_ge_30pct_of_gross": int(
            (ev_by["cannibal_share_of_gross"] >= 0.30).sum()
        ),
        "events_with_zero_cannibalization": int(
            (ev_by["cannibalized_units"] == 0).sum()
        ),
        "events_with_zero_dip": int((ev_by["post_promo_dip_units"] == 0).sum()),
        "events_less_than_4_weeks_apart": int(sum(1 for g in gaps if g < 4)),
        "cannibal_pairs": len(cann_truth),
        "series_with_acv_step": int(sum(1 for s in series_list if s.acv_steps)),
        "series_with_regular_price_step": int(
            sum(1 for s in series_list if s.price_steps)
        ),
        "issues_by_code": issues["code"].value_counts().sort_index().to_dict(),
        "n_issues": len(issues),
        "events_touched_by_issue": int(
            len(
                {
                    c
                    for v in issues["affected_event_codes"]
                    for c in str(v).split(";")
                    if c and c != "nan"
                }
            )
        ),
        "parameter_draws": {
            "tactic_base_lift": {
                k: round(v["base_lift"], 4) for k, v in tactics.items()
            },
            "retailer_lift_mult": {
                r["name"]: round(r["lift_mult"], 4) for r in retailers
            },
            "season_amp": {
                k: {a: round(b, 4) for a, b in v["amps"].items()}
                for k, v in sub_params.items()
            },
        },
    }
    with open(d / "truth" / "planted_summary.json", "w") as fh:
        json.dump(summary, fh, indent=2, default=str)
    return summary


def write_demo(out_root: Path, P: dict) -> None:
    """Small messy workbook for the live demo: renamed columns, a bad date, a duplicate, an unknown SKU."""
    rng = np.random.default_rng(DEMO_SEED)
    weeks, products, retailers, tactics, sub_params, series_list = draw_world(rng, P)
    events = place_events(rng, P, weeks, retailers, tactics, series_list)
    base, gross, dip, cann, promo, units = apply_effects(
        rng,
        P,
        tactics,
        retailers,
        sub_params,
        products,
        series_list,
        events,
        len(weeks),
    )
    sales_rows, promo_rows, prod_rows = build_clean_tables(
        weeks, products, series_list, events, units, promo, tactics, P
    )
    keep_skus, seen = [], {}
    for p in products:
        if seen.get(p["subcategory"], 0) < (
            2 if p["subcategory"] in ("Fruit Snacks", "Granola Bars") else 1
        ):
            keep_skus.append(p["sku"])
            seen[p["subcategory"]] = seen.get(p["subcategory"], 0) + 1
    keep_ret = {"Mass A", "Grocery B"}
    sales = [
        r for r in sales_rows if r["sku"] in keep_skus and r["retailer"] in keep_ret
    ]
    promos = [
        r for r in promo_rows if r["sku"] in keep_skus and r["retailer"] in keep_ret
    ]
    prods = [r for r in prod_rows if r["sku"] in keep_skus]
    dup = dict(sales[40])
    sales.insert(41, dup)  # duplicate row
    bad = dict(sales[100])
    bad["week_ending"] = "2023-02-31"
    sales.insert(200, bad)  # bad date
    unk = dict(sales[300])
    unk["sku"] = "SS0001"
    sales.insert(301, unk)  # unknown SKU
    promos.append(
        {
            "event_code": "PR-000001",
            "sku": "SS0001",
            "retailer": "Mass A",
            "tactic": "Display",
            "start_date": "2023-06-04",
            "end_date": "2023-06-10",
            "discount_per_unit": 0.5,
            "fixed_fee": 300.0,
        }
    )
    sdf = pd.DataFrame(sales).rename(
        columns={
            "week_ending": "Week Ending Date",
            "sku": "UPC/Item",
            "retailer": "Customer",
            "units": "Unit Sales",
            "avg_price": "Avg Retail Price",
            "acv": "ACV %",
        }
    )
    pdf = pd.DataFrame(promos).rename(
        columns={
            "event_code": "Promo ID",
            "sku": "UPC/Item",
            "retailer": "Customer",
            "tactic": "Promo Type",
            "start_date": "Promo Start",
            "end_date": "Promo End",
            "discount_per_unit": "Unit Discount",
            "fixed_fee": "Fixed Fee",
        }
    )
    prdf = pd.DataFrame(prods).rename(
        columns={
            "sku": "UPC/Item",
            "product_name": "Description",
            "subcategory": "Segment",
            "pack_size": "Size",
            "list_price": "List Price",
            "unit_cogs": "Unit Cost",
        }
    )
    d = out_root / "demo"
    d.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(d / "messy_workbook.xlsx", engine="openpyxl") as xw:
        sdf.to_excel(xw, sheet_name="Weekly Sales", index=False)
        pdf.to_excel(xw, sheet_name="Promo Events", index=False)
        prdf.to_excel(xw, sheet_name="Product Master", index=False)
    (d / "README.md").write_text(
        "Messy demo workbook (synthetic, seed 3). Renamed columns, one duplicate sales row, "
        "one bad date (2023-02-31), "
        "one unknown SKU in sales and one in promotions. 6 SKUs x 2 retailers x 104 weeks.\n"
    )


def write_planted_cases(out_root: Path, summaries: dict) -> None:
    dev, test = summaries["dev"], summaries["test"]
    rows = [
        (
            "SKUs / retailers / weeks",
            f"{dev['n_skus']} / {dev['n_retailers']} / {dev['n_weeks']}",
            f"{test['n_skus']} / {test['n_retailers']} / {test['n_weeks']}",
        ),
        (
            "Sales rows (clean panel -> in file)",
            f"{dev['sales_rows_clean']} -> {dev['sales_rows_in_file']}",
            f"{test['sales_rows_clean']} -> {test['sales_rows_in_file']}",
        ),
        (
            "Promotion rows in file",
            dev["promo_rows_in_file"],
            test["promo_rows_in_file"],
        ),
        ("Planted events (truth)", dev["n_events"], test["n_events"]),
    ]
    for k, _label in [("events_by_tactic", "events"), ("events_by_verdict", "events")]:
        for key in sorted(set(dev[k]) | set(test[k])):
            rows.append(
                (
                    f"{k.replace('_', ' ')}: {key}",
                    dev[k].get(key, 0),
                    test[k].get(key, 0),
                )
            )
    for k in [
        "events_dip_ge_25pct_of_gross",
        "events_cannibal_ge_30pct_of_gross",
        "events_with_zero_cannibalization",
        "events_with_zero_dip",
        "events_less_than_4_weeks_apart",
        "cannibal_pairs",
        "series_with_acv_step",
        "series_with_regular_price_step",
    ]:
        rows.append((k.replace("_", " "), dev[k], test[k]))
    for code in sorted(
        set(dev["issues_by_code"]) | set(test["issues_by_code"]),
        key=lambda c: int(c[1:]),
    ):
        rows.append(
            (
                f"data issue {code}",
                dev["issues_by_code"].get(code, 0),
                test["issues_by_code"].get(code, 0),
            )
        )
    rows.append(("data issues total", dev["n_issues"], test["n_issues"]))
    lines = [
        "# Planted cases (SYNTHETIC)",
        "",
        "Generated by `make data`. Do not edit.",
        "",
        "| Planted case | dev (seed 1) | test (seed 2) |",
        "|---|---|---|",
    ]
    lines += [f"| {a} | {b} | {c} |" for a, b, c in rows]
    (out_root / "planted_cases.md").write_text("\n".join(lines) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "data"))
    args = ap.parse_args(argv)
    P = load_priors()
    out = Path(args.out)
    summaries = {name: write_split(name, seed, out, P) for name, seed in SPLITS.items()}
    write_demo(out, P)
    write_planted_cases(out, summaries)
    for n, s in summaries.items():
        print(
            n,
            {
                k: s[k]
                for k in (
                    "n_events",
                    "events_by_verdict",
                    "n_issues",
                    "sales_rows_in_file",
                )
            },
        )


if __name__ == "__main__":
    sys.exit(main())
