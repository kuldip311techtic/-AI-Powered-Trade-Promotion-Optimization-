"""M2 engine. Pure: clean dataframes + config in, result dataframes out. No FastAPI, no database.

Formulas (CLAUDE.md), m = list_price - unit_cogs:
 baseline    log-linear regression per sku x retailer (trend + 3 Fourier pairs on week-of-year/52 + holiday
             + log regular price), fitted on clean weeks only, predicted at regular price;
             fallback below 26 clean weeks
 gross       sum(actual - baseline) over promo weeks            lift = gross / baseline units
 dip         sum max(0, baseline - actual) over the 2 post-promo weeks, weeks beyond 1.5 x residual std only
 cannibal    same subcategory + retailer, victim not on promo: sum max(0, baseline - actual) beyond the
             noise band, during the event
 net         gross - cannibalized - dip
 trade spend discount_per_unit x ALL promo-week units + fixed fee
 inc. margin gross x m(own) - cannibalized x m(victim) - dip x m(own)
 ROI         (incremental margin - trade spend) / trade spend       verdict from config thresholds
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import timedelta

import numpy as np
import pandas as pd

from app.engine.holidays import is_holiday_week
from app.engine.ingest import promo_weeks

EVENT_COLUMNS = [  # columns of EngineResult.events (kept so an analysis with zero events still has them)
    "event_code",
    "sku",
    "retailer",
    "subcategory",
    "tactic",
    "start",
    "end",
    "n_weeks",
    "depth",
    "depth_band",
    "regular_price",
    "discount_per_unit",
    "fixed_fee",
    "baseline_units",
    "actual_units",
    "gross_incremental_units",
    "lift_pct",
    "post_promo_dip_units",
    "cannibalized_units",
    "net_units",
    "trade_spend",
    "incremental_margin",
    "roi",
    "verdict",
    "m_own",
    "baseline_method",
    "residual_std",
    "flags",
    "margin_source",
    "roi_reason",
    "n_clean_weeks",
    "limited_baseline",
]


@dataclass
class EngineResult:
    baseline: pd.DataFrame
    events: pd.DataFrame
    cannibal: pd.DataFrame
    tactic_response: pd.DataFrame
    findings: pd.DataFrame
    skipped: list = field(default_factory=list)


# ------------------------------------------------------------ formatting helpers (for fact math text)
def usd(v: float) -> str:
    return f"-${abs(v):,.2f}" if v < 0 else f"${v:,.2f}"


def num(v: float) -> str:
    return f"{v:,.1f}"


def pct(v: float) -> str:
    return f"{v * 100:.1f}%"


# --------------------------------------------------------------------------- baseline
def _woy(ts: pd.Series) -> np.ndarray:
    w = ts.dt.isocalendar().week.astype(int).to_numpy()
    return np.where(w > 52, 52, w)


def _design(s: pd.DataFrame, t0: pd.Timestamp, cfg: dict, log_price: np.ndarray) -> np.ndarray:
    b = cfg["baseline"]
    woy = _woy(s["we"]) / 52.0
    cols = [np.ones(len(s)), (s["we"] - t0).dt.days.to_numpy() / 7.0 / 52.0]
    for k in range(1, b["fourier_pairs"] + 1):
        cols += [np.sin(2 * math.pi * k * woy), np.cos(2 * math.pi * k * woy)]
    cols.append(np.array([1.0 if is_holiday_week(d.date(), b["holidays"]) else 0.0 for d in s["we"]]))
    cols.append(log_price)
    return np.column_stack(cols)


def _regular_price(s: pd.DataFrame, list_price: float) -> np.ndarray:
    p = s["avg_price"].where(~s["is_promo"] & (s["avg_price"] > 0))
    p = p.ffill().bfill()
    return p.fillna(list_price if list_price and list_price > 0 else 1.0).to_numpy()


def _fit_regression(s: pd.DataFrame, clean: np.ndarray, t0, cfg, reg_price):
    X = _design(s, t0, cfg, np.log(reg_price))
    y = np.log(np.maximum(s["units"].to_numpy(dtype=float), 1.0))
    Xc, yc = X[clean], y[clean]
    keep = [0] + [
        j for j in range(1, X.shape[1]) if np.ptp(Xc[:, j]) > 1e-12
    ]  # drop columns with no variation
    beta, *_ = np.linalg.lstsq(Xc[:, keep], yc, rcond=None)
    resid = yc - Xc[:, keep] @ beta
    p = np.linalg.matrix_rank(Xc[:, keep])
    std = float(math.sqrt(float(resid @ resid) / max(len(yc) - p, 1)))
    smear = float(np.mean(np.exp(resid)))  # Duan smearing: log-fit -> mean units
    return np.exp(X[:, keep] @ beta) * smear, std


def _seasonal_index(series: dict, subcat_of: dict, cfg: dict) -> dict:
    """Per subcategory, per week-of-year index from clean weeks (ratio to each series' clean median).

    1.0 when too few observations.
    """
    b = cfg["baseline"]
    si = b["seasonal_index"]
    obs: dict = {}
    for key, s in series.items():
        c = s[s["clean"]]
        if len(c) < si["min_series_obs"]:
            continue
        med = float(c["units"].median())
        if med <= 0:
            continue
        for w, u, y in zip(_woy(c["we"]), c["units"], c["we"].dt.year, strict=False):
            obs.setdefault(subcat_of[key[0]], {}).setdefault(int(w), []).append((u / med, int(y)))
    idx = {}
    for sub, byw in obs.items():
        idx[sub] = {}
        for w in range(1, 53):
            span = range(-si["window_weeks"], si["window_weeks"] + 1)
            vals = [o for d in span for o in byw.get(((w - 1 + d) % 52) + 1, [])]
            # seasonality is only learnable when the same week-of-year is seen in enough different years
            ok = len(vals) >= b["fallback_min_index_obs"] and len({y for _, y in vals}) >= si["min_years"]
            idx[sub][w] = float(np.mean([v for v, _ in vals])) if ok else 1.0
    return idx


def _fit_fallback(s: pd.DataFrame, clean: np.ndarray, si_sub: dict, cfg):
    k = cfg["baseline"]["fallback_nearest_weeks"]
    woy = _woy(s["we"])
    si = np.array([si_sub.get(int(w), 1.0) if si_sub else 1.0 for w in woy])
    days = (s["we"] - s["we"].min()).dt.days.to_numpy()
    units = s["units"].to_numpy(dtype=float)
    cidx = np.where(clean)[0]
    if len(cidx) == 0:
        return np.full(len(s), float(np.median(units))), 0.0
    deseason = units[cidx] / si[cidx]
    base = np.empty(len(s))
    for i in range(len(s)):
        near = np.argsort(np.abs(days[cidx] - days[i]), kind="stable")[:k]
        base[i] = np.median(deseason[near]) * si[i]
    with np.errstate(divide="ignore", invalid="ignore"):
        resid = np.log(np.maximum(units[cidx], 1.0) / np.maximum(base[cidx], 1e-9))
    return base, float(np.std(resid, ddof=1)) if len(resid) > 1 else 0.0


# --------------------------------------------------------------------------- engine
def _margin(prod: pd.Series | None) -> float:
    if prod is None:
        return float("nan")
    lp, uc = prod["list_price"], prod["unit_cogs"]
    if "V12" in list(prod.get("flags", [])) or not (lp == lp and uc == uc) or lp <= 0 or uc >= lp:
        return float("nan")
    return float(lp - uc)


def _resolve_margin(prod: pd.Series | None, regp: float, cfg: dict) -> tuple[float, str]:
    """Unit margin and where it came from.

    classic:   list_price - unit_cogs (invalid -> nan).
    scorecard: unit_margin column -> list_price - unit_cogs -> scorecard.margin_pct x regular price -> nan.
    """
    if prod is None:
        return float("nan"), "none"
    if cfg.get("mode") != "scorecard":
        m = _margin(prod)
        return m, "list_price_minus_cogs" if m == m else "none"
    um = prod.get("unit_margin")
    if um is not None and um == um and um > 0:
        return float(um), "unit_margin"
    m = _margin(prod)
    if m == m:
        return m, "list_price_minus_cogs"
    pct = cfg["scorecard"].get("margin_pct")
    if pct and regp == regp and regp > 0:
        return float(pct) * regp, "margin_pct"
    return float("nan"), "none"


def _scorecard_verdict(roi: float, V: dict) -> str:
    L = V["labels"]
    if roi != roi:
        return L["unrated"]
    if roi > V["worked_above"]:
        return L["worked"]
    if roi < V["lost_below"]:
        return L["lost"]
    return L["broke_even"]


def _scorecard_roi(gross, base_u, margin, spend, disc_pu, SC) -> tuple[float, float, str | None]:
    """(incremental margin, ROI, reason ROI is null). Standard: (incr x m - spend) / spend.

    Plan formula: (incr x m - baseline units x discount per unit - spend) / spend; the middle term is dropped
    when scorecard.spend_includes_discount_funding is true.
    """
    R = SC["roi_reasons"]
    inc = gross * margin if margin == margin else float("nan")
    plan = SC["roi_formula"] == "plan" and not SC["spend_includes_discount_funding"]
    if plan and inc == inc:
        inc = inc - base_u * disc_pu if disc_pu == disc_pu else float("nan")
    reason = None
    if margin != margin:
        reason = R["margin"]
    elif not (spend == spend and spend > 0):
        reason = R["spend"]
    elif inc != inc:
        reason = R["discount"]
    roi = (inc - spend) / spend if reason is None else float("nan")
    return inc, roi, reason


def run_engine(
    products: pd.DataFrame,
    sales: pd.DataFrame,
    promos: pd.DataFrame,
    cfg: dict,
    *,
    per_store: bool = False,
) -> EngineResult:
    """per_store: fit the baseline on units per store selling (needs a `stores` column), then scale back."""
    B, M = cfg["baseline"], cfg["metrics"]
    sc_mode = cfg.get("mode") == "scorecard"
    use_per_store = per_store and "stores" in sales.columns
    post_fit, post_dip = B["post_promo_exclude_weeks"], M["post_promo_weeks"]
    prod = products.set_index("sku")
    subcat_of = prod["subcategory"].to_dict()
    sales = sales.copy()
    sales["we"] = pd.to_datetime(sales["we"])
    t0 = sales["we"].min()

    # ---- promo and post-promo weeks per series
    events_prep, skipped = [], []
    promo_set: dict = {}
    post_set: dict = {}
    for r in promos.itertuples():
        pw = [pd.Timestamp(d) for d in promo_weeks(r.start, r.end, cfg)]
        if not pw:
            skipped.append(r.event_code)
            continue
        key = (r.sku, r.retailer)
        promo_set.setdefault(key, set()).update(pw)
        for k in range(1, max(post_fit, post_dip) + 1):
            post_set.setdefault(key, set()).add(pw[-1] + timedelta(days=7 * k))
        events_prep.append((r, pw))

    # ---- baselines
    series: dict = {}
    for (sku, ret), g in sales.groupby(["sku", "retailer"]):
        s = g.sort_values("we").reset_index(drop=True)
        key = (sku, ret)
        s["is_promo"] = s["we"].isin(promo_set.get(key, set()))
        s["is_post_promo"] = (~s["is_promo"]) & s["we"].isin({w for w in post_set.get(key, set())})
        s["is_v6"] = s["flags"].map(lambda f: "V6" in f)
        post_fit_set = set()
        for r, pw in events_prep:
            if (r.sku, r.retailer) == key:
                post_fit_set |= {pw[-1] + timedelta(days=7 * k) for k in range(1, post_fit + 1)}
        s["clean"] = ~s["is_promo"] & ~s["we"].isin(post_fit_set) & ~s["is_v6"] & (s["units"] >= 0)
        if use_per_store:
            st = s["stores"].where(s["stores"] > 0).ffill().bfill()
            if st.notna().any():  # units per store x the series' median store count keeps the units scale
                med_st = float(st.median())
                s["stores_f"] = st.fillna(med_st)
                s["ps_scale"] = med_st
                s["units_raw"] = s["units"]
                s["units"] = s["units_raw"] / s["stores_f"] * med_st
        series[key] = s
    si = _seasonal_index(series, subcat_of, cfg)
    base_rows = []
    for key, s in series.items():
        clean = s["clean"].to_numpy()
        lp = float(prod.loc[key[0], "list_price"]) if key[0] in prod.index else float("nan")
        reg = _regular_price(s, lp)
        s["reg_price"] = reg
        if clean.sum() >= B["min_clean_weeks"]:
            baseline, std = _fit_regression(s, clean, t0, cfg, reg)
            method = "regression"
        else:
            baseline, std = _fit_fallback(s, clean, si.get(subcat_of.get(key[0]), {}), cfg)
            method = "fallback_median"
        if "units_raw" in s:  # back from units-per-store scale to units, at each week's own store count
            baseline = baseline / s["ps_scale"].iloc[0] * s["stores_f"].to_numpy()
            s["units"] = s["units_raw"]
        s["baseline"] = baseline
        s["sigma_units"] = np.maximum(std * baseline, 0.0)
        s["method"], s["resid_std"], s["n_clean"] = method, std, int(clean.sum())
        for r in s.itertuples():
            base_rows.append(
                {
                    "sku": key[0],
                    "retailer": key[1],
                    "week_ending": r.we.date(),
                    "actual_units": float(r.units),
                    "baseline_units": float(r.baseline),
                    "is_promo": bool(r.is_promo),
                    "is_post_promo": bool(r.is_post_promo),
                    "is_excluded": bool(r.is_v6),
                    "method": method,
                    "n_clean_weeks": int(clean.sum()),
                    "residual_std": float(std),
                }
            )
    baseline_df = pd.DataFrame(base_rows)

    # ---- events
    floor = M["noise_band_floor_units"]
    by_sub_ret: dict = {}
    for sku, ret in series:
        by_sub_ret.setdefault((subcat_of.get(sku), ret), []).append(sku)
    b1, b2 = M["depth_bands"]
    band_labels = [
        f"<={round(b1 * 100)}%",
        f"{round(b1 * 100) + 1}-{round(b2 * 100)}%",
        f">{round(b2 * 100)}%",
    ]
    ev_rows, can_rows = [], []
    for r, pw in events_prep:
        key = (r.sku, r.retailer)
        if key not in series:
            skipped.append(r.event_code)
            continue
        s = series[key]
        pset = set(pw)
        w = s[s["we"].isin(pset)]
        if w.empty:
            skipped.append(r.event_code)
            continue
        base_u, act_u = float(w["baseline"].sum()), float(w["units"].sum())
        gross = act_u - base_u
        lift = gross / base_u if base_u > 0 else float("nan")
        # post-promo dip
        dip = 0.0
        for k in range(1, post_dip + 1):
            row = s[s["we"] == pw[-1] + timedelta(days=7 * k)]
            if row.empty or bool(row["is_promo"].iloc[0]) or bool(row["is_v6"].iloc[0]):
                continue
            short = float(row["baseline"].iloc[0] - row["units"].iloc[0])
            if short > max(M["dip_sigma"] * float(row["sigma_units"].iloc[0]), floor):
                dip += short
        # scorecard mode (Developer Plan): incremental units = actual - baseline - post-promo dip
        dip_applied = sc_mode and bool(cfg["scorecard"].get("subtract_post_promo_dip"))
        if dip_applied:
            gross -= dip
            lift = gross / base_u if base_u > 0 else float("nan")
        # cannibalization
        cann_total, pairs = 0.0, []
        for v in by_sub_ret.get((subcat_of.get(r.sku), r.retailer), []):
            if v == r.sku:
                continue
            vs = series[(v, r.retailer)]
            vw = vs[vs["we"].isin(pset) & ~vs["is_promo"] & ~vs["is_post_promo"] & ~vs["is_v6"]]
            if vw.empty:
                continue
            short = (vw["baseline"] - vw["units"]).to_numpy()
            band = np.maximum(M["noise_band_sigma"] * vw["sigma_units"].to_numpy(), floor)
            units_v = float(short[short > band].sum())
            if units_v > 0:
                sig = np.maximum(vw["sigma_units"].to_numpy(), floor / M["noise_band_sigma"])
                z = units_v / float(np.sqrt((sig**2).sum()))
                conf = float(min(1.0, max(0.0, z / cfg["cannibalization"]["confidence"]["z_full"])))
                pairs.append((v, units_v, conf))
                cann_total += units_v
        # price, depth
        first = min(pw)
        prior = s[s["clean"] & (s["we"] < first) & (s["avg_price"] > 0)].tail(
            M["regular_price_weeks_before_event"]
        )
        if len(prior):
            regp = float(prior["avg_price"].median())
        elif s["avg_price"].gt(0).any():
            regp = float(s.loc[~s["is_promo"] & (s["avg_price"] > 0), "avg_price"].median())
        else:
            regp = float(prod.loc[r.sku, "list_price"]) if r.sku in prod.index else float("nan")
        # Optional per-event columns (scorecard mode): an explicit depth (a share of the regular price) and an
        # explicit total trade spend. Absent -> the synthetic-data formulas below. Present but NaN -> missing.
        has_depth, has_spend = hasattr(r, "depth"), hasattr(r, "trade_spend")
        if has_depth:
            depth = float(r.depth)
        else:
            depth = r.discount_per_unit / regp if regp and regp == regp else float("nan")
        band = (
            "n/a"
            if has_depth and depth != depth
            else band_labels[0]
            if depth <= b1 + 1e-9
            else band_labels[1]
            if depth <= b2 + 1e-9
            else band_labels[2]
        )
        spend = float(r.trade_spend) if has_spend else r.discount_per_unit * act_u + r.fixed_fee
        m_own, m_src = _resolve_margin(prod.loc[r.sku] if r.sku in prod.index else None, regp, cfg)
        roi_reason = None
        m_vic = {v: _margin(prod.loc[v] if v in prod.index else None) for v, _, _ in pairs}
        if sc_mode:
            # scorecard: incremental units = gross incremental; no dip or cannibalization term (hidden)
            disc_pu = float(r.discount_per_unit)
            if (disc_pu != disc_pu or disc_pu <= 0) and depth == depth and regp == regp:
                disc_pu = depth * regp
            inc, roi, roi_reason = _scorecard_roi(gross, base_u, m_own, spend, disc_pu, cfg["scorecard"])
            verdict = _scorecard_verdict(roi, cfg["scorecard"]["verdicts"])
        else:
            valid = m_own == m_own and all(m_vic[v] == m_vic[v] for v, u, _ in pairs if u > 0)
            inc = (
                gross * m_own - sum(u * m_vic[v] for v, u, _ in pairs) - dip * m_own
                if valid
                else float("nan")
            )
            roi = (inc - spend) / spend if valid and spend > 0 else float("nan")
            verdict = (
                "n/a"
                if roi != roi
                else "Strong"
                if roi >= M["roi"]["strong"]
                else "Profitable"
                if roi >= M["roi"]["loser"]
                else "Loser"
            )
        n_clean = int(s["n_clean"].iloc[0])
        ev_rows.append(
            {
                "event_code": r.event_code,
                "sku": r.sku,
                "retailer": r.retailer,
                "subcategory": subcat_of.get(r.sku),
                "tactic": r.tactic,
                "start": r.start,
                "end": r.end,
                "n_weeks": len(pw),
                "depth": depth,
                "depth_band": band,
                "regular_price": regp,
                "discount_per_unit": r.discount_per_unit,
                "fixed_fee": r.fixed_fee,
                "baseline_units": base_u,
                "actual_units": act_u,
                "gross_incremental_units": gross,
                "lift_pct": lift,
                "post_promo_dip_units": dip,
                "cannibalized_units": cann_total,
                "net_units": gross - cann_total - (0.0 if dip_applied else dip),
                "trade_spend": spend,
                "incremental_margin": inc,
                "roi": roi,
                "verdict": verdict,
                "m_own": m_own,
                "baseline_method": s["method"].iloc[0],
                "residual_std": float(s["resid_std"].iloc[0]),
                "flags": list(r.flags),
                "margin_source": m_src,
                "roi_reason": roi_reason,
                "n_clean_weeks": n_clean,
                "limited_baseline": n_clean < B["min_clean_weeks"],
            }
        )
        for v, u, c in pairs:
            can_rows.append(
                {
                    "event_code": r.event_code,
                    "victim_sku": v,
                    "retailer": r.retailer,
                    "cannibalized_units": u,
                    "confidence": c,
                    "victim_margin": m_vic[v],
                }
            )
    events = pd.DataFrame(ev_rows) if ev_rows else pd.DataFrame(columns=EVENT_COLUMNS)
    cannibal = pd.DataFrame(
        can_rows,
        columns=["event_code", "victim_sku", "retailer", "cannibalized_units", "confidence", "victim_margin"],
    )
    tactic = _tactic_response(events, M)
    findings = _findings(events, cannibal, tactic, M)
    return EngineResult(baseline_df, events, cannibal, tactic, findings, skipped)


# --------------------------------------------------------------------------- tactic response
def _tactic_response(events: pd.DataFrame, M: dict) -> pd.DataFrame:
    cols = [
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
    rows = []
    if events.empty or not {"subcategory", "tactic", "depth_band"} <= set(events.columns):
        return pd.DataFrame(rows, columns=cols)  # no events analysed: no tactic response, not an error
    for (sub, tac, band), g in events.groupby(["subcategory", "tactic", "depth_band"]):
        ok = g[g["roi"].notna()]
        spend, inc = float(ok["trade_spend"].sum()), float(ok["incremental_margin"].sum())
        rows.append(
            {
                "subcategory": sub,
                "tactic": tac,
                "depth_band": band,
                "n_events": len(g),
                "avg_lift_pct": float(g["lift_pct"].mean()),
                "avg_roi": (inc - spend) / spend if spend > 0 else float("nan"),
                "low_evidence": len(g) < M["min_events_for_response"],
                "spend": spend,
                "margin": inc,
            }
        )
    return pd.DataFrame(rows, columns=cols)


# --------------------------------------------------------------------------- facts
def _findings(events: pd.DataFrame, cannibal: pd.DataFrame, tactic: pd.DataFrame, M: dict) -> pd.DataFrame:
    rows = []

    def add(fid, value, unit, label, formula, inputs=(), steps=()):
        rows.append(
            {
                "fact_id": fid,
                "value": float(value),
                "unit": unit,
                "label": label,
                "math": {"formula": formula, "inputs": list(inputs), "steps": list(steps)},
            }
        )

    def inp(name, value, unit=None, fact_id=None):
        return {
            "name": name,
            "value": value if isinstance(value, str) else float(value),
            "unit": unit,
            "fact_id": fact_id,
        }

    for e in events.itertuples():
        c = e.event_code
        f = lambda m, c=c: f"evt:{c}:{m}"  # noqa: E731
        add(
            f("depth"),
            e.depth * 100,
            "pct",
            "Depth",
            "Depth = discount per unit / regular price",
            [
                inp("Discount per unit", e.discount_per_unit, "usd"),
                inp("Regular price", e.regular_price, "usd"),
            ],
            [f"{usd(e.discount_per_unit)} / {usd(e.regular_price)} = {pct(e.depth)} (band {e.depth_band})"],
        )
        add(
            f("baseline_units"),
            e.baseline_units,
            "units",
            "Baseline units (promo weeks)",
            "Baseline units = sum of the baseline over the promo weeks (predicted at regular price)",
            [
                inp("Baseline method", e.baseline_method),
                inp("Promo weeks", e.n_weeks, "weeks"),
                inp("Residual std (log)", e.residual_std),
            ],
            [f"Sum of weekly baseline over {e.n_weeks} promo week(s) = {num(e.baseline_units)} units"],
        )
        add(
            f("promo_week_units"),
            e.actual_units,
            "units",
            "Actual units in promo weeks",
            "Actual units = sum of actual sales over the promo weeks",
            [inp("Promo weeks", e.n_weeks, "weeks")],
            [f"Sum of actual units = {num(e.actual_units)}"],
        )
        add(
            f("gross"),
            e.gross_incremental_units,
            "units",
            "Gross incremental units",
            "Gross incremental = actual units - baseline units over promo weeks",
            [
                inp("Actual units", e.actual_units, "units", f("promo_week_units")),
                inp("Baseline units", e.baseline_units, "units", f("baseline_units")),
            ],
            [f"{num(e.actual_units)} - {num(e.baseline_units)} = {num(e.gross_incremental_units)} units"],
        )
        add(
            f("lift_pct"),
            e.lift_pct * 100,
            "pct",
            "Lift",
            "Lift % = gross incremental / baseline units",
            [
                inp("Gross incremental", e.gross_incremental_units, "units", f("gross")),
                inp("Baseline units", e.baseline_units, "units", f("baseline_units")),
            ],
            [f"{num(e.gross_incremental_units)} / {num(e.baseline_units)} = {pct(e.lift_pct)}"],
        )
        add(
            f("dip"),
            e.post_promo_dip_units,
            "units",
            "Post-promo dip units",
            f"Dip = sum of max(0, baseline - actual) over the {M['post_promo_weeks']} post-promo weeks, "
            f"only weeks beyond {M['dip_sigma']} x residual std",
            [inp("Residual std (log)", e.residual_std)],
            [f"Dip = {num(e.post_promo_dip_units)} units"],
        )
        vics = cannibal[cannibal["event_code"] == c]
        for v in vics.itertuples():
            add(
                f(f"cannibal:{v.victim_sku}"),
                v.cannibalized_units,
                "units",
                f"Cannibalized units from {v.victim_sku}",
                "Cannibalized = sum of max(0, baseline - actual) for the victim during the event, "
                f"beyond {M['noise_band_sigma']} x residual std",
                [inp("Victim SKU", v.victim_sku), inp("Confidence", v.confidence)],
                [f"{v.victim_sku}: {num(v.cannibalized_units)} units"],
            )
        add(
            f("cannibalized"),
            e.cannibalized_units,
            "units",
            "Cannibalized units",
            "Cannibalized = sum over victim SKUs (same subcategory and retailer, not on promo)",
            [
                inp(f"From {v.victim_sku}", v.cannibalized_units, "units", f(f"cannibal:{v.victim_sku}"))
                for v in vics.itertuples()
            ],
            [f"Total = {num(e.cannibalized_units)} units across {len(vics)} SKU(s)"],
        )
        add(
            f("net"),
            e.net_units,
            "units",
            "Net units",
            "Net = gross incremental - cannibalized - post-promo dip",
            [
                inp("Gross incremental", e.gross_incremental_units, "units", f("gross")),
                inp("Cannibalized", e.cannibalized_units, "units", f("cannibalized")),
                inp("Post-promo dip", e.post_promo_dip_units, "units", f("dip")),
            ],
            [
                f"{num(e.gross_incremental_units)} - {num(e.cannibalized_units)} - "
                f"{num(e.post_promo_dip_units)} = {num(e.net_units)} units"
            ],
        )
        add(
            f("trade_spend"),
            e.trade_spend,
            "usd",
            "Trade spend",
            "Trade spend = discount per unit x ALL promo-week units + fixed fee",
            [
                inp("Discount per unit", e.discount_per_unit, "usd"),
                inp("Promo-week units", e.actual_units, "units", f("promo_week_units")),
                inp("Fixed fee", e.fixed_fee, "usd"),
            ],
            [
                f"{usd(e.discount_per_unit)} x {num(e.actual_units)} + {usd(e.fixed_fee)} = "
                f"{usd(e.trade_spend)}"
            ],
        )
        if e.roi == e.roi:
            vsteps = " - ".join(
                f"{num(v.cannibalized_units)} x {usd(v.victim_margin)}" for v in vics.itertuples()
            )
            add(
                f("incremental_margin"),
                e.incremental_margin,
                "usd",
                "Incremental margin",
                "Incremental margin = gross x m(own) - cannibalized x m(victim) - dip x m(own), "
                "m = list price - unit cost",
                [
                    inp("Gross incremental", e.gross_incremental_units, "units", f("gross")),
                    inp("Unit margin (own)", e.m_own, "usd"),
                    inp("Post-promo dip", e.post_promo_dip_units, "units", f("dip")),
                ]
                + [inp(f"Unit margin ({v.victim_sku})", v.victim_margin, "usd") for v in vics.itertuples()],
                [
                    f"{num(e.gross_incremental_units)} x {usd(e.m_own)}"
                    + (f" - {vsteps}" if len(vics) else "")
                    + f" - {num(e.post_promo_dip_units)} x {usd(e.m_own)} = {usd(e.incremental_margin)}"
                ],
            )
            add(
                f("roi"),
                e.roi,
                "ratio",
                "ROI",
                "ROI = (incremental margin - trade spend) / trade spend",
                [
                    inp("Incremental margin", e.incremental_margin, "usd", f("incremental_margin")),
                    inp("Trade spend", e.trade_spend, "usd", f("trade_spend")),
                ],
                [
                    f"({usd(e.incremental_margin)} - {usd(e.trade_spend)}) / {usd(e.trade_spend)} = "
                    f"{pct(e.roi)} ({e.verdict})"
                ],
            )
    for t in tactic.itertuples():
        base = f"tactic:{t.subcategory}:{t.tactic}:{t.depth_band}"
        add(
            f"{base}:n_events",
            t.n_events,
            "count",
            f"Events: {t.subcategory} {t.tactic} {t.depth_band}",
            "Count of events in this subcategory x tactic x depth band",
            [],
            [f"{t.n_events} event(s)" + (" - low evidence" if t.low_evidence else "")],
        )
        add(
            f"{base}:lift",
            t.avg_lift_pct * 100,
            "pct",
            f"Average lift: {t.subcategory} {t.tactic} {t.depth_band}",
            "Average of event lift % in this cell",
            [],
            [f"Mean lift over {t.n_events} event(s) = {pct(t.avg_lift_pct)}"],
        )
        if t.avg_roi == t.avg_roi:
            add(
                f"{base}:roi",
                t.avg_roi,
                "ratio",
                f"ROI: {t.subcategory} {t.tactic} {t.depth_band}",
                "Cell ROI = (sum of incremental margin - sum of trade spend) / sum of trade spend",
                [],
                [
                    f"({usd(t.margin)} - {usd(t.spend)}) / {usd(t.spend)} = {pct(t.avg_roi)} "
                    f"over {t.n_events} event(s)"
                ],
            )
    ok = events[events["roi"].notna()]
    spend, inc = float(ok["trade_spend"].sum()), float(ok["incremental_margin"].sum())
    add(
        "portfolio:n_events",
        len(events),
        "count",
        "Events analysed",
        "Count of promotion events analysed",
        [],
        [f"{len(events)} events, {len(ok)} with a valid ROI"],
    )
    add(
        "portfolio:trade_spend",
        spend,
        "usd",
        "Total trade spend",
        "Sum of trade spend over events with a valid ROI",
        [],
        [f"Sum = {usd(spend)}"],
    )
    add(
        "portfolio:incremental_margin",
        inc,
        "usd",
        "Total incremental margin",
        "Sum of incremental margin over events with a valid ROI",
        [],
        [f"Sum = {usd(inc)}"],
    )
    if spend > 0:
        add(
            "portfolio:roi",
            (inc - spend) / spend,
            "ratio",
            "Portfolio ROI",
            "Portfolio ROI = (total incremental margin - total trade spend) / total trade spend",
            [
                inp("Incremental margin", inc, "usd", "portfolio:incremental_margin"),
                inp("Trade spend", spend, "usd", "portfolio:trade_spend"),
            ],
            [f"({usd(inc)} - {usd(spend)}) / {usd(spend)} = {pct((inc - spend) / spend)}"],
        )
    for v in ("Strong", "Profitable", "Loser"):
        add(
            f"portfolio:n_{v.lower()}",
            int((events["verdict"] == v).sum()),
            "count",
            f"{v} events",
            f"Count of events with verdict {v}",
            [],
            [],
        )
    add(
        "portfolio:gross_incremental_units",
        float(events["gross_incremental_units"].sum()),
        "units",
        "Total gross incremental units",
        "Sum over events",
        [],
        [],
    )
    return pd.DataFrame(rows)
