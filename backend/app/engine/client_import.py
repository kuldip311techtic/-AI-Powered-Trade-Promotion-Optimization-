"""Scorecard-mode importers for the client's two files (a consumption export and a TPM "Allowances" export).

Pure functions: pandas in, pandas out. No FastAPI, no database. Everything file-specific (column names, sheet,
account, thresholds) comes from the `client:` block of the config, never from this code.

Rules (Developer Plan):
 * Consumption: aliases map source headers to canonical columns. The source's own baseline is kept as
   `benchmark_baseline` and is only read by `benchmark_wape`; the engine never touches it.
   0 units with no price = a missing week (V14), not zero sales. Weeks under `min_stores` are flagged (V15),
   not dropped.
   SKUs with <= `exclude_skus_with_weeks_at_most` weeks are excluded (V16).
 * TPM: only rows for the configured account, not cancelled, of a mapped Performance Type. Window = retail
   event dates, else allowance dates. Depth = 1 - promoted / everyday shelf price. Spend = actual, else LE,
   else forecast (a blank or zero figure counts as "not available" and the next is tried); the basis is
   recorded. Lump Sum rows are fixed fees. Rate x units is never used. Person-name columns are never read.
 * Events: one per run of consecutive Promo_1 = 1 weeks per SKU/retailer, matched to the TPM promotion of the
   same product family covering >= `events.min_days` days of an event week. Spend is split across the
   family's SKUs by units in the event weeks. No match -> tactic "Unknown", depth and spend missing (n/a,
   never zero).
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .ingest import (
    IngestError,
    _clean_products,
    _clean_sales,
    _flag_stockouts,
    _issue,
    _loc,
    _norm_header,
    _num,
    _runs,
    parse_date,
    week_ending_weekday,
)

SALES_REQUIRED = ["retailer", "sku", "week_ending", "units", "avg_price"]
SALES_EXTRA = ["dollars", "subcategory", "product_family", "stores", "promo_flag", "benchmark_baseline"]
PROMO_COLUMNS = [
    "event_code",
    "sku",
    "retailer",
    "tactic",
    "start",
    "end",
    "discount_per_unit",
    "fixed_fee",
    "flags",
    "source_row",
    "depth",
    "trade_spend",
]


EVENT_META_COLUMNS = [
    "event_code",
    "sku",
    "retailer",
    "start",
    "end",
    "n_weeks",
    "units",
    "promotion_key",
    "family_key",
    "candidates",
    "source_row",
]


@dataclass
class ClientData:
    products: pd.DataFrame
    sales: pd.DataFrame
    promotions: pd.DataFrame  # engine format (+ depth, trade_spend)
    event_meta: pd.DataFrame  # one row per event: TPM match details for reporting
    tpm: pd.DataFrame  # kept TPM allowance rows, normalised
    issues: list[dict] = field(default_factory=list)
    accounting: dict = field(default_factory=dict)
    counts: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- config
def client_cfg(cfg: dict, account: str | None = None) -> dict:
    """Config copy for a client run: the consumption file's week-ending day replaces the global one."""
    out = copy.deepcopy(cfg)
    c = out["client"]
    out["ingestion"]["week_ending_day"] = c["week_ending_day"]
    week_ending_weekday(out)  # validates the day name
    if account:
        c["tpm"]["account"] = account
    return out


def _norm(v) -> str:
    return re.sub(r"\s+", " ", str(v).strip().lower())


def map_columns(df: pd.DataFrame, aliases: dict[str, list[str]]) -> pd.DataFrame:
    """Rename source headers to canonical names (case/space/underscore-insensitive). First alias hit wins."""
    by_norm = {}
    for col in df.columns:
        by_norm.setdefault(_norm_header(col), col)
    pick = {}
    for canon, names in aliases.items():
        for name in names:
            if _norm_header(name) in by_norm:
                pick[canon] = by_norm[_norm_header(name)]
                break
    return df[list(pick.values())].rename(columns={v: k for k, v in pick.items()})


def find_client_tables(candidates: list[tuple[str, pd.DataFrame]], cfg: dict):
    """(consumption_df, tpm_df, {sku: margin} or None) from read sheets/files, or None when they are not in
    the client layout.

    The TPM table is the sheet named client.tpm.sheet (case-insensitive); the consumption table is the other
    one whose headers map to every required consumption column; a third sheet with sku + unit_margin columns
    gives the per-SKU margins.
    """
    C = cfg["client"]
    want = _norm(C["tpm"]["sheet"])
    tpm = next(((lb, d) for lb, d in candidates if want in _norm(lb)), None)
    if tpm is None:
        return None
    for label, df in candidates:
        if label == tpm[0]:
            continue
        got = map_columns(df, C["consumption"]["column_aliases"])
        if all(c in got.columns for c in SALES_REQUIRED):
            margins = None
            for lb2, d2 in candidates:  # an optional sheet with one unit margin per SKU
                if lb2 not in (label, tpm[0]):
                    try:
                        margins = load_unit_margins(d2)
                        break
                    except IngestError:
                        continue
            return df, tpm[1], margins
    return None


def tpm_accounts(tpm_raw: pd.DataFrame, cfg: dict) -> list[str]:
    """Distinct account names in the TPM account columns (for choosing an account when none is configured)."""
    T = cfg["client"]["tpm"]
    by_norm = {_norm_header(c): c for c in tpm_raw.columns}
    names: dict[str, str] = {}
    for c in T["account_columns"]:
        src = by_norm.get(_norm_header(c))
        if src:
            for v in tpm_raw[src].dropna().astype(str).str.strip():
                if v:
                    names.setdefault(_norm(v), v)
    return sorted(names.values())


# --------------------------------------------------------------------------- consumption
def import_consumption(
    raw: pd.DataFrame, cfg: dict, issues: list[dict], margins: dict[str, float] | None = None
):
    """Returns (products, sales, accounting). `cfg` must already be passed through `client_cfg`.

    margins: optional {sku: unit margin} (see load_unit_margins); the engine reads it as `unit_margin`.
    """
    C = cfg["client"]["consumption"]
    df = map_columns(raw, C["column_aliases"]).reset_index(drop=True)
    miss = [c for c in SALES_REQUIRED if c not in df.columns]
    if miss:
        raise IngestError(f"consumption file is missing column(s) for: {', '.join(miss)}")
    for c in SALES_EXTRA:
        if c not in df.columns:
            df[c] = np.nan
    n_in = len(df)
    df["_src"] = np.arange(n_in) + 2
    price = df["avg_price"].map(_num)
    units = df["units"].map(_num)
    dollars = df["dollars"].map(_num)

    # V14: 0 units and no price (and no dollars) is a week with no data, not a week with zero sales
    missing = (units == 0) & ~(price > 0) & ~(dollars > 0)
    if missing.any():
        _issue(
            issues,
            "V14",
            "consumption",
            _loc(rows=int(missing.sum())),
            "rows with 0 units and no price are missing weeks, not zero sales",
            "treat_as_missing",
            rows=int(missing.sum()),
        )
    all_skus = set(df["sku"].astype(str).str.strip())
    df = df[~missing].reset_index(drop=True)

    # V16: SKUs with too few usable weeks
    keep_rows = np.ones(len(df), dtype=bool)
    n_short_rows = 0
    wk = df["week_ending"].map(parse_date)
    weeks_per_sku = wk.groupby(df["sku"].astype(str).str.strip()).nunique()
    cut = C["exclude_skus_with_weeks_at_most"]
    short = {s for s in all_skus if int(weeks_per_sku.get(s, 0)) <= cut}
    for s in sorted(short):
        m = (df["sku"].astype(str).str.strip() == s).to_numpy()
        n_short_rows += int(m.sum())
        keep_rows &= ~m
        _issue(
            issues,
            "V16",
            "consumption",
            _loc(sku=s, weeks=int(weeks_per_sku.get(s, 0))),
            f"SKU has {int(weeks_per_sku.get(s, 0))} usable week(s), at most {cut}; excluded",
            "exclude_sku",
            rows=int(m.sum()),
        )
    df = df[keep_rows].reset_index(drop=True)

    # products (one row per SKU). No unit cost in the file: list_price is the median shelf price, cogs only
    # when an assumed margin is configured (DEFAULT TO CONFIRM), otherwise margin is invalid and ROI is n/a.
    num_price = df["avg_price"].map(_num)
    med_price = num_price.where(num_price > 0).groupby(df["sku"].astype(str).str.strip()).median()
    prods = []
    for sku, g in df.groupby(df["sku"].astype(str).str.strip()):
        lp = float(med_price.get(sku, np.nan))
        prods.append(
            {
                "sku": sku,
                "subcategory": _mode(g["subcategory"]) or "Unknown",
                "product_family": _mode(g["product_family"]),
                "product_name": sku,
                "list_price": lp,
                "unit_cogs": np.nan,
                "unit_margin": (margins or {}).get(sku, np.nan),
                "pack_size": None,
            }
        )
    products_raw = pd.DataFrame(
        prods,
        columns=[
            "sku",
            "subcategory",
            "product_family",
            "product_name",
            "list_price",
            "unit_cogs",
            "pack_size",
            "unit_margin",
        ],
    )
    scratch: list[dict] = []
    products, _ = _clean_products(products_raw, scratch)
    n_v12 = sum(1 for i in scratch if i["code"] == "V12")
    if n_v12:
        _issue(
            issues,
            "V12",
            "consumption",
            _loc(skus=n_v12),
            "no unit cost or unit margin for these SKUs, so ROI is null (needs margin data) unless "
            "scorecard.margin_pct is set or a unit_margin per SKU is supplied",
            "flag_only",
            rows=n_v12,
        )
    products["product_family"] = (
        products_raw.set_index("sku").loc[products["sku"], "product_family"].to_numpy()
    )

    skus = set(products["sku"])
    sales, n_clean_in = _clean_sales(df[SALES_REQUIRED + SALES_EXTRA], skus, cfg, issues)
    sales["stores"] = sales["stores"].map(_num)
    sales["benchmark_baseline"] = sales["benchmark_baseline"].map(_num)
    sales["promo_flag"] = sales["promo_flag"].map(lambda v: _num(v) == 1)

    # V15: flag weeks with few stores selling (kept in the data; the engine still uses them)
    low = (sales["stores"] < C["min_stores"]).to_numpy()
    for i in np.flatnonzero(low):
        sales.at[i, "flags"] = [*sales.at[i, "flags"], "V15"]
    if low.any():
        _issue(
            issues,
            "V15",
            "consumption",
            _loc(rows=int(low.sum()), min_stores=C["min_stores"]),
            f"weeks with fewer than {C['min_stores']} stores selling; kept and flagged "
            "(the baseline may be distorted by thin distribution)",
            "flag_only",
            rows=int(low.sum()),
        )
    sales["family"] = sales["sku"].map(products.set_index("sku")["product_family"])

    n_excl = n_clean_in - len(sales)
    acc = {
        "input": n_in,
        "missing_weeks": int(missing.sum()),
        "excluded_short_skus": n_short_rows,
        "excluded_by_validation": n_excl,
        "loaded": len(sales),
        "skus_loaded": len(products),
        "skus_excluded": len(short),
        "low_store_rows": int(low.sum()),
    }
    assert n_in == acc["missing_weeks"] + n_short_rows + n_excl + len(sales), (
        "consumption row accounting broken"
    )
    return products, sales, acc


def _mode(s: pd.Series):
    s = s.dropna().astype(str).str.strip()
    s = s[s != ""]
    return s.mode().iloc[0] if len(s) else None


def load_unit_margins(df: pd.DataFrame) -> dict[str, float]:
    """{sku: unit margin} from an optional products sheet or CSV with a sku and a unit_margin column."""
    by = {_norm_header(c): c for c in df.columns}
    sku_col = next((by[k] for k in ("sku", "ofarm sku", "item", "item code") if k in by), None)
    m_col = next(
        (by[k] for k in ("unit margin", "unit_margin", "margin per unit", "profit per unit") if k in by), None
    )
    if not sku_col or not m_col:
        raise IngestError("margins file needs a sku column and a unit_margin column")
    out = {}
    for sku, m in zip(df[sku_col], df[m_col], strict=True):
        v = _num(m)
        if str(sku).strip() and v > 0:
            out[str(sku).strip()] = v
    return out


# --------------------------------------------------------------------------- TPM
def import_tpm(raw: pd.DataFrame, cfg: dict, issues: list[dict]):
    """Returns (rows, accounting). Only columns named in config are read, so person columns never get in."""
    T = cfg["client"]["tpm"]
    account = T.get("account")
    if not account:
        raise IngestError("no TPM account configured (client.tpm.account) and none passed in")
    cols = T["columns"]
    n_in = len(raw)
    by_norm = {_norm_header(c): c for c in raw.columns}

    def col(name):
        return by_norm.get(_norm_header(name)) if name else None

    acct_cols = [col(c) for c in T["account_columns"] if col(c)]
    if not acct_cols:
        raise IngestError("TPM file has none of the configured account columns")
    for need in ("product_family", "promoted_price", "everyday_price"):
        if not col(cols[need]):
            raise IngestError(f"TPM file is missing the '{cols[need]}' column")
    ptype_col = col(T["performance_type_column"])
    if not ptype_col:
        raise IngestError(f"TPM file is missing the '{T['performance_type_column']}' column")

    a_norm = _norm(account)
    in_acct = np.zeros(n_in, dtype=bool)
    for c in acct_cols:
        in_acct |= raw[c].map(_norm).to_numpy() == a_norm
    status_col = col(T["status_column"])
    cancelled = np.zeros(n_in, dtype=bool)
    if status_col:
        drop = {_norm(s) for s in T["drop_status"]}
        cancelled = raw[status_col].map(_norm).isin(drop).to_numpy()
    tmap = {_norm(k): v for k, v in T["performance_type_map"].items()}
    tactic = raw[ptype_col].map(lambda v: tmap.get(_norm(v)))
    wrong_type = tactic.isna().to_numpy()

    scope = in_acct & ~cancelled & ~wrong_type
    reasons = {
        "other account": int((~in_acct).sum()),
        "cancelled": int((in_acct & cancelled).sum()),
        "performance type not TPR / Display / Feature & Display": int(
            (in_acct & ~cancelled & wrong_type).sum()
        ),
    }
    for why, n in reasons.items():
        if n:
            _issue(
                issues,
                "T1",
                "tpm",
                _loc(reason=why, rows=n),
                f"TPM rows dropped: {why}",
                "drop_out_of_scope",
                rows=n,
            )

    d = raw[scope].reset_index(drop=True)
    tac = tactic[scope].reset_index(drop=True)
    out = pd.DataFrame(
        {
            "promotion_code": _str(d, col(cols["promotion_code"])),
            "allowance_code": _str(d, col(cols["allowance_code"])),
            "family": _str(d, col(cols["product_family"])),
            "tactic": tac,
            "rate_type": _str(d, col(cols["rate_type"])),
        }
    )
    for k in ("retail_start", "retail_end", "allowance_start", "allowance_end"):
        out[k] = d[col(cols[k])].map(parse_date) if col(cols[k]) else None
    for k in ("everyday_price", "promoted_price", "spend_actual", "spend_le", "spend_forecast"):
        out[k] = d[col(cols[k])].map(_num) if col(cols[k]) else np.nan

    # window: retail event dates if both are present and valid, else allowance dates
    def window(r):
        for a, b, src in (
            ("retail_start", "retail_end", "retail"),
            ("allowance_start", "allowance_end", "allowance"),
        ):
            s, e = r[a], r[b]
            if s is not None and e is not None and e >= s:
                return (s, e, src)
        return (None, None, "none")

    wins = [window(r) for _, r in out.iterrows()]
    out["start"] = [w[0] for w in wins]
    out["end"] = [w[1] for w in wins]
    out["window_source"] = [w[2] for w in wins]
    nowin = (out["window_source"] == "none").to_numpy()
    if nowin.any():
        _issue(
            issues,
            "T2",
            "tpm",
            _loc(rows=int(nowin.sum())),
            "TPM rows have no usable start/end date (retail event or allowance); excluded",
            "exclude_row",
            rows=int(nowin.sum()),
        )
    out = out[~nowin].reset_index(drop=True)

    # depth from shelf prices
    ev, pr = out["everyday_price"], out["promoted_price"]
    ok = (ev > 0) & (pr > 0) & (pr < ev)
    out["depth"] = np.where(ok, 1 - pr / ev.where(ev > 0), np.nan)

    # spend: actual, else LE, else forecast; record which
    basis, spend = [], []
    for r in out.itertuples():
        for name, v in (("actual", r.spend_actual), ("le", r.spend_le), ("forecast", r.spend_forecast)):
            if v == v and v > 0:
                basis.append(name)
                spend.append(float(v))
                break
        else:
            basis.append("missing")
            spend.append(np.nan)
    out["spend"], out["spend_basis"] = spend, basis
    lump = {_norm(x) for x in T["lump_sum_rate_types"]}
    out["is_lump_sum"] = out["rate_type"].map(_norm).isin(lump)
    out["family_key"] = out["family"].map(_norm)
    out["promotion_key"] = out["promotion_code"].where(out["promotion_code"] != "", out["allowance_code"])

    kept = len(out)
    acc = {
        "input": n_in,
        "kept": kept,
        "dropped_other_account": reasons["other account"],
        "dropped_cancelled": reasons["cancelled"],
        "dropped_type": reasons["performance type not TPR / Display / Feature & Display"],
        "dropped_no_window": int(nowin.sum()),
        "lump_sum_rows": int(out["is_lump_sum"].sum()),
        "spend_basis": out["spend_basis"].value_counts().to_dict(),
    }
    assert n_in == kept + sum(v for k, v in acc.items() if k.startswith("dropped_")), (
        "TPM row accounting broken"
    )
    return out, acc


def _str(d: pd.DataFrame, c) -> pd.Series:
    if not c:
        return pd.Series([""] * len(d), dtype=object)
    return d[c].map(lambda v: "" if v is None or (isinstance(v, float) and v != v) else str(v).strip())


# --------------------------------------------------------------------------- events
def _overlap_days(a0: date, a1: date, b0: date, b1: date) -> int:
    return max(0, (min(a1, b1) - max(a0, b0)).days + 1)


def build_events(
    sales: pd.DataFrame, products: pd.DataFrame, tpm: pd.DataFrame, cfg: dict, issues: list[dict]
):
    """One event per run of consecutive Promo_1 = 1 weeks per SKU/retailer, attached to TPM where possible."""
    E = cfg["client"]["events"]
    C = cfg["client"]["consumption"]
    min_days = E["min_days"]
    runs = []
    for (sku, ret), g in sales.groupby(["sku", "retailer"]):
        g = g.sort_values("we")
        weeks = list(g.loc[g["promo_flag"], "we"])
        for run in _runs(weeks):
            runs.append((sku, ret, run))
    runs.sort(key=lambda t: (t[2][0], t[0], t[1]))

    # candidate TPM promotion groups: (promotion_key, family_key)
    groups = {}
    for (pk, fk), g in tpm.groupby(["promotion_key", "family_key"]):
        groups[(pk, fk)] = g
    fam_of = (
        products.set_index("sku")["product_family"].map(lambda v: "" if v is None else _norm(v)).to_dict()
    )
    by_sku = {k: g.sort_values("we").set_index("we") for k, g in sales.groupby(["sku", "retailer"])}

    ev_rows = []
    for n, (sku, ret, run) in enumerate(runs, start=1):
        start, end = run[0] - timedelta(days=6), run[-1]
        fk = fam_of.get(sku, "")
        best = None
        n_cand = 0
        for (pk, gfk), g in groups.items():
            if gfk != fk or not fk:
                continue
            covered = 0
            for w in run:
                ws = w - timedelta(days=6)
                if any(_overlap_days(ws, w, r.start, r.end) >= min_days for r in g.itertuples()):
                    covered += 1
            if covered:
                n_cand += 1
                first = min(g["start"])
                rank = (-covered, first, str(pk))
                if best is None or rank < best[0]:
                    best = (rank, pk, gfk)
        code = f"E{n:03d}-{start.isoformat()}"  # short: fact ids built from it must fit 80 chars
        sdf = by_sku[(sku, ret)]
        units_in = float(sdf.loc[[w for w in run if w in sdf.index], "units"].sum())
        ev_rows.append(
            {
                "event_code": code,
                "sku": sku,
                "retailer": ret,
                "start": start,
                "end": end,
                "n_weeks": len(run),
                "units": units_in,
                "promotion_key": best[1] if best else None,
                "family_key": best[2] if best else None,
                "candidates": n_cand,
                "source_row": n,
            }
        )

    ev = pd.DataFrame(ev_rows)
    if ev.empty:
        ev = pd.DataFrame(columns=EVENT_META_COLUMNS)
    ev["matched"] = ev["promotion_key"].notna()

    # per-event fields
    ev["tactic"], ev["depth"] = E["unmatched_tactic"], np.nan
    ev["trade_spend"], ev["fixed_fee"] = np.nan, 0.0
    ev["spend_basis"], ev["tpm_rows"] = "", 0
    for (pk, fk), idx in ev[ev["matched"]].groupby(["promotion_key", "family_key"]).groups.items():
        g = groups[(pk, fk)]
        w = ev.loc[idx, "units"].to_numpy(dtype=float)
        share = w / w.sum() if w.sum() > 0 else np.full(len(w), 1 / len(w))
        have = g["spend"].dropna()
        total = float(have.sum()) if len(have) else np.nan
        lump = float(g.loc[g["is_lump_sum"], "spend"].dropna().sum())
        top = g.sort_values("spend", ascending=False, na_position="last").iloc[0]
        depth = g["depth"].dropna()
        ev.loc[idx, "tactic"] = top["tactic"]
        ev.loc[idx, "depth"] = float(depth.median()) if len(depth) else np.nan
        ev.loc[idx, "trade_spend"] = total * share if total == total else np.nan
        ev.loc[idx, "fixed_fee"] = lump * share
        ev.loc[idx, "spend_basis"] = ",".join(sorted(set(g["spend_basis"])))
        ev.loc[idx, "tpm_rows"] = len(g)

    # V17: no visible price cut in the observed shelf price
    min_cut = C["min_visible_price_cut"]
    flags = []
    n_nocut = 0
    for r in ev.itertuples():
        f = []
        s = by_sku[(r.sku, r.retailer)]
        in_run = s[(s.index >= r.end - timedelta(days=7 * (r.n_weeks - 1))) & (s.index <= r.end)]
        during = in_run.loc[in_run["avg_price"] > 0, "avg_price"].median()
        prior = (
            s[(s.index < r.start) & ~s["promo_flag"] & (s["avg_price"] > 0)]
            .tail(cfg["metrics"]["regular_price_weeks_before_event"])["avg_price"]
            .median()
        )
        if during == during and prior == prior and prior > 0 and (prior - during) / prior < min_cut:
            f.append("V17")
            n_nocut += 1
            _issue(
                issues,
                "V17",
                "promotions",
                _loc(event_code=r.event_code),
                f"promotion shows no visible price cut (observed price fell {(prior - during) / prior:.1%}, "
                f"less than {min_cut:.0%}); kept",
                "flag_only",
            )
        if not r.matched:
            f.append("T5")
        flags.append(f)
    ev["flags"] = flags

    # reporting counts + issues
    n_unmatched = int((~ev["matched"]).sum())
    if n_unmatched:
        _issue(
            issues,
            "T5",
            "promotions",
            _loc(events=n_unmatched),
            "promo runs with no TPM promotion for the same product family and week; "
            "tactic Unknown, spend missing",
            "flag_only",
            rows=n_unmatched,
        )
    matched_groups = set(
        zip(ev.loc[ev["matched"], "promotion_key"], ev.loc[ev["matched"], "family_key"], strict=True)
    )
    unused = [k for k in groups if k not in matched_groups]
    if unused:
        _issue(
            issues,
            "T6",
            "tpm",
            _loc(promotions=len(unused)),
            "TPM promotions (per product family) whose window has no promo weeks in the consumption data",
            "flag_only",
            rows=len(unused),
        )
    no_spend = ev[ev["matched"] & ev["trade_spend"].isna()]
    if len(no_spend):
        _issue(
            issues,
            "T3",
            "promotions",
            _loc(events=len(no_spend)),
            "matched TPM promotions have no actual, LE or forecast spend; spend missing, ROI n/a",
            "flag_only",
            rows=len(no_spend),
        )
    no_depth = ev[ev["matched"] & ev["depth"].isna()]
    if len(no_depth):
        _issue(
            issues,
            "T4",
            "promotions",
            _loc(events=len(no_depth)),
            "matched TPM promotions have no valid promoted-below-everyday shelf prices; depth n/a",
            "flag_only",
            rows=len(no_depth),
        )

    promos = pd.DataFrame(
        {
            "event_code": ev["event_code"],
            "sku": ev["sku"],
            "retailer": ev["retailer"],
            "tactic": ev["tactic"],
            "start": ev["start"],
            "end": ev["end"],
            "discount_per_unit": np.nan,  # not used: there is no per-unit shelf discount in the TPM rate
            "fixed_fee": ev["fixed_fee"],
            "flags": ev["flags"],
            "source_row": ev["source_row"],
            "depth": ev["depth"],
            "trade_spend": ev["trade_spend"],
        },
        columns=PROMO_COLUMNS,
    )
    # why the unused TPM promotions found no promo weeks (counts only)
    fams = set(fam_of.values()) - {""}
    lo, hi = (min(sales["we"]), max(sales["we"])) if len(sales) else (None, None)
    why = {
        "family_not_in_consumption": 0,
        "window_outside_consumption_dates": 0,
        "in_range_but_no_promo_week": 0,
    }
    for k in unused:
        g = groups[k]
        if k[1] not in fams:
            why["family_not_in_consumption"] += 1
        elif lo is None or max(g["end"]) < lo - timedelta(days=6) or min(g["start"]) > hi:
            why["window_outside_consumption_dates"] += 1
        else:
            why["in_range_but_no_promo_week"] += 1
    counts = {
        "events": len(ev),
        "matched_to_tpm": int(ev["matched"].sum()),
        "unmatched": n_unmatched,
        "tpm_promotions_with_no_promo_weeks": len(unused),
        "tpm_promotions": len(groups),
        "tpm_no_promo_weeks_why": why,
        "events_with_several_tpm_candidates": int((ev["candidates"] > 1).sum()),
        "events_no_visible_price_cut": n_nocut,
        "events_matched_without_spend": len(no_spend),
        "events_matched_without_depth": len(no_depth),
    }
    return promos, ev, counts


# --------------------------------------------------------------------------- orchestration
def build_client_data(
    consumption_raw: pd.DataFrame,
    tpm_raw: pd.DataFrame,
    cfg: dict,
    account: str | None = None,
    margins: dict[str, float] | None = None,
) -> tuple[ClientData, dict]:
    """Importers + event builder. Returns the data and the client-adjusted config to run the engine with."""
    ccfg = client_cfg(cfg, account)
    issues: list[dict] = []
    products, sales, cons_acc = import_consumption(consumption_raw, ccfg, issues, margins)
    tpm, tpm_acc = import_tpm(tpm_raw, ccfg, issues)
    promos, meta, counts = build_events(sales, products, tpm, ccfg, issues)
    sales = _flag_stockouts(sales, promos, ccfg, issues)
    data = ClientData(
        products=products,
        sales=sales,
        promotions=promos,
        event_meta=meta,
        tpm=tpm,
        issues=issues,
        accounting={"consumption": cons_acc, "tpm": tpm_acc},
        counts=counts,
    )
    return data, ccfg


def benchmark_wape(baseline: pd.DataFrame, sales: pd.DataFrame, cfg: dict) -> dict:
    """WAPE of our baseline versus the source's own baseline in promo weeks: sum|ours - theirs| / sum(theirs).

    Reported overall and for weeks with at least `benchmark.min_stores_subset` stores selling.
    """
    min_stores = cfg["client"]["benchmark"]["min_stores_subset"]
    b = baseline.rename(columns={"week_ending": "we"})
    s = sales.assign(stores=sales["stores"] if "stores" in sales.columns else np.nan)
    s = s[["sku", "retailer", "we", "benchmark_baseline", "stores"]]
    m = b.merge(s, on=["sku", "retailer", "we"], how="inner")
    m = m[m["is_promo"] & m["benchmark_baseline"].notna() & (m["benchmark_baseline"] > 0)]

    def wape(d: pd.DataFrame) -> dict:
        if d.empty:
            return {"wape": float("nan"), "weeks": 0}
        err = (d["baseline_units"] - d["benchmark_baseline"]).abs().sum()
        return {"wape": float(err / d["benchmark_baseline"].sum()), "weeks": int(len(d))}

    return {
        "overall": wape(m),
        "min_stores": min_stores,
        f"stores_ge_{min_stores}": wape(m[m["stores"] >= min_stores]),
    }
