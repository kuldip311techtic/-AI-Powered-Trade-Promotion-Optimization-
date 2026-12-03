"""Hand-check: compare the engine to an Excel workbook whose numbers are LIVE formulas over raw inputs.

eval/hand_check.xlsx (built by eval/build_hand_check.py) holds 5 events. Every derived number in it
(gross, lift, dip, cannibalization, net, trade spend, incremental margin, ROI, verdict, and the fallback
baseline for one event) is an Excel formula over inputs copied from data/test and, for the baseline, from
the engine's baseline_week output (labelled).
`make eval` recalculates the workbook with LibreOffice (headless), reads the formula results, runs the SAME
pipeline the app uses on data/test and compares event by event. A mismatch is reported, never loosened.

What this proves: the arithmetic downstream of the baseline (and the fallback baseline recipe) is right.
The baseline regression itself is validated by S2/S3 against the planted truth, not here.
Truth files are never read by this module.
"""

from __future__ import annotations

import os

os.environ.setdefault(
    "TPO_MODE", "classic"
)  # eval scores the classic engine against the synthetic truths

import math
import shutil
import subprocess
import tempfile
from pathlib import Path

import openpyxl
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
WORKBOOK = ROOT / "eval" / "hand_check.xlsx"
COMPARED = (
    ROOT / "eval" / "hand_check_compared.xlsx"
)  # the workbook as recalculated by make eval, with live engine values
CALC_DIR = (
    ROOT / "eval" / "_calc"
)  # scratch dir inside the project (the snap LibreOffice cannot see /tmp)

# metric key -> (engine key, unit label). The order is the order of the Summary sheet rows.
METRICS = [
    ("baseline_units", "Baseline units (promo weeks)"),
    ("gross", "Gross incremental units"),
    ("lift", "Lift (ratio)"),
    ("dip", "Post-promo dip units"),
    ("cannibalized", "Cannibalized units"),
    ("net", "Net units"),
    ("trade_spend", "Trade spend ($)"),
    ("incremental_margin", "Incremental margin ($)"),
    ("roi", "ROI (ratio)"),
    ("verdict", "Verdict"),
]
ENGINE_KEY = {
    "baseline_units": "baseline_units",
    "gross": "gross_incremental_units",
    "lift": "lift_pct",
    "dip": "post_promo_dip_units",
    "cannibalized": "cannibalized_units",
    "net": "net_units",
    "trade_spend": "trade_spend",
    "incremental_margin": "incremental_margin",
    "roi": "roi",
    "verdict": "verdict",
}
SUMMARY_FIRST_ROW = 6  # Summary sheet layout, shared with the builder
SUMMARY_COLS = {
    "event": 1,
    "metric": 2,
    "workbook": 3,
    "engine": 4,
    "tolerance": 5,
    "diff": 6,
    "status": 7,
    "dataset": 8,
}
FIXTURE_ROW = (
    4  # Summary!B4:E4 = sku, retailer, keep_from, keep_to of the fallback fixture
)
DATASET_MAIN, DATASET_FALLBACK = (
    "data/test",
    "data/test, one series trimmed (fallback fixture)",
)
FIRST_ROW_CELL, LAST_ROW_CELL = (
    "B16",
    "B17",
)  # event sheet layout markers: first / last row of the weeks table


# ----------------------------------------------------------------------------- engine side
def collect(session, run, ds) -> dict:
    """Plain dataframes of what the app pipeline produced and consumed (called inside run_eval's session)."""
    from app.db import tenant as T
    from app.db.models import (
        BaselineWeek,
        CannibalPair,
        EventResult,
        Product,
        PromoEvent,
        SalesWeek,
    )

    def frame(model, **filters):
        rows = T.fetch_all(
            session, model, None, *[getattr(model, k) == v for k, v in filters.items()]
        )
        cols = [c.name for c in model.__table__.columns]
        return pd.DataFrame(
            [{c: getattr(r, c) for c in cols} for r in rows], columns=cols
        )

    return {
        "events": frame(EventResult, run_id=run.id),
        "baseline": frame(BaselineWeek, run_id=run.id),
        "cannibal": frame(CannibalPair, run_id=run.id),
        "products": frame(Product, dataset_id=ds.id),
        "promos": frame(PromoEvent, dataset_id=ds.id),
        "sales": frame(SalesWeek, dataset_id=ds.id),
        "cfg": run.config_snapshot,
    }


def read_split_files(split: str = "test") -> list:
    data_dir = ROOT / "data" / split
    return [
        (f"{n}.csv", (data_dir / f"{n}.csv").read_bytes())
        for n in ("sales", "promotions", "products")
    ]


def trim_series_files(
    files: list, sku: str, retailer: str, keep_from: str, keep_to: str
) -> list:
    """Fixture for the fallback baseline: data/test with ONE sku x retailer series cut to
    [keep_from, keep_to] (so it has < 26 clean weeks).
    Promotions of that series that fall wholly outside the kept range are dropped with it; everything else
    is untouched."""
    import io

    d = dict(files)
    sales = pd.read_csv(io.BytesIO(d["sales.csv"]))
    promos = pd.read_csv(io.BytesIO(d["promotions.csv"]))
    ours = (sales["sku"] == sku) & (sales["retailer"] == retailer)
    out_of_range = (sales["week_ending"] < keep_from) | (sales["week_ending"] > keep_to)
    sales = sales[~(ours & out_of_range)]
    p_ours = (promos["sku"] == sku) & (promos["retailer"] == retailer)
    p_outside = (promos["end_date"] < keep_from) | (promos["start_date"] > keep_to)
    promos = promos[~(p_ours & p_outside)]
    return [
        ("sales.csv", sales.to_csv(index=False).encode()),
        ("promotions.csv", promos.to_csv(index=False).encode()),
        ("products.csv", d["products.csv"]),
    ]


def run_pipeline(split: str = "test", files: list | None = None) -> dict:
    """Run the app pipeline (ingest -> run_analysis) on data/<split> (or the given files) in a throw-away
    database and return collect()."""
    from app.db.session import SessionLocal, init_db, reset_engine
    from app.services import analysis as analysis_svc
    from app.services import ingestion as ingestion_svc
    from app.storage import LocalDiskStorage

    files = files or read_split_files(split)
    with tempfile.TemporaryDirectory() as tmp:
        reset_engine(f"sqlite:///{tmp}/hc.sqlite")
        init_db()
        session = SessionLocal()
        try:
            ds = ingestion_svc.ingest_dataset(
                session,
                files,
                name=f"{split} (hand-check)",
                storage=LocalDiskStorage(Path(tmp) / "storage"),
            )
            run = analysis_svc.run_analysis(
                analysis_svc.create_run(session, ds.id).id, session=session
            )
            return collect(session, run, ds)
        finally:
            session.close()


# ----------------------------------------------------------------------------- calc engine
def find_libreoffice() -> str | None:
    for name in ("soffice", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    return None


def recalculate(src: Path, dst: Path, timeout: int = 240) -> None:
    """Recalculate every formula with LibreOffice headless and write the result to dst.

    Formulas are kept and cached values filled.
    """
    exe = find_libreoffice()
    if exe is None:
        raise RuntimeError(
            "LibreOffice (soffice/libreoffice) not found: it is the calc engine for the hand-check"
        )
    CALC_DIR.mkdir(parents=True, exist_ok=True)
    work = CALC_DIR / "work"
    out = CALC_DIR / "out"
    for d in (work, out):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    tmp_in = work / "in.xlsx"
    shutil.copyfile(src, tmp_in)
    proc = subprocess.run(
        [
            exe,
            "--headless",
            "--calc",
            "--convert-to",
            "xlsx",
            "--outdir",
            str(out),
            str(tmp_in),
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    produced = out / "in.xlsx"
    if proc.returncode != 0 or not produced.exists():
        raise RuntimeError(f"LibreOffice recalculation failed: {proc.stderr[-400:]}")
    shutil.copyfile(produced, dst)
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)


# ----------------------------------------------------------------------------- compare
def _engine_value(ev: pd.Series, metric: str):
    v = ev[ENGINE_KEY[metric]]
    if metric == "verdict":
        return str(v)
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)


def _close(a, b, rel: float, abs_tol: float) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= max(rel * max(abs(a), abs(b)), abs_tol)


def read_event_codes(path: Path) -> list[str]:
    ws = openpyxl.load_workbook(path, data_only=True)["Summary"]
    codes, r = [], SUMMARY_FIRST_ROW
    while ws.cell(r, SUMMARY_COLS["event"]).value:
        c = ws.cell(r, SUMMARY_COLS["event"]).value
        if c not in codes:
            codes.append(c)
        r += 1
    return codes


def read_fixture(workbook: Path = WORKBOOK) -> dict:
    ws = openpyxl.load_workbook(workbook, data_only=True)["Summary"]
    v = [ws.cell(FIXTURE_ROW, c).value for c in (2, 3, 4, 5)]
    fmt = lambda x: x.strftime("%Y-%m-%d") if hasattr(x, "strftime") else str(x)  # noqa: E731
    return {"sku": v[0], "retailer": v[1], "keep_from": fmt(v[2]), "keep_to": fmt(v[3])}


def evaluate(
    collected: dict,
    fallback_collected: dict | None = None,
    workbook: Path = WORKBOOK,
    compared_out: Path = COMPARED,
) -> dict:
    """Write live engine values into a copy of the workbook, recalculate it, compare results to the engine.

    `collected` is the normal data/test run; `fallback_collected` is the run on the fallback fixture
    (read_fixture + trim_series_files)."""
    tol = (collected["cfg"].get("eval") or {}).get("hand_check_tolerance") or {
        "relative": 0.01,
        "absolute": 0.01,
    }
    rel, abs_tol = float(tol["relative"]), float(tol["absolute"])
    out = {
        "workbook": str(workbook.relative_to(ROOT)),
        "tolerance": {"relative": rel, "absolute": abs_tol},
        "calc_engine": "LibreOffice headless",
        "status": "FAIL",
        "events": [],
        "mismatches": [],
        "input_mismatches": [],
    }
    if not workbook.exists():
        out["error"] = f"{workbook} is missing: run python -m eval.build_hand_check"
        return out

    # 1) write the live engine values + tolerances into a copy, then recalculate
    wb = openpyxl.load_workbook(workbook)
    ws = wb["Summary"]
    ws["B3"] = rel
    ws["D3"] = abs_tol
    row_of: dict = {}
    dataset_of: dict = {}

    def pick(
        code,
    ):  # the engine run that produced this event: main, or the fallback fixture run
        c = fallback_collected if dataset_of[code] == DATASET_FALLBACK else collected
        if c is None:
            raise RuntimeError(f"event {code} needs the fallback fixture run")
        return c

    r = SUMMARY_FIRST_ROW
    while ws.cell(r, SUMMARY_COLS["event"]).value:
        code, metric = ws.cell(r, 1).value, ws.cell(r, 2).value
        dataset_of[code] = ws.cell(r, SUMMARY_COLS["dataset"]).value
        row_of[(code, next(k for k, label in METRICS if label == metric))] = r
        r += 1
    events_of = {c: pick(c)["events"].set_index("event_code") for c in dataset_of}
    for (code, key), r in row_of.items():
        if code in events_of[code].index:
            ws.cell(r, SUMMARY_COLS["engine"]).value = _engine_value(
                events_of[code].loc[code], key
            )
    tmp_in = CALC_DIR / "compared_in.xlsx"
    CALC_DIR.mkdir(parents=True, exist_ok=True)
    wb.save(tmp_in)
    try:
        recalculate(tmp_in, compared_out)
    except Exception as e:  # noqa: BLE001 - report, never crash the whole eval
        out["error"] = str(e)
        return out
    finally:
        tmp_in.unlink(missing_ok=True)
    vals = openpyxl.load_workbook(compared_out, data_only=True)

    # 2) the baseline / actual inputs typed into each event sheet must be what the engine used in this run
    for code in dataset_of:
        base = pick(code)["baseline"]
        sh = vals[_sheet_name(vals, code)]
        sku, retailer = sh["B5"].value, sh["B6"].value
        r0, r1 = (
            sh[FIRST_ROW_CELL].value,
            sh[LAST_ROW_CELL].value,
        )  # first / last weeks-table row of the sheet (written by the builder)
        series = base[(base["sku"] == sku) & (base["retailer"] == retailer)].copy()
        series["week_ending"] = pd.to_datetime(series["week_ending"])
        if dataset_of[code] == DATASET_FALLBACK and (
            series.empty or series["method"].iloc[0] != "fallback_median"
        ):
            out["input_mismatches"].append(
                {
                    "event": code,
                    "what": "the fixture series did not use the fallback baseline in this run",
                }
            )
        for r in range(int(r0), int(r1) + 1):
            we = pd.Timestamp(sh.cell(r, 1).value)
            hit = series[series["week_ending"] == we]
            if hit.empty:
                out["input_mismatches"].append(
                    {
                        "event": code,
                        "week": str(we.date()),
                        "what": "week not in engine baseline",
                    }
                )
                continue
            for col, name in ((2, "actual_units"), (4, "baseline_units")):
                if not _close(
                    float(sh.cell(r, col).value), float(hit[name].iloc[0]), 1e-9, 1e-6
                ):
                    out["input_mismatches"].append(
                        {
                            "event": code,
                            "week": str(we.date()),
                            "what": f"{name} differs from this run",
                            "workbook": sh.cell(r, col).value,
                            "engine": float(hit[name].iloc[0]),
                        }
                    )

    # 3) formula results vs live engine values
    sv = vals["Summary"]
    ok_all = True
    for code in dataset_of:
        events = events_of[code]
        present = code in events.index
        rec = {
            "event": code,
            "tactic": events.loc[code, "tactic"] if present else None,
            "dataset": dataset_of[code],
            "baseline_method": None,
            "verdict_engine": events.loc[code, "verdict"] if present else None,
            "metrics": {},
            "pass": True,
        }
        for key, _label in METRICS:
            rr = row_of[(code, key)]
            wv = sv.cell(rr, SUMMARY_COLS["workbook"]).value
            ev = _engine_value(events.loc[code], key) if present else None
            if key == "verdict":
                good = wv == ev
            else:
                wv = (
                    None
                    if wv is None or (isinstance(wv, str) and wv.startswith("#"))
                    else float(wv)
                )
                good = (
                    wv is not None and ev is not None and _close(wv, ev, rel, abs_tol)
                )
            rec["metrics"][key] = {"workbook": wv, "engine": ev, "pass": bool(good)}
            if not good:
                rec["pass"] = False
                out["mismatches"].append(
                    {"event": code, "metric": key, "workbook": wv, "engine": ev}
                )
        b = pick(code)["baseline"]
        sk, rt = (
            vals[_sheet_name(vals, code)]["B5"].value,
            vals[_sheet_name(vals, code)]["B6"].value,
        )
        m = b[(b["sku"] == sk) & (b["retailer"] == rt)]["method"]
        rec["baseline_method"] = None if m.empty else m.iloc[0]
        ok_all &= rec["pass"]
        out["events"].append(rec)
    out["n_events"] = len(out["events"])
    out["n_metrics_checked"] = sum(len(e["metrics"]) for e in out["events"])
    out["n_metrics_passed"] = sum(
        m["pass"] for e in out["events"] for m in e["metrics"].values()
    )
    out["status"] = (
        "PASS" if ok_all and out["events"] and not out["input_mismatches"] else "FAIL"
    )
    return out


def _sheet_name(wb, code: str) -> str:
    return next(n for n in wb.sheetnames if n.endswith(code))


def summary_line(r: dict) -> str:
    if r.get("error"):
        return f"hand_check: FAIL ({r['error']})"
    per = ", ".join(
        f"{e['event']} {e['tactic']} {'ok' if e['pass'] else 'MISMATCH'}"
        for e in r["events"]
    )
    return (
        f"hand_check: {r['status']}  {r['n_metrics_passed']}/{r['n_metrics_checked']} metrics "
        f"across {r['n_events']} events "
        f"(rel tol {r['tolerance']['relative']:.0%}; calc engine: {r['calc_engine']}; "
        f"input mismatches: {len(r['input_mismatches'])})  [{per}]"
    )
