"""Build eval/hand_check.xlsx: 5 events from data/test with LIVE Excel formulas over raw inputs.

    python -m eval.build_hand_check            (make eval rebuilds only if the file is missing)

Inputs typed into the workbook: promotions.csv row, products.csv row, sales.csv weeks (raw), config
thresholds, and, clearly labelled "engine baseline (input)", the engine's baseline per week and the baseline
fit's residual std. Everything derived (promo-week flags, gross, lift, dip, cannibalization, net, trade
spend, margin, ROI, verdict, and for one event the whole fallback baseline) is an Excel formula. Event
selection reads the ENGINE's results only, never data/*/truth/.
"""

from __future__ import annotations

import io
import sys
from datetime import timedelta
from pathlib import Path

import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter as CL

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "backend", ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from app.engine import analysis as engine_analysis  # noqa: E402
from app.engine.ingest import promo_weeks  # noqa: E402
from eval import hand_check as H  # noqa: E402

INPUT = Font(color="0000FF")  # typed raw input (csv / config)
ENGINE_FILL = PatternFill(
    "solid", fgColor="FCE4D6"
)  # engine-produced input (baseline, flags, residual std)
RESULT_FILL = PatternFill("solid", fgColor="E2EFDA")
HEAD = Font(bold=True)
DATE_FMT = "yyyy-mm-dd"
R0 = 21  # first row of the weeks table on every event sheet


# ------------------------------------------------------------ selection (engine results only)
def build_context(
    code: str,
    c: dict,
    raw_sales: pd.DataFrame,
    raw_promos: pd.DataFrame,
    raw_products: pd.DataFrame,
):
    """Everything one event sheet needs.

    None when the event window is not clean enough to be hand-checkable.
    """
    cfg = c["cfg"]
    ev = c["events"][c["events"]["event_code"] == code].iloc[0]
    promo = c["promos"][c["promos"]["event_code"] == code].iloc[0]
    rp = raw_promos[raw_promos["event_code"] == code]
    if rp.empty or ev["roi"] is None or pd.isna(ev["roi"]):
        return None
    rp = rp.iloc[0]
    if (
        str(rp["start_date"]) != str(promo["start_date"])
        or str(rp["end_date"]) != str(promo["end_date"])
        or abs(rp["discount_per_unit"] - promo["discount_per_unit"]) > 1e-9
        or promo["flags"]
    ):
        return None
    pw = [
        pd.Timestamp(d)
        for d in promo_weeks(promo["start_date"], promo["end_date"], cfg)
    ]
    weeks = (
        [pw[0] - timedelta(days=14), pw[0] - timedelta(days=7)]
        + pw
        + [pw[-1] + timedelta(days=7), pw[-1] + timedelta(days=14)]
    )
    base = c["baseline"].copy()
    base["week_ending"] = pd.to_datetime(base["week_ending"])
    rs = raw_sales.copy()
    rs["week_ending"] = pd.to_datetime(rs["week_ending"], errors="coerce")
    rs = rs.dropna(subset=["week_ending"]).drop_duplicates(
        ["sku", "retailer", "week_ending"], keep=False
    )

    def series(sku, retailer):
        b = base[(base["sku"] == sku) & (base["retailer"] == retailer)].set_index(
            "week_ending"
        )
        r = rs[(rs["sku"] == sku) & (rs["retailer"] == retailer)].set_index(
            "week_ending"
        )
        return b, r

    b, r = series(ev["sku"], ev["retailer"])
    for w in weeks:
        if w not in b.index or w not in r.index:
            return None
        if (
            abs(float(b.loc[w, "actual_units"]) - float(r.loc[w, "units"])) > 1e-9
            or b.loc[w, "is_excluded"]
        ):
            return None
        if (
            bool(b.loc[w, "is_promo"]) != (w in pw)
            or float(b.loc[w, "baseline_units"]) <= 0
            or float(b.loc[w, "actual_units"]) <= 0
        ):
            return None
    prod = raw_products.set_index("sku")
    own = [
        {
            "week": w,
            "units": float(r.loc[w, "units"]),
            "price": float(r.loc[w, "avg_price"]),
            "baseline": float(b.loc[w, "baseline_units"]),
        }
        for w in weeks
    ]
    victims = []
    for v in sorted(
        prod.index[
            (prod["subcategory"] == prod.loc[ev["sku"], "subcategory"])
            & (prod.index != ev["sku"])
        ]
    ):
        vb, vr = series(v, ev["retailer"])
        if vb.empty:
            continue
        rows = []
        for w in weeks:
            if (
                w not in vb.index
                or w not in vr.index
                or abs(float(vb.loc[w, "actual_units"]) - float(vr.loc[w, "units"]))
                > 1e-9
            ):
                return None
            elig = int(
                not (
                    vb.loc[w, "is_promo"]
                    or vb.loc[w, "is_post_promo"]
                    or vb.loc[w, "is_excluded"]
                )
            )
            rows.append(
                {
                    "week": w,
                    "units": float(vr.loc[w, "units"]),
                    "baseline": float(vb.loc[w, "baseline_units"]),
                    "elig": elig,
                }
            )
        victims.append(
            {
                "sku": v,
                "list_price": float(prod.loc[v, "list_price"]),
                "unit_cogs": float(prod.loc[v, "unit_cogs"]),
                "std": float(vb["residual_std"].iloc[0]),
                "rows": rows,
            }
        )
    return {
        "code": code,
        "ev": ev,
        "promo_raw": rp,
        "own": own,
        "victims": victims,
        "weeks": weeks,
        "n_promo": len(pw),
        "list_price": float(prod.loc[ev["sku"], "list_price"]),
        "unit_cogs": float(prod.loc[ev["sku"], "unit_cogs"]),
        "std": float(b["residual_std"].iloc[0]),
        "method": str(b["method"].iloc[0]),
        "cfg": cfg,
    }


def select_events(c: dict, raw: dict) -> list[dict]:
    """Deterministic picks: tie-break by event_code.

    Returns [{key, why, ctx}] for BOGO loser, cannibalization, dip, fallback, strong.
    """
    ev = c["events"].copy()
    ev["canni_share"] = ev["cannibalized_units"] / ev["gross_incremental_units"].where(
        ev["gross_incremental_units"] > 0
    )
    ev["dip_share"] = ev["post_promo_dip_units"] / ev["gross_incremental_units"].where(
        ev["gross_incremental_units"] > 0
    )
    ctx_cache: dict = {}

    def ctx(code):
        if code not in ctx_cache:
            ctx_cache[code] = build_context(
                code, c, raw["sales"], raw["promos"], raw["products"]
            )
        return ctx_cache[code]

    taken: list = []

    def first_clean(frame: pd.DataFrame, sort_cols, ascending):
        for code in frame.sort_values(
            sort_cols + ["event_code"], ascending=ascending + [True]
        )["event_code"]:
            if code not in taken and ctx(code) is not None:
                taken.append(code)
                return ctx(code)
        raise RuntimeError("no hand-checkable event for this slot")

    picks = []
    bogo = ev[(ev["tactic"] == "BOGO") & (ev["verdict"] == "Loser")]
    picks.append(
        (
            "bogo_loser",
            "Loser BOGO: the BOGO event with verdict Loser that has the largest trade spend (clean window)",
            first_clean(bogo, ["trade_spend"], [False]),
        )
    )
    cann = ev[(ev["cannibalized_units"] > 0) & ev["canni_share"].notna()]
    picks.append(
        (
            "cannibalization",
            "Cannibalization: largest cannibalized share of gross among events with a clean window "
            "(>= 1 victim)",
            first_clean(cann, ["canni_share"], [False]),
        )
    )
    dip = ev[(ev["post_promo_dip_units"] > 0) & ev["dip_share"].notna()]
    picks.append(
        (
            "dip",
            "Post-promo dip: largest dip as a share of gross among events with a clean window",
            first_clean(dip, ["dip_share"], [False]),
        )
    )
    strong = ev[ev["verdict"] == "Strong"]
    picks.append(
        (
            "strong",
            "Strong: the Strong event with the highest ROI (clean window)",
            first_clean(strong, ["roi"], [False]),
        )
    )
    return [{"key": k, "why": w, "ctx": x} for k, w, x in picks]


def pick_fallback_candidate(c: dict, raw: dict, taken: list[str]) -> dict:
    """An event to turn into the fallback case.

    First TPR event by code with a clean window and >= 14 weeks before / 8 after it in its series.
    """
    ev = c["events"]
    base = c["baseline"].copy()
    base["week_ending"] = pd.to_datetime(base["week_ending"])
    for code in sorted(ev[ev["tactic"] == "TPR"]["event_code"]):
        if code in taken:
            continue
        x = build_context(code, c, raw["sales"], raw["promos"], raw["products"])
        if x is None:
            continue
        s = base[
            (base["sku"] == x["ev"]["sku"]) & (base["retailer"] == x["ev"]["retailer"])
        ]["week_ending"].sort_values()
        first_w, last_w = x["weeks"][2], x["weeks"][-3]
        if (s < first_w).sum() >= 14 and (s > last_w).sum() >= 8:
            return x
    raise RuntimeError("no fallback candidate")


# ----------------------------------------------------------------------------- workbook writing
def put(ws, ref, value, kind=None, fmt=None, bold=False):
    cell = ws[ref]
    cell.value = value
    if kind == "input":
        cell.font = INPUT
    elif kind == "engine":
        cell.font = INPUT
        cell.fill = ENGINE_FILL
    elif kind == "result":
        cell.fill = RESULT_FILL
        cell.font = HEAD
    if bold and kind != "result":
        cell.font = HEAD
    if fmt:
        cell.number_format = fmt
    return cell


def write_event_sheet(
    wb, n: int, x: dict, why: str, fb_sheet: str | None, fb_cols: dict | None
):
    code, ev, cfg = x["code"], x["ev"], x["cfg"]
    name = f"E{n}_{code}"
    ws = wb.create_sheet(name)
    M = cfg["metrics"]
    put(
        ws,
        "A1",
        f"Event {n}: {code}  ({ev['tactic']}, {ev['sku']} at {ev['retailer']})",
        bold=True,
    )
    put(ws, "A2", why)
    put(
        ws,
        "A3",
        "Blue = raw input (csv / config). Orange fill = engine-produced input. Green = result. "
        "Everything else is a formula.",
    )
    rp = x["promo_raw"]
    inputs = [
        ("Event code", code, None),
        ("SKU", ev["sku"], None),
        ("Retailer", ev["retailer"], None),
        ("Tactic", ev["tactic"], None),
        (
            "Promo start_date (promotions.csv)",
            pd.Timestamp(rp["start_date"]).date(),
            DATE_FMT,
        ),
        (
            "Promo end_date (promotions.csv)",
            pd.Timestamp(rp["end_date"]).date(),
            DATE_FMT,
        ),
        ("discount_per_unit (promotions.csv)", float(rp["discount_per_unit"]), "0.00"),
        ("fixed_fee (promotions.csv)", float(rp["fixed_fee"]), "0.00"),
        ("list_price (products.csv)", x["list_price"], "0.00"),
        ("unit_cogs (products.csv)", x["unit_cogs"], "0.00"),
    ]
    for i, (lab, val, fmt) in enumerate(inputs):
        put(ws, f"A{4 + i}", lab)
        put(ws, f"B{4 + i}", val, "input", fmt)
    put(ws, "A14", "Unit margin m = list_price - unit_cogs")
    put(ws, "B14", "=B12-B13", fmt="0.00")
    put(ws, "A16", "Weeks table: first row (layout marker)")
    put(ws, "B16", R0)
    r1 = R0 + len(x["weeks"]) - 1
    put(ws, "A17", "Weeks table: last row (layout marker)")
    put(ws, "B17", r1)
    cfgs = [
        ("noise_band_sigma (config)", M["noise_band_sigma"]),
        ("noise_band_floor_units (config)", M["noise_band_floor_units"]),
        ("dip_sigma (config)", M["dip_sigma"]),
        ("post_promo_weeks (config)", M["post_promo_weeks"]),
        (
            "week_alignment min_days of 7 (config)",
            cfg["ingestion"]["week_alignment"]["min_days"],
        ),
        ("ROI >= this is Strong (config)", M["roi"]["strong"]),
        ("ROI >= this is Profitable (config)", M["roi"]["loser"]),
    ]
    for i, (lab, val) in enumerate(cfgs):
        put(ws, f"D{4 + i}", lab)
        put(ws, f"E{4 + i}", val, "input")
    put(ws, "D11", "Residual std of baseline fit, log scale (engine input)")
    put(ws, "E11", x["std"], "engine")
    put(ws, "D12", "Baseline method (engine)")
    put(ws, "E12", x["method"], "engine")
    put(ws, "D13", "Last promo week-ending (formula)")
    put(ws, "E13", f"=SUMPRODUCT(MAX(G{R0}:G{r1}*A{R0}:A{r1}))", fmt=DATE_FMT)

    heads = [
        "week_ending (sales.csv)",
        "actual units (sales.csv)",
        "avg_price (sales.csv)",
        "engine baseline (input)",
        "baseline used below",
        "days of event in week",
        "promo week? (1/0)",
        "post-promo week? (1/0)",
        "actual - baseline (promo wks)",
        "baseline - actual",
        "dip counted",
        "units in promo weeks",
    ]
    for j, h in enumerate(heads):
        put(ws, f"{CL(j + 1)}{R0 - 1}", h, bold=True)
        ws[f"{CL(j + 1)}{R0 - 1}"].alignment = Alignment(wrap_text=True)
    if fb_sheet:
        put(ws, f"M{R0 - 1}", "formula baseline - engine baseline", bold=True)
    for i, o in enumerate(x["own"]):
        r = R0 + i
        put(ws, f"A{r}", o["week"].date(), "input", DATE_FMT)
        put(ws, f"B{r}", o["units"], "input")
        put(ws, f"C{r}", o["price"], "input", "0.00")
        put(ws, f"D{r}", o["baseline"], "engine", "0.000")
        put(
            ws,
            f"E{r}",
            f"='{fb_sheet}'!{CL(fb_cols[i])}7" if fb_sheet else f"=D{r}",
            fmt="0.000",
        )
        put(ws, f"F{r}", f"=MAX(0,MIN($B$9,A{r})-MAX($B$8,A{r}-6)+1)")
        put(ws, f"G{r}", f"=IF(F{r}>=$E$8,1,0)")
        put(ws, f"H{r}", f"=IF(AND(G{r}=0,A{r}>$E$13,A{r}<=$E$13+7*$E$7),1,0)")
        put(ws, f"I{r}", f"=G{r}*(B{r}-E{r})", fmt="0.000")
        put(ws, f"J{r}", f"=E{r}-B{r}", fmt="0.000")
        put(
            ws,
            f"K{r}",
            f"=IF(H{r}=1,IF(J{r}>MAX($E$6*$E$11*E{r},$E$5),J{r},0),0)",
            fmt="0.000",
        )
        put(ws, f"L{r}", f"=G{r}*B{r}")
        if fb_sheet:
            put(ws, f"M{r}", f"=E{r}-D{r}", fmt="0.0000")

    # victim blocks
    nw = len(x["weeks"])
    h = r1 + 4
    put(ws, "J4", "Victim SKU (same subcategory + retailer)", bold=True)
    put(ws, "K4", "Cannibalized units", bold=True)
    put(ws, "L4", "Victim unit margin", bold=True)
    put(ws, "M4", "Units x margin", bold=True)
    for vi, v in enumerate(x["victims"]):
        put(ws, f"A{h}", f"Victim {vi + 1}", bold=True)
        put(ws, f"B{h}", v["sku"], "input")
        put(ws, f"C{h}", "list_price")
        put(ws, f"D{h}", v["list_price"], "input", "0.00")
        put(ws, f"E{h}", "unit_cogs")
        put(ws, f"F{h}", v["unit_cogs"], "input", "0.00")
        put(ws, f"G{h}", "unit margin")
        put(ws, f"H{h}", f"=D{h}-F{h}", fmt="0.00")
        put(ws, f"I{h}", "residual std (engine, log)")
        put(ws, f"J{h}", v["std"], "engine")
        for j, t in enumerate(
            [
                "week_ending",
                "actual units (sales.csv)",
                "engine baseline (input)",
                "victim not on promo / post-promo / V6? (engine flag input)",
                "baseline - actual",
                "noise band = max(sigma x std x baseline, floor)",
                "cannibalized units counted",
            ]
        ):
            put(ws, f"{CL(j + 1)}{h + 1}", t, bold=True)
            ws[f"{CL(j + 1)}{h + 1}"].alignment = Alignment(wrap_text=True)
        for i, o in enumerate(v["rows"]):
            r, own_r = h + 2 + i, R0 + i
            put(ws, f"A{r}", f"=A{own_r}", fmt=DATE_FMT)
            put(ws, f"B{r}", o["units"], "input")
            put(ws, f"C{r}", o["baseline"], "engine", "0.000")
            put(ws, f"D{r}", o["elig"], "engine")
            put(ws, f"E{r}", f"=C{r}-B{r}", fmt="0.000")
            put(ws, f"F{r}", f"=MAX($E$4*$J${h}*C{r},$E$5)", fmt="0.000")
            put(
                ws,
                f"G{r}",
                f"=IF(AND($G{own_r}=1,D{r}=1,E{r}>F{r}),E{r},0)",
                fmt="0.000",
            )
        tot = h + 2 + nw
        put(ws, f"A{tot}", "Cannibalized units from this victim", bold=True)
        put(ws, f"G{tot}", f"=SUM(G{h + 2}:G{h + 1 + nw})", fmt="0.000")
        put(ws, f"J{5 + vi}", f"=B{h}")
        put(ws, f"K{5 + vi}", f"=G{tot}", fmt="0.000")
        put(ws, f"L{5 + vi}", f"=H{h}", fmt="0.00")
        put(ws, f"M{5 + vi}", f"=K{5 + vi}*L{5 + vi}", fmt="0.00")
        h += nw + 5
    vlast = 4 + max(len(x["victims"]), 1)

    rng = lambda col: f"{col}{R0}:{col}{r1}"  # noqa: E731
    put(ws, "G4", "RESULTS (all formulas)", bold=True)
    res = [
        (
            "Baseline units (promo weeks)",
            f"=SUMPRODUCT({rng('G')},{rng('E')})",
            "0.000",
        ),
        ("Actual units (promo weeks)", f"=SUM({rng('L')})", "0.000"),
        (
            "Gross incremental units = sum(actual - baseline), promo weeks",
            f"=SUM({rng('I')})",
            "0.000",
        ),
        ("Lift = gross / baseline", "=H7/H5", "0.0000"),
        (
            f"Post-promo dip units ({M['dip_sigma']} sigma rule)",
            f"=SUM({rng('K')})",
            "0.000",
        ),
        ("Cannibalized units (sum of victims)", f"=SUM(K5:K{vlast})", "0.000"),
        ("Net units = gross - cannibalized - dip", "=H7-H10-H9", "0.000"),
        (
            "Trade spend = discount x ALL promo-week units + fixed fee",
            "=B10*H6+B11",
            "0.00",
        ),
        (
            "Incremental margin = gross x m - cannibalized x m(victim) - dip x m",
            f"=H7*B14-SUM(M5:M{vlast})-H9*B14",
            "0.00",
        ),
        (
            "ROI = (incremental margin - trade spend) / trade spend",
            "=(H13-H12)/H12",
            "0.0000",
        ),
        ("Verdict", '=IF(H14>=E9,"Strong",IF(H14>=E10,"Profitable","Loser"))', None),
    ]
    for i, (lab, f, fmt) in enumerate(res):
        put(ws, f"G{5 + i}", lab)
        put(ws, f"H{5 + i}", f, "result", fmt)
    for col, wd in zip(
        "ABCDEFGHIJKLM",
        (34, 16, 14, 16, 16, 14, 40, 16, 16, 20, 14, 16, 18),
        strict=False,
    ):
        ws.column_dimensions[col].width = wd
    return name


def write_fallback_sheet(
    wb,
    n: int,
    x: dict,
    event_sheet: str,
    series: pd.DataFrame,
    si: list,
    raw_units: dict,
    cfg: dict,
):
    """Full-series fallback baseline, as formulas.

    Median of the nearest 8 clean de-seasonalised weeks x seasonal index.
    """
    name = f"E{n}_fallback_calc"
    ws = wb.create_sheet(name)
    put(
        ws,
        "A1",
        f"Fallback baseline for {x['ev']['sku']} at {x['ev']['retailer']} "
        f"(series has {int(series['n_clean_weeks'].iloc[0])} clean weeks, < 26)",
        bold=True,
    )
    put(
        ws,
        "A2",
        "baseline(week) = MEDIAN(de-seasonalised units of the nearest k clean weeks) x seasonal index(week). "
        "Nearest = smallest |days apart|, ties -> earlier week.",
    )
    put(ws, "A3", "fallback_nearest_weeks k (config)")
    put(ws, "B3", cfg["baseline"]["fallback_nearest_weeks"], "input")
    f0, f1 = 9, 9 + len(series) - 1
    for j, h in enumerate(
        [
            "week_ending",
            "actual units (sales.csv)",
            "on promo, any event (engine flag input)",
            "post-promo 2 weeks (engine flag input)",
            "V6 stockout flag (sales flags)",
            "clean week? (1/0)",
            "ISO week-of-year (cap 52)",
            "subcategory seasonal index (engine input)",
            "de-seasonalised units",
            "days since first week",
        ]
    ):
        put(ws, f"{CL(j + 1)}{f0 - 1}", h, bold=True)
        ws[f"{CL(j + 1)}{f0 - 1}"].alignment = Alignment(wrap_text=True)
    for i, (row, s_idx) in enumerate(zip(series.itertuples(), si, strict=False)):
        r = f0 + i
        put(ws, f"A{r}", row.week_ending.date(), "input", DATE_FMT)
        put(ws, f"B{r}", raw_units[row.week_ending], "input")
        put(ws, f"C{r}", int(row.is_promo), "engine")
        put(ws, f"D{r}", int(row.is_post_promo), "engine")
        put(ws, f"E{r}", int(row.is_excluded), "engine")
        put(ws, f"F{r}", f"=IF(AND(C{r}=0,D{r}=0,E{r}=0),1,0)")
        put(ws, f"G{r}", f"=MIN(52,WEEKNUM(A{r},21))")
        put(ws, f"H{r}", float(s_idx), "engine", "0.0000")
        put(ws, f"I{r}", f'=IF(F{r}=1,B{r}/H{r},"")', fmt="0.000")
        put(ws, f"J{r}", f"=A{r}-$A${f0}")
    labels = [
        "Target week (event sheet)",
        "days since first week",
        "seasonal index at target week",
        "MEDIAN of nearest k de-seasonalised clean weeks",
        "FALLBACK BASELINE = median x seasonal index",
        "distance (with stable tie-break) | selected value",
    ]
    for i, lab in enumerate(labels):
        put(ws, f"L{3 + i}", lab, bold=True)
    cols: dict = {}
    for t in range(len(x["weeks"])):
        dc, sc = 13 + 2 * t, 14 + 2 * t
        cols[t] = dc
        D, S = CL(dc), CL(sc)
        put(ws, f"{D}3", f"='{event_sheet}'!A{R0 + t}", fmt=DATE_FMT)
        put(ws, f"{D}4", f"={D}3-$A${f0}")
        put(
            ws,
            f"{D}5",
            f"=INDEX($H${f0}:$H${f1},MATCH({D}3,$A${f0}:$A${f1},0))",
            fmt="0.0000",
        )
        put(ws, f"{D}6", f"=MEDIAN({S}{f0}:{S}{f1})", fmt="0.000")
        put(ws, f"{D}7", f"={D}6*{D}5", "result", "0.000")
        put(ws, f"{D}8", "distance", bold=True)
        put(ws, f"{S}8", "selected", bold=True)
        for i in range(len(series)):
            r = f0 + i
            put(
                ws,
                f"{D}{r}",
                f'=IF($F{r}=1,ABS($J{r}-{D}$4)+ROW()*0.000000001,"")',
                fmt="0.000000000",
            )
            put(
                ws,
                f"{S}{r}",
                f'=IF({D}{r}="","",IF({D}{r}<=SMALL({D}${f0}:{D}${f1},$B$3),$I{r},""))',
                fmt="0.000",
            )
    for col, wd in (
        ("A", 14),
        ("B", 12),
        ("C", 16),
        ("D", 16),
        ("E", 14),
        ("F", 10),
        ("G", 12),
        ("H", 16),
        ("I", 14),
        ("J", 12),
        ("L", 44),
    ):
        ws.column_dimensions[col].width = wd
    return name, cols


def build():
    raw = {
        "sales": pd.read_csv(ROOT / "data/test/sales.csv"),
        "promos": pd.read_csv(ROOT / "data/test/promotions.csv"),
        "products": pd.read_csv(ROOT / "data/test/products.csv"),
    }
    main = H.run_pipeline("test")
    picks = select_events(main, raw)
    taken = [p["ctx"]["code"] for p in picks]

    # fallback case: data/test is all regression (every series has >= 26 clean weeks), so one series is
    # trimmed (a derived fixture)
    fbx = pick_fallback_candidate(main, raw, taken)
    sku, ret = fbx["ev"]["sku"], fbx["ev"]["retailer"]
    series_all = main["baseline"][
        (main["baseline"]["sku"] == sku) & (main["baseline"]["retailer"] == ret)
    ].copy()
    series_all["week_ending"] = pd.to_datetime(series_all["week_ending"])
    first_w, last_w = fbx["weeks"][2], fbx["weeks"][-3]
    keep_from = (first_w - timedelta(days=7 * 12)).strftime("%Y-%m-%d")
    keep_to = (last_w + timedelta(days=7 * 6)).strftime("%Y-%m-%d")
    files = H.trim_series_files(
        H.read_split_files("test"), sku, ret, keep_from, keep_to
    )

    captured: dict = {}
    orig = engine_analysis._fit_fallback

    def spy(
        s, clean, si_sub, cfg
    ):  # records the seasonal index the engine used for the series
        captured[(s["sku"].iloc[0], s["retailer"].iloc[0])] = [
            float(si_sub.get(int(w), 1.0)) if si_sub else 1.0
            for w in engine_analysis._woy(s["we"])
        ]
        return orig(s, clean, si_sub, cfg)

    engine_analysis._fit_fallback = spy
    try:
        fb_collected = H.run_pipeline("test", files=files)
    finally:
        engine_analysis._fit_fallback = orig
    fb_raw = {
        "sales": pd.read_csv(io.BytesIO(dict(files)["sales.csv"])),
        "promos": pd.read_csv(io.BytesIO(dict(files)["promotions.csv"])),
        "products": raw["products"],
    }
    fbx = build_context(
        fbx["code"], fb_collected, fb_raw["sales"], fb_raw["promos"], fb_raw["products"]
    )
    if fbx is None or fbx["method"] != "fallback_median":
        raise RuntimeError(
            f"fallback fixture did not produce a clean fallback_median case: {fbx and fbx['method']}"
        )
    fb_series = fb_collected["baseline"][
        (fb_collected["baseline"]["sku"] == sku)
        & (fb_collected["baseline"]["retailer"] == ret)
    ].copy()
    fb_series["week_ending"] = pd.to_datetime(fb_series["week_ending"])
    fb_series = fb_series.sort_values("week_ending")
    raw_units = {
        pd.Timestamp(r.week_ending): float(r.units)
        for r in fb_raw["sales"][
            (fb_raw["sales"]["sku"] == sku) & (fb_raw["sales"]["retailer"] == ret)
        ]
        .assign(week_ending=lambda d: pd.to_datetime(d["week_ending"], errors="coerce"))
        .itertuples()
    }
    si = captured[(sku, ret)]
    if len(si) != len(fb_series):
        raise RuntimeError("seasonal index capture does not match the series")

    cfg = main["cfg"]
    wb = openpyxl.Workbook()
    readme, summary = wb.active, wb.create_sheet("Summary")
    readme.title = "README"
    order = [
        ("E1", picks[0]),
        ("E2", picks[1]),
        ("E3", picks[2]),
        (
            "E4",
            {
                "key": "fallback",
                "ctx": fbx,
                "why": (
                    f"Fallback baseline: data/test has no series with < 26 clean weeks, so {sku} at {ret} "
                    f"is trimmed to {keep_from}..{keep_to} (a fixture derived from data/test). "
                    "The event is the first TPR event by code with a clean window and enough history. "
                    "The baseline is recomputed here with formulas "
                    "(median of nearest 8 clean weeks x seasonal index)."
                ),
            },
        ),
        ("E5", picks[3]),
    ]
    sheets = []
    for tag, p in order:
        n = int(tag[1])
        if p["key"] == "fallback":
            # event sheet first (the calc sheet links back to its week column), fallback sheet second,
            # then relink
            name = f"E{n}_{p['ctx']['code']}"
            fb_name, cols = (
                f"E{n}_fallback_calc",
                {t: 13 + 2 * t for t in range(len(p["ctx"]["weeks"]))},
            )
            write_event_sheet(wb, n, p["ctx"], p["why"], fb_name, cols)
            write_fallback_sheet(wb, n, p["ctx"], name, fb_series, si, raw_units, cfg)
        else:
            name = write_event_sheet(wb, n, p["ctx"], p["why"], None, None)
        sheets.append((n, name, p))

    # ---- Summary sheet
    put(
        summary,
        "A1",
        "Hand-check summary: Excel formulas (column C) vs the engine (column D)",
        bold=True,
    )
    put(
        summary,
        "A2",
        "Column D is overwritten with the live engine values every time `make eval` runs; "
        "the values here are from the build run. "
        "Tolerances come from config eval.hand_check_tolerance.",
    )
    put(summary, "A3", "Tolerance: relative")
    put(summary, "B3", cfg["eval"]["hand_check_tolerance"]["relative"], "input")
    put(summary, "C3", "absolute")
    put(summary, "D3", cfg["eval"]["hand_check_tolerance"]["absolute"], "input")
    put(summary, "A4", "Fallback fixture (sku, retailer, keep from, keep to)")
    put(summary, "B4", sku, "input")
    put(summary, "C4", ret, "input")
    put(summary, "D4", pd.Timestamp(keep_from).date(), "input", DATE_FMT)
    put(summary, "E4", pd.Timestamp(keep_to).date(), "input", DATE_FMT)
    for j, h in enumerate(
        [
            "event",
            "metric",
            "workbook (formula)",
            "engine",
            "tolerance",
            "difference",
            "status",
            "dataset",
        ]
    ):
        put(summary, f"{CL(j + 1)}5", h, bold=True)
    cellref = {
        "baseline_units": "H5",
        "gross": "H7",
        "lift": "H8",
        "dip": "H9",
        "cannibalized": "H10",
        "net": "H11",
        "trade_spend": "H12",
        "incremental_margin": "H13",
        "roi": "H14",
        "verdict": "H15",
    }
    r = H.SUMMARY_FIRST_ROW
    for _n, name, p in sheets:
        code = p["ctx"]["code"]
        ds = H.DATASET_FALLBACK if p["key"] == "fallback" else H.DATASET_MAIN
        src = fb_collected if p["key"] == "fallback" else main
        evrow = src["events"][src["events"]["event_code"] == code].iloc[0]
        for key, label in H.METRICS:
            put(summary, f"A{r}", code)
            put(summary, f"B{r}", label)
            put(
                summary,
                f"C{r}",
                f"='{name}'!{cellref[key]}",
                fmt=None if key == "verdict" else "0.0000",
            )
            put(summary, f"D{r}", H._engine_value(evrow, key), "engine")
            if key == "verdict":
                put(summary, f"G{r}", f'=IF(C{r}=D{r},"PASS","FAIL")')
            else:
                put(
                    summary,
                    f"E{r}",
                    f"=MAX($B$3*MAX(ABS(C{r}),ABS(D{r})),$D$3)",
                    fmt="0.0000",
                )
                put(summary, f"F{r}", f"=C{r}-D{r}", fmt="0.0000")
                put(summary, f"G{r}", f'=IF(ABS(F{r})<=E{r},"PASS","FAIL")')
            put(summary, f"H{r}", ds)
            r += 1
    for col, wd in zip("ABCDEFGH", (14, 34, 20, 16, 12, 12, 10, 50), strict=False):
        summary.column_dimensions[col].width = wd

    # ---- README
    lines = [
        ("Hand-check workbook (SYNTHETIC data/test)", True),
        (
            "Purpose: an independent re-computation, in plain Excel formulas, of 5 events from raw inputs. "
            "`make eval` recalculates this file and compares it to the engine.",
            False,
        ),
        ("", False),
        ("What it proves", True),
        (
            "The arithmetic downstream of the baseline: promo-week alignment, gross, lift, post-promo dip, "
            "cannibalization, net, trade spend, incremental margin, ROI, verdict. "
            "For event 4 it also proves the fallback baseline recipe.",
            False,
        ),
        ("What it does NOT prove", True),
        (
            "The baseline regression itself. The baseline per week is copied from the engine "
            "(orange cells, 'engine baseline (input)'), so a wrong regression would not show up here. "
            "S2/S3 test it against the planted truth.",
            False,
        ),
        ("", False),
        ("Colour code", True),
        (
            "Blue text: raw input copied from data/test/*.csv or config/default.yaml. "
            "Orange fill: input produced by the engine (baseline, residual std, flags, seasonal index). "
            "Green: result. Everything else: a formula.",
            False,
        ),
        ("", False),
        (
            "Events and why they were picked "
            "(deterministic, from the engine's results; truth files are not read)",
            True,
        ),
    ]
    for _n, name, p in sheets:
        c = p["ctx"]
        lines.append(
            (
                f"{name}: {c['ev']['tactic']} {c['ev']['sku']} at {c['ev']['retailer']}. {p['why']}",
                False,
            )
        )
    lines += [
        ("", False),
        ("Fallback fixture", True),
        (
            "data/test has no series with < 26 clean weeks (all 72 use the regression), "
            "so the fallback path is not exercised by the normal run. "
            "Event 4 therefore uses a fixture derived from data/test: "
            f"series {sku} at {ret} is cut to {keep_from}..{keep_to} "
            "(promotions of that series wholly outside the range are dropped). "
            "`make eval` rebuilds the fixture from Summary!B4:E4, runs the app pipeline on it "
            "and compares event 4 against that run.",
            False,
        ),
        ("", False),
        ("How make eval uses this file", True),
        (
            "1) writes the live engine values into Summary column D of a copy, "
            "2) recalculates the copy with LibreOffice headless, "
            "3) checks that the baseline / actual inputs equal what the engine used in this run, "
            "4) compares every metric of every event within the tolerance "
            "(config eval.hand_check_tolerance, default relative 1%). "
            "The recalculated copy is saved as eval/hand_check_compared.xlsx. "
            "A mismatch fails the check and is reported, never loosened.",
            False,
        ),
        (
            "Rebuild: python -m eval.build_hand_check "
            "(only needed when the engine's baseline changes or the picks should change).",
            False,
        ),
    ]
    for i, (t, b) in enumerate(lines):
        put(readme, f"A{i + 1}", t, bold=b)
        readme[f"A{i + 1}"].alignment = Alignment(wrap_text=True, vertical="top")
    readme.column_dimensions["A"].width = 140

    raw_out = H.CALC_DIR / "hand_check_raw.xlsx"
    H.CALC_DIR.mkdir(parents=True, exist_ok=True)
    wb.save(raw_out)
    H.recalculate(
        raw_out, H.WORKBOOK
    )  # commit the recalculated file so viewers see cached values
    raw_out.unlink(missing_ok=True)
    return [p["ctx"]["code"] for _n, _name, p in sheets]


if __name__ == "__main__":
    codes = build()
    print("wrote eval/hand_check.xlsx with events", codes)
