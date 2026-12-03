"""M1 ingestion rules as pure functions (pandas in, pandas out). No FastAPI, no database.

Issue codes (definitions in poc/poc_brief.md):
 V1 duplicate row · V2 bad/blank date (excluded) or date off the week-ending day (snapped) · V3 unknown SKU
 V4 negative/non-numeric units · V5 missing/zero/outlier price · V6 stockout window · V7 missing week
 V8 promo end before start · V9 overlapping promos · V10 invalid discount · V11 unmapped tactic
 V12 invalid product margin inputs · V13 promotion the engine cannot analyse (kept in the data, skipped by M2)
Scorecard-mode (client files, see client_import.py):
 V14 consumption row with 0 units and no price = missing week · V15 week with fewer stores than the minimum
 V16 SKU with too few weeks, excluded · V17 promotion with no visible price cut
 T1 TPM row out of scope · T2 TPM row with no usable window · T3 matched promotion with no spend figure
 T4 matched promotion with no valid shelf prices · T5 promo run with no TPM promotion
 T6 TPM promotion with no promo weeks · T7 TPM account chosen automatically (info)
 Plan layout (plan_import.py): P1 more than one retailer · P2 SKU count outside 3-5 · P3 week_start not Monday
 P4 promo_id reused for separate windows (split) · P5 promo weeks with no promo_id (grouped by run)

Non-finite numbers (inf, -inf, nan) are never valid: units -> V4, avg_price -> V5, discount_per_unit and
fixed_fee -> V10 (an unusable fee makes the trade spend unusable), list_price / unit_cogs -> V12.

Rule 8: input rows = loaded + excluded, per file. Nothing is dropped without an issue row.
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

REQUIRED = {
    "sales": ["week_ending", "sku", "retailer", "units", "avg_price"],
    "promotions": ["event_code", "sku", "retailer", "tactic", "start_date", "end_date", "discount_per_unit"],
    "products": ["sku", "subcategory", "list_price", "unit_cogs"],
}
OPTIONAL = {
    "sales": ["acv"],
    "promotions": ["fixed_fee"],
    "products": ["product_name", "pack_size", "unit_margin"],
}
KINDS = ["sales", "promotions", "products"]


class IngestError(ValueError):
    """Fatal problem with the uploaded files (missing sheet/columns, unreadable file, too large)."""


@dataclass
class IngestResult:
    products: pd.DataFrame
    sales: pd.DataFrame
    promotions: pd.DataFrame
    issues: list[dict] = field(default_factory=list)
    accounting: dict = field(default_factory=dict)  # kind -> {input, loaded, excluded}


# --------------------------------------------------------------------------- reading + mapping
SEVERITY_BY_HANDLING = {
    "exclude_row": "error",
    "auto_fix_snap_date": "warning",
    "auto_fix_swap": "warning",
    "flag_null_price": "warning",
    "map_to_other_flag": "warning",
    "flag_only": "warning",
    "skip_event": "warning",
    "treat_as_missing": "warning",
    "exclude_sku": "warning",
    "drop_out_of_scope": "info",
}
FIX_TEXT = {
    "exclude_row": "Row excluded and counted in the reconciliation "
    "(a non-finite number such as inf or nan counts as invalid)",
    "auto_fix_snap_date": "Date snapped to the week-ending day",
    "auto_fix_swap": "Start and end dates swapped",
    "flag_null_price": "Price ignored; row kept and flagged",
    "map_to_other_flag": "Treated as tactic Other; row kept and flagged",
    "flag_only": "Flagged; no data changed",
    "skip_event": "Event kept in the data but skipped by the analysis (no lift, ROI or recommendations)",
    "treat_as_missing": "Treated as a missing week, not as zero sales; row left out of the series",
    "exclude_sku": "SKU left out of the analysis; its rows are counted in the reconciliation",
    "drop_out_of_scope": "Row outside the configured scope (account, status or type); counted, not analysed",
}


def _norm_header(h) -> str:
    return re.sub(r"[\s_]+", " ", str(h).strip().lower())


def _alias_lookup(cfg: dict, kind: str) -> dict[str, str]:
    out = {}
    for canon, aliases in cfg["ingestion"]["column_aliases"][kind].items():
        for a in [canon, *aliases]:
            out[_norm_header(a)] = canon
    return out


def suggest_mapping(
    columns: list, kind: str, cfg: dict, saved: dict | None = None, override: dict | None = None
) -> list[dict]:
    """Auto-suggest canonical -> source column.

    Priority: manual override, this tenant's saved mapping, exact name, configured alias, name similarity.
    One source column is used at most once.
    """
    from difflib import SequenceMatcher

    canons = REQUIRED[kind] + OPTIONAL[kind]
    cols = [str(c) for c in columns]
    norm = {c: _norm_header(c) for c in cols}
    lookup = _alias_lookup(cfg, kind)
    chosen: dict[str, tuple[str, float, str]] = {}
    used: set[str] = set()

    def take(canon, col, score, how):
        if canon not in chosen and col not in used:
            chosen[canon] = (col, score, how)
            used.add(col)

    for canon in canons:  # manual override
        if override and canon in override and override[canon] in cols:
            take(canon, override[canon], 1.0, "manual")
    for canon in canons:  # saved mapping from this tenant's last upload
        if saved and saved.get(canon) in cols:
            take(canon, saved[canon], 1.0, "saved")
    for canon in canons:  # exact
        for c in cols:
            if norm[c] == _norm_header(canon):
                take(canon, c, 1.0, "exact")
    for canon in canons:  # alias
        for c in cols:
            if lookup.get(norm[c]) == canon:
                take(canon, c, 0.95, "alias")
    cand = []  # similarity
    for canon in canons:
        if canon in chosen:
            continue
        names = [_norm_header(canon)] + [a for a, k in lookup.items() if k == canon]
        for c in cols:
            if c not in used:
                cand.append((max(SequenceMatcher(None, norm[c], n).ratio() for n in names), canon, c))
    for score, canon, c in sorted(cand, reverse=True):
        if score >= cfg["ingestion"]["mapping"]["min_similarity"]:
            take(canon, c, round(score, 2), "similarity")
    return [
        {
            "canonical": c,
            "required": c in REQUIRED[kind],
            "source_column": chosen[c][0] if c in chosen else None,
            "score": round(chosen[c][1], 2) if c in chosen else 0.0,
            "suggested_by": chosen[c][2] if c in chosen else "none",
        }
        for c in canons
    ]


def _complete(entries: list[dict]) -> bool:
    return all(e["source_column"] for e in entries if e["required"])


def _matched_required(entries: list[dict]) -> int:
    return sum(1 for e in entries if e["required"] and e["source_column"])


def _promote_header(raw: pd.DataFrame) -> pd.DataFrame:
    """Use the first row as the header ourselves (pandas would silently rename a repeated name to 'x.1',
    which hides a duplicated column). A blank header cell becomes 'Unnamed: i', as pandas does."""
    if raw.empty:
        return pd.DataFrame()
    names = [
        "" if (h is None or (isinstance(h, float) and np.isnan(h))) else str(h).strip() for h in raw.iloc[0]
    ]
    df = raw.iloc[1:].reset_index(drop=True)
    df.columns = [h if h else f"Unnamed: {i}" for i, h in enumerate(names)]
    return df


def _read_candidates(named_files: list[tuple[str, bytes]], cfg: dict) -> list[tuple[str, pd.DataFrame]]:
    max_bytes = cfg["ingestion"]["max_upload_mb"] * 1024 * 1024
    if sum(len(b) for _, b in named_files) > max_bytes:
        raise IngestError(f"upload exceeds {cfg['ingestion']['max_upload_mb']} MB")
    candidates: list[tuple[str, pd.DataFrame]] = []
    for fname, data in named_files:
        low = fname.lower()
        try:
            if low.endswith((".xlsx", ".xlsm")):
                sheets = pd.read_excel(
                    io.BytesIO(data), sheet_name=None, dtype=object, engine="openpyxl", header=None
                )
                candidates += [(f"{fname}:{sn}", _promote_header(df)) for sn, df in sheets.items()]
            elif low.endswith(".csv"):
                raw = pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False, header=None)
                candidates.append((fname, _promote_header(raw)))
            else:
                raise IngestError(f"unsupported file type: {fname} (use .csv or .xlsx)")
        except IngestError:
            raise
        except Exception as exc:  # unreadable file
            raise IngestError(f"could not read {fname}: {exc}") from exc
    return candidates


def _check_table_shape(label: str, kind: str, df: pd.DataFrame) -> None:
    """Reject a matched table that repeats a column name or has no data rows."""
    seen: dict[str, str] = {}
    for c in df.columns:
        key = _norm_header(c)
        if key in seen:
            raise IngestError(
                f"{label} has a duplicated column name '{seen[key]}' ('{c}'); rename or remove one of them"
            )
        seen[key] = str(c)
    if len(df) == 0:
        raise IngestError(f"{label} has a header but no data rows ({kind} table)")


def read_tables_with_mapping(
    named_files: list[tuple[str, bytes]], cfg: dict, saved: dict | None = None, overrides: dict | None = None
) -> tuple[dict[str, pd.DataFrame], dict]:
    """Accept three CSV/XLSX files, or one workbook with three sheets.
    Returns ({kind: dataframe with canonical columns}, {kind: {entries, unmapped, complete, source}})."""
    candidates = _read_candidates(named_files, cfg)
    scored = []
    sheet_bonus = cfg["ingestion"]["mapping"]["sheet_bonus"]
    for label, df in candidates:
        hint = _norm_header(label)
        for kind in KINDS:
            ov = (overrides or {}).get(kind)
            entries = suggest_mapping(list(df.columns), kind, cfg, (saved or {}).get(kind), ov)
            if ov:
                sc = sum(1 for c, src in ov.items() if src in map(str, df.columns))
            else:
                sc = _matched_required(entries)
            hinted = any(a in hint for a in [kind, *cfg["ingestion"]["sheet_aliases"][kind]])
            bonus = sheet_bonus if hinted else 0.0
            scored.append((sc + bonus, sc, label, kind, df, entries))
    found, used = {}, set()
    for _total, sc, label, kind, df, entries in sorted(scored, key=lambda t: -t[0]):
        floor = 1 if (overrides or {}).get(kind) else max(2, (len(REQUIRED[kind]) + 1) // 2)
        if kind in found or label in used or sc < floor:
            continue
        found[kind] = (label, df, entries)
        used.add(label)
    missing = [k for k in KINDS if k not in found]
    if missing:
        raise IngestError(
            "could not find table(s): "
            + ", ".join(missing)
            + ". Expected sales, promotions and products with the "
            "required columns: " + "; ".join(f"{k}: {', '.join(REQUIRED[k])}" for k in missing)
        )
    for kind, (label, df, _entries) in found.items():
        _check_table_shape(label, kind, df)
    tables, info = {}, {}
    for kind, (label, df, entries) in found.items():
        src_to_canon = {e["source_column"]: e["canonical"] for e in entries if e["source_column"]}
        canon_df = df[[c for c in df.columns if str(c) in src_to_canon]].rename(
            columns={c: src_to_canon[str(c)] for c in df.columns if str(c) in src_to_canon}
        )
        tables[kind] = canon_df
        info[kind] = {
            "entries": entries,
            "complete": _complete(entries),
            "source": label,
            "unmapped": [str(c) for c in df.columns if str(c) not in src_to_canon],
        }
    return tables, info


def read_tables(named_files: list[tuple[str, bytes]], cfg: dict) -> dict[str, pd.DataFrame]:
    tables, info = read_tables_with_mapping(named_files, cfg)
    incomplete = [k for k, v in info.items() if not v["complete"]]
    if incomplete:
        raise IngestError("required columns not mapped for: " + ", ".join(incomplete))
    return tables


# --------------------------------------------------------------------------- helpers
def parse_date(v) -> date | None:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if isinstance(v, (datetime, pd.Timestamp)):
        return None if pd.isna(v) else v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _num(v) -> float:
    """Parse a number; anything unparseable or non-finite (inf, -inf, nan) comes back as nan = invalid."""
    try:
        x = float(str(v).strip().replace(",", "").replace("$", ""))
    except (TypeError, ValueError):
        return float("nan")
    return x if math.isfinite(x) else float("nan")


def _is_blank(v) -> bool:
    return v is None or (isinstance(v, float) and v != v) or str(v).strip() == ""


def _loc(**kw) -> str:
    return ";".join(f"{k}={v}" for k, v in kw.items())


WEEKDAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def week_ending_weekday(cfg: dict) -> int:
    """Weekday index (Monday = 0) of ingestion.week_ending_day."""
    name = str(cfg["ingestion"]["week_ending_day"]).strip().lower()
    if name not in WEEKDAY_NAMES:
        raise IngestError(f"ingestion.week_ending_day '{name}' is not a weekday name")
    return WEEKDAY_NAMES.index(name)


def next_week_ending(d: date, weekday: int = 5) -> date:
    return d + timedelta(days=(weekday - d.weekday()) % 7)


def promo_weeks(start: date, end: date, cfg: dict) -> list[date]:
    """Week-ending dates counted as promo weeks.

    A week counts when the event covers >= min_days of its 7 days. Weeks end on ingestion.week_ending_day.
    """
    min_days = cfg["ingestion"]["week_alignment"]["min_days"]
    out, we = [], next_week_ending(start, week_ending_weekday(cfg))
    while we - timedelta(days=6) <= end:
        ws = we - timedelta(days=6)
        overlap = (min(end, we) - max(start, ws)).days + 1
        if overlap >= min_days:
            out.append(we)
        we += timedelta(days=7)
    return out


def _flag(df, i, code):
    cur = df.at[i, "flags"]
    df.at[i, "flags"] = f"{cur},{code}" if cur else code


def _flags_to_lists(df):
    df["flags"] = df["flags"].map(lambda v: [x for x in str(v).split(",") if x])
    return df


def _issue(issues, code, file, locator, message, handling, rows=1):
    severity = "info" if (code == "V6" and handling == "flag_only") else SEVERITY_BY_HANDLING[handling]
    issues.append(
        {
            "code": code,
            "severity": severity,
            "fix": FIX_TEXT[handling],
            "file": file,
            "locator": locator,
            "message": message,
            "handling": handling,
            "rows_affected": rows,
        }
    )


def _runs(weeks: list[date]) -> list[list[date]]:
    runs: list[list[date]] = []
    for w in sorted(weeks):
        if runs and (w - runs[-1][-1]).days == 7:
            runs[-1].append(w)
        else:
            runs.append([w])
    return runs


# --------------------------------------------------------------------------- products
def _clean_products(raw: pd.DataFrame, issues: list[dict]) -> pd.DataFrame:
    df = raw.copy()
    df["source_row"] = np.arange(len(df)) + 2
    df["sku"] = df["sku"].astype(str).str.strip()
    for c in ["product_name", "pack_size"]:
        if c not in df:
            df[c] = None
    if "unit_margin" not in df:
        df["unit_margin"] = np.nan
    df["unit_margin"] = df["unit_margin"].map(
        _num
    )  # optional profit per unit; a valid one makes the margin usable
    df["list_price"] = df["list_price"].map(_num)
    df["unit_cogs"] = df["unit_cogs"].map(_num)
    df["flags"] = [[] for _ in range(len(df))]
    keep, seen = [], set()
    for i, r in df.iterrows():
        if not r["sku"]:
            _issue(
                issues, "V3", "products", _loc(row=r["source_row"]), "product row has no SKU", "exclude_row"
            )
            keep.append(False)
        elif r["sku"] in seen:
            _issue(
                issues,
                "V1",
                "products",
                _loc(sku=r["sku"]),
                "duplicate product row; first occurrence kept",
                "exclude_row",
            )
            keep.append(False)
        elif r["unit_margin"] > 0:
            seen.add(r["sku"])
            keep.append(True)
        elif not (r["list_price"] > 0) or not (r["unit_cogs"] >= 0) or r["unit_cogs"] >= r["list_price"]:
            _issue(
                issues,
                "V12",
                "products",
                _loc(sku=r["sku"]),
                "list_price missing or unit_cogs missing / not below list_price; "
                "margin invalid, ROI will be n/a for this SKU",
                "flag_only",
            )
            seen.add(r["sku"])
            df.at[i, "flags"] = ["V12"]
            keep.append(True)
        else:
            seen.add(r["sku"])
            keep.append(True)
    return df[keep].reset_index(drop=True), len(df)


# --------------------------------------------------------------------------- sales
def _clean_sales(raw: pd.DataFrame, skus: set[str], cfg: dict, issues: list[dict]):
    V = cfg["ingestion"]["validation"]
    wd = week_ending_weekday(cfg)
    df = raw.copy()
    n_in = len(df)
    df["source_row"] = np.arange(n_in) + 2
    df["sku"] = df["sku"].astype(str).str.strip()
    df["retailer"] = df["retailer"].astype(str).str.strip()
    if "acv" not in df:
        df["acv"] = np.nan
    df["_raw_date"] = df["week_ending"]
    df["we"] = df["week_ending"].map(parse_date)
    df["units"] = df["units"].map(_num)
    df["avg_price"] = df["avg_price"].map(_num)
    df["acv"] = df["acv"].map(_num)
    df["flags"] = ""
    keep = np.ones(n_in, dtype=bool)

    def ref(r):
        raw_d = r["_raw_date"]
        shown = (
            raw_d.date().isoformat()
            if isinstance(raw_d, (datetime, pd.Timestamp))
            else (str(raw_d).strip() or "(blank)")
        )
        return shown

    raw_presence: dict = {}
    seen_keys: set = set()
    for i, r in df.iterrows():
        if r["we"] is None:
            _issue(
                issues,
                "V2",
                "sales",
                _loc(sku=r["sku"], retailer=r["retailer"], week_ending=ref(r)),
                "week_ending is blank or not a valid date",
                "exclude_row",
            )
            keep[i] = False
            continue
        if r["we"].weekday() != wd:
            snapped = next_week_ending(r["we"], wd)
            _issue(
                issues,
                "V2",
                "sales",
                _loc(sku=r["sku"], retailer=r["retailer"], week_ending=ref(r)),
                f"date is not a {cfg['ingestion']['week_ending_day']}; snapped to {snapped}",
                "auto_fix_snap_date",
            )
            df.at[i, "we"] = snapped
            _flag(df, i, "V2")
        if r["sku"] not in skus:
            _issue(
                issues,
                "V3",
                "sales",
                _loc(sku=r["sku"], retailer=r["retailer"], week_ending=ref(r)),
                "SKU not in products",
                "exclude_row",
            )
            keep[i] = False
            continue
        key = (r["sku"], r["retailer"], df.at[i, "we"])
        raw_presence.setdefault((r["sku"], r["retailer"]), set()).add(df.at[i, "we"])
        if key in seen_keys:
            _issue(
                issues,
                "V1",
                "sales",
                _loc(sku=r["sku"], retailer=r["retailer"], week_ending=df.at[i, "we"].isoformat()),
                "duplicate sku/retailer/week; first occurrence kept",
                "exclude_row",
            )
            keep[i] = False
            continue
        seen_keys.add(key)
        if not (r["units"] >= 0):
            _issue(
                issues,
                "V4",
                "sales",
                _loc(sku=r["sku"], retailer=r["retailer"], week_ending=df.at[i, "we"].isoformat()),
                "units negative or not a number",
                "exclude_row",
            )
            keep[i] = False

    # V7: gaps measured on rows present in the file (valid date + known sku), before any exclusion
    for (sku, ret), weeks in raw_presence.items():
        lo, hi = min(weeks), max(weeks)
        all_w = [lo + timedelta(days=7 * k) for k in range(((hi - lo).days // 7) + 1)]
        for run in _runs([w for w in all_w if w not in weeks]):
            _issue(
                issues,
                "V7",
                "sales",
                _loc(sku=sku, retailer=ret, week_ending=run[0].isoformat()),
                f"{len(run)} week(s) missing from the series",
                "flag_only",
                rows=0,
            )

    out = df[keep].copy().reset_index(drop=True)
    # V5 price: missing/zero or outlier vs series median -> price nulled, row kept and flagged
    med = out[out["avg_price"] > 0].groupby(["sku", "retailer"])["avg_price"].median()
    for i, r in out.iterrows():
        p = r["avg_price"]
        bad, why = False, ""
        if not (p > 0):
            bad, why = True, "avg_price missing or not positive"
        elif (r["sku"], r["retailer"]) in med.index and p > V["price_outlier_multiple"] * med[
            (r["sku"], r["retailer"])
        ]:
            bad, why = True, "avg_price is an outlier versus the series median"
        if bad:
            _issue(
                issues,
                "V5",
                "sales",
                _loc(sku=r["sku"], retailer=r["retailer"], week_ending=r["we"].isoformat()),
                why + "; price ignored, row kept",
                "flag_null_price",
            )
            out.at[i, "avg_price"] = np.nan
            _flag(out, i, "V5")
    out["flags"] = out["flags"].map(lambda v: [x for x in str(v).split(",") if x])
    return out, n_in


def _flag_stockouts(sales: pd.DataFrame, promos: pd.DataFrame, cfg: dict, issues: list[dict]) -> pd.DataFrame:
    """V6: units collapse versus neighbouring weeks.

    Promo weeks and the post-promo window are skipped (a dip is not a stockout).
    """
    V = cfg["ingestion"]["validation"]
    post = cfg["metrics"]["post_promo_weeks"]
    event_weeks: set = set()
    for _, p in promos.iterrows():
        for we in promo_weeks(p["start"], p["end"], cfg):
            event_weeks.add((p["sku"], p["retailer"], we))
            for k in range(1, post + 1):
                event_weeks.add((p["sku"], p["retailer"], we + timedelta(days=7 * k)))
    out = sales.copy()
    out["flags"] = out["flags"].map(lambda v: ",".join(v))
    for (sku, ret), g in out.groupby(["sku", "retailer"]):
        g = g.sort_values("we")
        vals = [
            np.nan if (sku, ret, w) in event_weeks else u for w, u in zip(g["we"], g["units"], strict=False)
        ]
        s = pd.Series(vals, index=pd.DatetimeIndex(g["we"]))
        full = s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="7D"))
        neigh = full.rolling(V["stockout_rolling_weeks"] + 1, center=True, min_periods=4).median()
        flag = (full < V["stockout_ratio"] * neigh) & (neigh >= V["stockout_min_median_units"])
        weeks = [d.date() for d in full.index[flag.fillna(False).values]]
        for run in _runs(weeks):
            for w in run:
                for j in g.index[g["we"] == w]:
                    _flag(out, j, "V6")
            _issue(
                issues,
                "V6",
                "sales",
                _loc(sku=sku, retailer=ret, week_ending=run[0].isoformat(), weeks=len(run)),
                "units collapse versus neighbouring weeks (possible stockout); "
                "weeks excluded from baseline fit",
                "flag_only",
                rows=len(run),
            )
    return _flags_to_lists(out)


# --------------------------------------------------------------------------- promotions
def _clean_promotions(raw: pd.DataFrame, skus: set[str], sales: pd.DataFrame, cfg: dict, issues: list[dict]):
    V = cfg["ingestion"]["validation"]
    tmap = {re.sub(r"\s+", " ", k.strip().lower()): v for k, v in cfg["ingestion"]["tactic_map"].items()}
    df = raw.copy()
    n_in = len(df)
    df["source_row"] = np.arange(n_in) + 2
    df["event_code"] = df["event_code"].astype(str).str.strip()
    df["sku"] = df["sku"].astype(str).str.strip()
    df["retailer"] = df["retailer"].astype(str).str.strip()
    if "fixed_fee" not in df:
        df["fixed_fee"] = 0.0
    fee_blank = df["fixed_fee"].map(_is_blank)
    df["fixed_fee"] = df["fixed_fee"].map(_num)
    df["_fee_bad"] = ~fee_blank & df["fixed_fee"].isna()  # present but not a finite number -> V10
    df["fixed_fee"] = df["fixed_fee"].fillna(0.0)  # a blank fee means no fee
    df["discount_per_unit"] = df["discount_per_unit"].map(_num)
    for c in ("depth", "trade_spend"):  # optional explicit figures (plan layout); blank = not available
        if c in df:
            df[c] = df[c].map(_num)
    df["tactic_raw"] = df["tactic"].astype(str).str.strip()
    df["start"] = df["start_date"].map(parse_date)
    df["end"] = df["end_date"].map(parse_date)
    df["flags"] = ""
    keep = np.ones(n_in, dtype=bool)
    reg = sales[sales["avg_price"] > 0].groupby(["sku", "retailer"])["avg_price"].median()
    for i, r in df.iterrows():
        code = r["event_code"]
        if r["start"] is None or r["end"] is None:
            _issue(
                issues,
                "V2",
                "promotions",
                _loc(event_code=code),
                "start_date or end_date is blank or not a valid date",
                "exclude_row",
            )
            keep[i] = False
            continue
        if r["end"] < r["start"]:
            _issue(
                issues,
                "V8",
                "promotions",
                _loc(event_code=code),
                "end_date before start_date; dates swapped",
                "auto_fix_swap",
            )
            df.at[i, "start"], df.at[i, "end"] = r["end"], r["start"]
            _flag(df, i, "V8")
        if r["sku"] not in skus:
            _issue(
                issues,
                "V3",
                "promotions",
                _loc(event_code=code, sku=r["sku"]),
                "SKU not in products",
                "exclude_row",
            )
            keep[i] = False
            continue
        key = re.sub(r"\s+", " ", r["tactic_raw"].lower())
        if key in tmap:
            df.at[i, "tactic"] = tmap[key]
        else:
            df.at[i, "tactic"] = "Other"
            _issue(
                issues,
                "V11",
                "promotions",
                _loc(event_code=code),
                f"tactic '{r['tactic_raw']}' is not in the tactic mapping; treated as Other",
                "map_to_other_flag",
            )
            _flag(df, i, "V11")
        d = r["discount_per_unit"]
        ref_price = reg.get((r["sku"], r["retailer"]), np.nan)
        bad_discount = not (d > 0) or (
            ref_price == ref_price and d >= V["max_discount_share_of_price"] * ref_price
        )
        bad_spend = "trade_spend" in df and r["trade_spend"] < 0
        if bad_discount or r["_fee_bad"] or bad_spend:
            why = []
            if bad_discount:
                why.append("discount_per_unit is not positive or is at/above the regular price")
            if r["_fee_bad"]:
                why.append("fixed_fee is not a finite number")
            if bad_spend:
                why.append("trade spend is negative")
            _issue(issues, "V10", "promotions", _loc(event_code=code), "; ".join(why), "exclude_row")
            keep[i] = False
    # V9: overlapping events for the same sku x retailer; keep the earlier start (ties: first in file)
    live = df[keep].copy()
    for (_sku, _ret), g in live.groupby(["sku", "retailer"]):
        g = g.sort_values(["start", "source_row"])
        latest_end = None
        for i, r in g.iterrows():
            if latest_end is not None and r["start"] <= latest_end:
                _issue(
                    issues,
                    "V9",
                    "promotions",
                    _loc(event_code=r["event_code"]),
                    "overlaps an earlier promotion for the same sku and retailer; excluded",
                    "exclude_row",
                )
                keep[i] = False
            else:
                latest_end = r["end"] if latest_end is None else max(latest_end, r["end"])
    return _flags_to_lists(df[keep].drop(columns="_fee_bad").reset_index(drop=True)), n_in


def _flag_unanalysable_events(
    promos: pd.DataFrame, sales: pd.DataFrame, cfg: dict, issues: list[dict]
) -> None:
    """V13: a kept promotion the M2 engine will skip (same conditions as run_engine's `skipped`).

    The row stays loaded (row accounting is unchanged) but it is reported so it is never silently missing from
    the scorecard.
    """
    weeks_by = {key: set(g) for key, g in sales.groupby(["sku", "retailer"])["we"]}
    min_days = cfg["ingestion"]["week_alignment"]["min_days"]
    for r in promos.itertuples():
        pw = promo_weeks(r.start, r.end, cfg)
        have = weeks_by.get((r.sku, r.retailer))
        if not pw:
            why = f"the event covers fewer than {min_days} days of every week, so it has no promo week"
        elif have is None:
            why = "there are no sales rows for this sku at this retailer"
        elif not have & set(pw):
            why = "there are no sales rows in the event's promo weeks"
        else:
            continue
        _issue(
            issues,
            "V13",
            "promotions",
            _loc(event_code=r.event_code, sku=r.sku, retailer=r.retailer),
            f"promotion skipped by the analysis: {why}",
            "skip_event",
        )


# --------------------------------------------------------------------------- entry point
def validate_and_normalize(tables: dict[str, pd.DataFrame], cfg: dict) -> IngestResult:
    issues: list[dict] = []
    products, n_prod = _clean_products(tables["products"], issues)
    skus = set(products["sku"])
    sales, n_sales = _clean_sales(tables["sales"], skus, cfg, issues)
    promos, n_promo = _clean_promotions(tables["promotions"], skus, sales, cfg, issues)
    sales = _flag_stockouts(sales, promos, cfg, issues)
    _flag_unanalysable_events(promos, sales, cfg, issues)
    acc = {
        "products": {"input": n_prod, "loaded": len(products), "excluded": n_prod - len(products)},
        "sales": {"input": n_sales, "loaded": len(sales), "excluded": n_sales - len(sales)},
        "promotions": {"input": n_promo, "loaded": len(promos), "excluded": n_promo - len(promos)},
    }
    for kind, a in acc.items():
        assert a["input"] == a["loaded"] + a["excluded"], f"row accounting broken for {kind}"
        excluded_issues = sum(
            i["rows_affected"] for i in issues if i["file"] == kind and i["handling"] == "exclude_row"
        )
        assert excluded_issues == a["excluded"], (
            f"silent drop in {kind}: {excluded_issues} issue rows vs {a['excluded']} excluded"
        )
    return IngestResult(products=products, sales=sales, promotions=promos, issues=issues, accounting=acc)
