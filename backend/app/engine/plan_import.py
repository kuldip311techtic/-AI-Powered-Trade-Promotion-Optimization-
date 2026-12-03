"""Scorecard mode: the Developer Plan's one-file input (one row per SKU per week).

Pure: pandas in, pandas out. Turns that file into the three canonical tables (products, sales, promotions) the
existing validation (`ingest.validate_and_normalize`) already knows, so every V-rule applies. Column names
and defaults come from the `plan_input:` block of the config.

Errors are loud and readable (IngestError): a missing column, a value that is not a date, a promo flag that is
not 0/1. Nothing is dropped silently.

What is built:
 * sales      week_ending = week_start + 6 days; price = avg_price_usd, else revenue / units
 * products   regular price = median base_price_usd; unit margin = the per-SKU margin sheet, else the median
              unit_margin_usd; no unit cost (the margin is used directly)
 * promotions one event per promo_id and SKU (or per run of consecutive promo weeks without a promo_id);
              depth = discount_pct / 100; trade spend = the sum of trade_spend_usd over the event's weeks
              (the plan puts the event total on the first week); discount per unit = depth x regular price
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

import numpy as np
import pandas as pd

from .ingest import WEEKDAY_NAMES, IngestError, _is_blank, _norm_header, _num, _runs, parse_date

TRUE_WORDS = {"1", "1.0", "true", "yes", "y", "t"}
FALSE_WORDS = {"0", "0.0", "false", "no", "n", "f"}
SKU_ALIASES = ("sku_id", "sku")


@dataclass
class PlanInput:
    tables: dict[str, pd.DataFrame]
    info: dict
    week_ending_day: str
    notes: list[str] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)  # {code, message}: shown in the data-quality list


def _lookup(cfg: dict) -> dict[str, str]:
    out = {}
    for canon, aliases in cfg["plan_input"]["column_aliases"].items():
        for a in [canon, *aliases]:
            out[_norm_header(a)] = canon
    return out


def map_plan_columns(df: pd.DataFrame, cfg: dict) -> dict[str, str]:
    """canonical -> source column for every header that matches (first match wins)."""
    look, out = _lookup(cfg), {}
    for c in df.columns:
        canon = look.get(_norm_header(c))
        if canon and canon not in out:
            out[canon] = str(c)
    return out


def find_plan_table(candidates: list[tuple[str, pd.DataFrame]], cfg: dict):
    """The (label, dataframe) whose headers include week_start and sku_id, or None."""
    for label, df in candidates:
        got = map_plan_columns(df, cfg)
        if "week_start" in got and "sku_id" in got:
            return label, df
    return None


def _margin_sheet(candidates, used_label: str, cfg: dict) -> dict[str, float]:
    """A separate sheet with one unit margin per SKU (sku_id + unit_margin_usd, no week column)."""
    for label, df in candidates:
        if label == used_label:
            continue
        got = map_plan_columns(df, cfg)
        if "sku_id" in got and "unit_margin_usd" in got and "week_start" not in got:
            m = pd.DataFrame(
                {
                    "sku": df[got["sku_id"]].astype(str).str.strip(),
                    "m": df[got["unit_margin_usd"]].map(_num),
                }
            )
            m = m[(m["m"] > 0) & (m["sku"] != "")]
            return m.groupby("sku")["m"].first().to_dict()
    return {}


def _rows(idx) -> str:
    rows = [int(i) + 2 for i in idx]  # the file's own row numbers: header is row 1
    shown = ", ".join(str(r) for r in rows[:5])
    return (
        f"row {shown}"
        if len(rows) == 1
        else f"rows {shown}" + (f" and {len(rows) - 5} more" if len(rows) > 5 else "")
    )


def _flag(v):
    s = "" if v is None or (isinstance(v, float) and np.isnan(v)) else str(v).strip().lower()
    if s in TRUE_WORDS:
        return 1
    if s in FALSE_WORDS:
        return 0
    return None


def read_plan(candidates: list[tuple[str, pd.DataFrame]], cfg: dict) -> PlanInput:
    found = find_plan_table(candidates, cfg)
    if found is None:
        raise IngestError("no sheet or file has the plan layout (week_start and sku_id columns)")
    label, raw = found
    P = cfg["plan_input"]
    got = map_plan_columns(raw, cfg)
    missing = [c for c in P["required"] if c not in got]
    if missing:
        raise IngestError(
            f"{label} is missing required column(s): {', '.join(missing)}. "
            f"Columns found: {', '.join(str(c) for c in raw.columns)}"
        )
    if len(raw) == 0:
        raise IngestError(f"{label} has a header but no data rows")
    df = pd.DataFrame({canon: raw[src] for canon, src in got.items()}).reset_index(drop=True)

    ws = df["week_start"].map(parse_date)
    bad = df.index[ws.isna()]
    if len(bad):
        ex = df.loc[bad[0], "week_start"]
        shown = "(blank)" if _is_blank(ex) else repr(str(ex))
        raise IngestError(
            f"{label}: week_start has {len(bad)} value(s) that are not valid dates "
            f"({_rows(bad)}, e.g. {shown}). "
            "Use YYYY-MM-DD, for example 2024-01-01."
        )
    df["_ws"] = ws
    flag = df["promo_flag"].map(_flag)
    badf = df.index[flag.isna()]
    if len(badf):
        raise IngestError(
            f"{label}: promo_flag must be 0 or 1 ({_rows(badf)}, e.g. {str(df.loc[badf[0], 'promo_flag'])!r})"
        )
    df["_promo"] = flag.astype(int)
    for c in ("sku_id", "retailer"):
        df[c] = df[c].astype(str).str.strip()
    blank = df.index[(df["sku_id"] == "") | (df["retailer"] == "")]
    if len(blank):
        raise IngestError(f"{label}: sku_id and retailer cannot be blank ({_rows(blank)})")

    notes: list[str] = []
    if df["_promo"].any():
        miss = [c for c in P["required_if_promo"] if c not in got]
        if miss:
            raise IngestError(
                f"{label} has promo weeks (promo_flag = 1) but no {', '.join(miss)} column. "
                "These columns are required whenever a week is flagged as a promotion."
            )

    # weeks end 6 days after they start; the week-ending weekday is the one the data uses
    df["_we"] = df["_ws"].map(lambda d: d + timedelta(days=6))
    wd = int(df["_we"].map(lambda d: d.weekday()).mode().iloc[0])
    week_ending_day = WEEKDAY_NAMES[wd].capitalize()

    price = df["avg_price_usd"].map(_num) if "avg_price_usd" in df else pd.Series(np.nan, index=df.index)
    units, revenue = df["units"].map(_num), df["revenue_usd"].map(_num)
    with np.errstate(divide="ignore", invalid="ignore"):
        derived = np.where(units > 0, revenue / units, np.nan)
    price = price.where(price.notna(), pd.Series(derived, index=df.index))
    sales = pd.DataFrame(
        {
            "week_ending": df["_we"].map(lambda d: d.isoformat()),
            "sku": df["sku_id"],
            "retailer": df["retailer"],
            "units": df["units"],
            "avg_price": price,
        }
    )

    base = df["base_price_usd"].map(_num)
    negb = base.index[base < 0]
    if len(negb):
        raise IngestError(
            f"{label}: base_price_usd cannot be negative ({_rows(negb)}). Prices must be zero or more."
        )
    margin_sheet = _margin_sheet(candidates, label, cfg)
    margin_col = (
        df["unit_margin_usd"].map(_num) if "unit_margin_usd" in df else pd.Series(np.nan, index=df.index)
    )
    prod_rows = []
    for sku, g in df.groupby("sku_id", sort=False):
        b = base[g.index]
        b = b[b > 0]
        m = margin_col[g.index]
        m = m[m > 0]
        names = g["sku_name"].dropna().astype(str).str.strip() if "sku_name" in g else pd.Series(dtype=str)
        names = names[names != ""]
        prod_rows.append(
            {
                "sku": sku,
                "product_name": names.iloc[0] if len(names) else None,
                "subcategory": P["default_subcategory"],
                "list_price": float(b.median()) if len(b) else np.nan,
                "unit_cogs": np.nan,
                "unit_margin": margin_sheet.get(sku, float(m.median()) if len(m) else np.nan),
            }
        )
    products = pd.DataFrame(prod_rows)

    warnings = _scope_warnings(df, wd)
    promos = _events(df, base, got, cfg, notes, warnings)
    tables = {"sales": sales, "products": products, "promotions": promos}
    info = _info(got, label)
    return PlanInput(tables, info, week_ending_day, notes, warnings)


def _scope_warnings(df: pd.DataFrame, week_ending_wd: int) -> list[dict]:
    """The plan's scope (one retailer, 3-5 SKUs, Monday weeks) is advice, not a limit: warn, never reject."""
    out = []
    n_ret, n_sku = df["retailer"].nunique(), df["sku_id"].nunique()
    if n_ret > 1:
        msg = f"The plan layout is for one retailer; this file has {n_ret}. "
        msg += "Each retailer-SKU series is analysed on its own, but the scorecard was designed for one."
        out.append({"code": "P1", "message": msg})
    if not 3 <= n_sku <= 5:
        out.append(
            {
                "code": "P2",
                "message": f"The plan layout is for 3-5 SKUs; this file has {n_sku}. Analysed as is.",
            }
        )
    odd = int((df["_ws"].map(lambda d: d.weekday()) != 0).sum())
    if odd:
        msg = f"week_start should be a Monday; {odd} row(s) are another weekday. "
        msg += "Weeks end 6 days after the start, and odd rows are snapped to the file's usual weekday."
        out.append({"code": "P3", "message": msg})
    return out


def _clean_id(v) -> str:
    s = "" if v is None or (isinstance(v, float) and np.isnan(v)) else str(v).strip()
    return "" if s.lower() in ("nan", "none", "null") else s


def _events(
    df: pd.DataFrame, base: pd.Series, got: dict, cfg: dict, notes: list[str], warnings: list[dict]
) -> pd.DataFrame:
    pr = df[df["_promo"] == 1]
    cols = ["event_code", "sku", "retailer", "tactic", "start_date", "end_date", "discount_per_unit",
            "fixed_fee", "depth", "trade_spend"]  # fmt: skip
    if pr.empty:
        return pd.DataFrame(columns=cols)
    has_id = "promo_id" in df
    groups: list[tuple[str, pd.DataFrame]] = []
    split_ids, blank_skus = set(), set()
    for (_ret, sku), g in pr.groupby(["retailer", "sku_id"], sort=False):
        g = g.sort_values("_ws")
        ids = g["promo_id"].map(_clean_id) if has_id else pd.Series("", index=g.index)
        for pid, gg in g.groupby(ids, sort=False):
            # one event per run of consecutive weeks: a promo_id reused for two separate windows is two events
            runs = _runs(list(gg["_ws"]))
            if pid and len(runs) > 1:
                split_ids.add(pid)
            if not pid:
                blank_skus.add(sku)
            for k, run in enumerate(runs, start=1):
                groups.append((f"{pid}-{k}" if pid and len(runs) > 1 else pid, gg[gg["_ws"].isin(run)]))
    if split_ids:
        msg = "promo_id used for separate windows was split into one event per window: "
        warnings.append({"code": "P4", "message": msg + ", ".join(sorted(split_ids)[:5])})
    if blank_skus:
        msg = "promo weeks with no promo_id were grouped by consecutive weeks for: "
        warnings.append({"code": "P5", "message": msg + ", ".join(sorted(blank_skus)[:5])})
        notes.append("promo weeks without a promo_id were grouped by consecutive weeks")
    # event codes: the promo_id when it is unique, else promo_id-sku, else P1, P2...
    counts: dict[str, int] = {}
    for pid, _ in groups:
        counts[pid] = counts.get(pid, 0) + 1
    out = []
    for n, (pid, g) in enumerate(groups, start=1):
        first = g.iloc[0]
        code = pid if pid and counts[pid] == 1 else (f"{pid}-{first['sku_id']}" if pid else f"P{n}")
        disc = g["discount_pct"].map(_num) if "discount_pct" in g else pd.Series(np.nan, index=g.index)
        d = disc.dropna()
        depth = float(d.iloc[0]) / 100 if len(d) else np.nan
        spend_vals = (
            g["trade_spend_usd"].map(_num).dropna() if "trade_spend_usd" in g else pd.Series(dtype=float)
        )
        spend = float(spend_vals.sum()) if len(spend_vals) else np.nan
        reg = base[g.index]
        reg = reg[reg > 0]
        regp = float(reg.iloc[0]) if len(reg) else np.nan
        tactic = (
            g["promo_type"].dropna().astype(str).str.strip() if "promo_type" in g else pd.Series(dtype=str)
        )
        tactic = tactic[tactic != ""]
        out.append(
            {
                "event_code": code,
                "sku": first["sku_id"],
                "retailer": first["retailer"],
                "tactic": tactic.iloc[0] if len(tactic) else "",
                "start_date": g["_ws"].min().isoformat(),
                "end_date": (g["_ws"].max() + timedelta(days=6)).isoformat(),
                "discount_per_unit": depth * regp if depth == depth and regp == regp else np.nan,
                "fixed_fee": 0.0,
                "depth": depth,
                "trade_spend": spend,
            }
        )
    return pd.DataFrame(out, columns=cols)


def _info(got: dict, label: str) -> dict:
    """The column-mapping view (what each canonical column was read from) for the three derived tables."""

    def entries(pairs):
        return [
            {
                "canonical": canon,
                "required": req,
                "source_column": got.get(src) if src else None,
                "score": 1.0 if src and src in got else 0.0,
                "suggested_by": "alias" if src and src in got else "none",
            }
            for canon, src, req in pairs
        ]

    info = {
        "sales": [("week_ending", "week_start", True), ("sku", "sku_id", True),
                  ("retailer", "retailer", True),
                  ("units", "units", True),
                  ("avg_price", "avg_price_usd" if "avg_price_usd" in got else "revenue_usd", True)],
        "promotions": [("event_code", "promo_id", False), ("sku", "sku_id", True),
                       ("retailer", "retailer", True),
                       ("tactic", "promo_type", True), ("start_date", "week_start", True),
                       ("end_date", "week_start", True), ("discount_per_unit", "discount_pct", True)],
        "products": [("sku", "sku_id", True), ("product_name", "sku_name", False),
                     ("list_price", "base_price_usd", True), ("unit_margin", "unit_margin_usd", False)],
    }  # fmt: skip
    return {
        k: {"entries": entries(v), "source": label, "complete": True, "unmapped": []} for k, v in info.items()
    }
