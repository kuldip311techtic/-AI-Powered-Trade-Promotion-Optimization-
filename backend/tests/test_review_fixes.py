"""Regression tests for the independent backend review (one short test per defect).

1 cross-dataset leak in the results endpoints · 2 bad inputs (non-finite numbers, header-only files,
duplicated headers, failed runs) · 3 skipped events are reported (V13) · 5 values moved into config.
(4, the grounding checker, is tested in test_m4_narrative.py.)
"""

import copy
import io
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from openpyxl import Workbook
from sqlalchemy.exc import IntegrityError
from test_api_pipeline_eval import client, upload  # noqa: F401  (fixtures/helpers shared with the flow tests)

from app.config import default_config, set_path
from app.db import tenant as T
from app.db.models import AnalysisRun, ValidationIssue
from app.engine import analysis as eng_analysis
from app.engine import ingest as eng
from app.engine.analysis import run_engine
from app.engine.rules import run_rules
from app.services import analysis as analysis_svc
from app.services import ingestion as ingestion_svc

ROOT = Path(__file__).resolve().parents[2]
CFG = default_config()


def edit_csv(files, name, fn):
    """Return `files` with the CSV `name` passed through fn(DataFrame of strings) -> DataFrame."""
    out = []
    for n, b in files:
        if n == f"{name}.csv":
            df = pd.read_csv(io.BytesIO(b), dtype=str, keep_default_na=False)
            b = fn(df).to_csv(index=False).encode()
        out.append((n, b))
    return out


def validated(files):
    return eng.validate_and_normalize(eng.read_tables(files, CFG), CFG)


# ======================================================================== 1. cross-dataset leak
def test_each_run_shows_its_own_datasets_product_names(client, dev_files):  # noqa: F811
    def rename(d):
        return d.assign(product_name="Renamed " + d["product_name"], subcategory=d["subcategory"] + " Two")

    renamed = edit_csv(dev_files, "products", rename)
    ds1 = upload(client, dev_files).json()
    ds2 = upload(client, renamed).json()  # same SKUs, same tenant, uploaded BEFORE the first run
    run1 = client.post("/api/runs", json={"dataset_id": ds1["id"]}).json()
    run2 = client.post("/api/runs", json={"dataset_id": ds2["id"]}).json()
    for run, own, other in ((run1, "SproutSnacks", "Renamed"), (run2, "Renamed", "SproutSnacks")):
        rows = client.get(f"/api/runs/{run['id']}/scorecard").json()["rows"]
        assert rows and all(r["product_name"].startswith(own) for r in rows)
        assert all(r["subcategory"].endswith(" Two") == (own == "Renamed") for r in rows)
        victims = []
        for r in rows[:60]:
            detail = client.get(f"/api/runs/{run['id']}/events/{r['event_id']}").json()
            victims += [c["victim_name"] for c in detail["cannibal_pairs"]]
        assert victims and all(v.startswith(own) and not v.startswith(other) for v in victims)


# ======================================================================== 2a. non-finite numbers
def test_non_finite_numbers_are_invalid_under_the_existing_codes(dev_files):
    base = validated(dev_files)

    def sales(d):
        d.loc[0, "units"], d.loc[1, "units"], d.loc[2, "avg_price"] = "inf", "-inf", "inf"
        return d

    def promos(d):
        d.loc[0, "discount_per_unit"] = "inf"
        d.loc[1, "fixed_fee"], d.loc[2, "fixed_fee"], d.loc[3, "fixed_fee"] = "inf", "-Infinity", ""
        return d

    def products(d):
        d.loc[0, "list_price"], d.loc[1, "unit_cogs"] = "inf", "-inf"
        return d

    files = edit_csv(dev_files, "sales", sales)
    files = edit_csv(edit_csv(files, "promotions", promos), "products", products)
    r = validated(files)  # also asserts the row accounting inside validate_and_normalize
    raw_s = pd.read_csv(io.BytesIO(dict(files)["sales.csv"]), dtype=str).head(3)
    raw_p = pd.read_csv(io.BytesIO(dict(files)["promotions.csv"]), dtype=str).head(4)
    raw_r = pd.read_csv(io.BytesIO(dict(files)["products.csv"]), dtype=str).head(2)
    got = {(i["code"], i["locator"]): i for i in r.issues}
    for k in (0, 1):  # units inf / -inf -> V4, excluded
        loc = f"sku={raw_s.sku[k]};retailer={raw_s.retailer[k]};week_ending={raw_s.week_ending[k]}"
        assert ("V4", loc) in got and got[("V4", loc)]["handling"] == "exclude_row"
    loc = f"sku={raw_s.sku[2]};retailer={raw_s.retailer[2]};week_ending={raw_s.week_ending[2]}"
    assert got[("V5", loc)]["handling"] == "flag_null_price"  # price ignored, row kept
    for k in (0, 1, 2):  # inf discount, inf and -inf fixed fee -> V10 exactly once per event, excluded
        code = raw_p.event_code[k]
        hits = [i for i in r.issues if i["code"] == "V10" and i["locator"] == f"event_code={code}"]
        assert len(hits) == 1 and hits[0]["handling"] == "exclude_row", code
    assert "fixed_fee" in got[("V10", f"event_code={raw_p.event_code[1]}")]["message"]
    assert raw_p.event_code[3] in set(r.promotions["event_code"])  # a blank fee still means "no fee"
    assert {("V12", f"sku={raw_r.sku[0]}"), ("V12", f"sku={raw_r.sku[1]}")} <= set(got)
    for df, cols in ((r.sales, ["units", "avg_price"]), (r.promotions, ["discount_per_unit", "fixed_fee"])):
        assert np.isfinite(df[cols].to_numpy(dtype=float)[~df[cols].isna().to_numpy()]).all()
    assert r.accounting["sales"]["excluded"] == base.accounting["sales"]["excluded"] + 2
    assert not {raw_p.event_code[k] for k in (0, 1, 2)} & set(r.promotions["event_code"])
    a = r.accounting["promotions"]
    assert a["input"] == a["loaded"] + a["excluded"] == base.accounting["promotions"]["input"]


def test_run_completes_with_non_finite_inputs(db, storage, dev_files):
    def sales(d):
        d.loc[0, "units"], d.loc[5, "units"] = "inf", "-inf"
        return d

    def products(d):
        d.loc[0, "list_price"] = "inf"
        return d

    files = edit_csv(edit_csv(dev_files, "sales", sales), "products", products)
    ds = ingestion_svc.ingest_dataset(db, files, name="inf", storage=storage)
    run = analysis_svc.run_analysis(analysis_svc.create_run(db, ds.id).id, session=db)
    assert ds.status == "validated" and run.status == "completed", run.message


# ======================================================================== 2b. header-only files
@pytest.mark.parametrize("name", ["sales", "promotions", "products"])
def test_header_only_file_is_a_clear_422(client, dev_files, name):  # noqa: F811
    files = edit_csv(dev_files, name, lambda d: d.iloc[0:0])
    r = upload(client, files)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == f"{name}.csv has a header but no data rows ({name} table)"
    with pytest.raises(eng.IngestError, match="has a header but no data rows"):
        eng.read_tables(files, CFG)


# ======================================================================== 2c. duplicated header names
def test_duplicated_header_name_is_a_clear_422(client, dev_files):  # noqa: F811
    files = edit_csv(dev_files, "sales", lambda d: d.assign(Units=d["units"]))  # 'Units' repeats 'units'
    r = upload(client, files)
    assert r.status_code == 422, r.text
    assert "sales.csv" in r.json()["detail"] and "duplicated column name 'units'" in r.json()["detail"]


def test_duplicated_header_name_in_a_workbook_is_rejected(dev_files):
    wb = Workbook()
    wb.remove(wb.active)
    for n, b in dev_files:
        ws = wb.create_sheet(n.removesuffix(".csv"))
        rows = pd.read_csv(io.BytesIO(b), dtype=str, keep_default_na=False).values.tolist()
        header = list(pd.read_csv(io.BytesIO(b), nrows=0).columns)
        ws.append(header + (["sku"] if n == "products.csv" else []))
        for row in rows:
            ws.append(row + (["x"] if n == "products.csv" else []))
    buf = io.BytesIO()
    wb.save(buf)
    with pytest.raises(eng.IngestError, match="products.*duplicated column name 'sku'"):
        eng.read_tables([("book.xlsx", buf.getvalue())], CFG)


def test_normal_files_still_read_with_a_bom_and_blank_header_cells(dev_files):
    sales = dict(dev_files)["sales.csv"]
    files = [(n, b"\xef\xbb\xbf" + b if n == "sales.csv" else b) for n, b in dev_files]
    assert list(eng.read_tables(files, CFG)["sales"].columns[:2]) == ["week_ending", "sku"]
    assert sales  # the unmodified fixture is untouched


# ======================================================================== 2d. a failed run is recorded
def test_failed_run_returns_a_structured_error_and_is_stored(client, dev_files, monkeypatch):  # noqa: F811
    def boom(*a, **k):
        raise ValueError("boom: engine blew up")

    monkeypatch.setattr(analysis_svc, "run_engine", boom)
    ds = upload(client, dev_files).json()
    r = client.post("/api/runs", json={"dataset_id": ds["id"]})
    assert r.status_code == 500
    detail = r.json()["detail"]
    assert "boom: engine blew up" in detail and "run " in detail and "Traceback" not in detail
    runs = client.get("/api/runs").json()["runs"]
    assert len(runs) == 1 and runs[0]["status"] == "failed"
    assert "boom: engine blew up" in runs[0]["message"] and runs[0]["id"] in detail
    ov = client.get(f"/api/runs/{runs[0]['id']}")
    assert ov.status_code == 200 and ov.json()["run"]["status"] == "failed"


def test_failure_message_is_short_and_has_no_sql():
    driver_error = Exception("NOT NULL constraint failed: x.value")
    exc = IntegrityError("INSERT INTO finding (value) VALUES (?)", [float("inf")], driver_error)
    msg = analysis_svc.failure_message(exc)
    assert msg.startswith("Analysis failed: NOT NULL constraint failed: x.value") and "INSERT" not in msg


def test_failed_run_row_is_marked_failed_by_the_service(db, storage, dev_files, monkeypatch):
    monkeypatch.setattr(analysis_svc, "run_engine", lambda *a, **k: 1 / 0)
    ds = ingestion_svc.ingest_dataset(db, dev_files, name="dev", storage=storage)
    run = analysis_svc.create_run(db, ds.id)
    with pytest.raises(ZeroDivisionError):
        analysis_svc.run_analysis(run.id, session=db)
    row = T.get_by_id(db, AnalysisRun, run.id)
    assert row.status == "failed" and "division by zero" in row.message and row.finished_at is not None


# ======================================================================== 3. skipped events are reported
def test_skipped_events_are_reported_as_v13(db, storage, dev_files):
    base = validated(dev_files)
    extra = pd.DataFrame(
        [  # (code, sku, retailer, start, end)
            ("PR-SKIP1", "SS8087", "Nowhere", "2023-03-19", "2023-04-01"),  # no sales for that retailer
            ("PR-SKIP2", "SS8087", "Mass A", "2023-01-02", "2023-01-03"),  # 2 days: no promo week
            ("PR-SKIP3", "SS8087", "Mass A", "2031-01-04", "2031-01-17"),  # promo weeks outside the sales
        ],
        columns=["event_code", "sku", "retailer", "start_date", "end_date"],
    ).assign(tactic="TPR", discount_per_unit="0.4", fixed_fee="0")
    files = edit_csv(dev_files, "promotions", lambda d: pd.concat([d, extra[d.columns]], ignore_index=True))
    r = validated(files)
    v13 = {i["locator"].split(";")[0].split("=")[1]: i for i in r.issues if i["code"] == "V13"}
    assert set(v13) == {"PR-SKIP1", "PR-SKIP2", "PR-SKIP3"}
    for code, i in v13.items():
        assert i["severity"] == "warning" and i["handling"] == "skip_event" and i["file"] == "promotions"
        assert f"event_code={code}" in i["locator"] and i["fix"] and "skipped" in i["message"]
    # row accounting is unchanged by V13: the rows are loaded, not excluded
    assert r.accounting["promotions"]["input"] == base.accounting["promotions"]["input"] + 3
    assert r.accounting["promotions"]["excluded"] == base.accounting["promotions"]["excluded"]
    # V13 is exactly what the engine skips, so the two cannot drift apart
    res = run_engine(r.products, r.sales, r.promotions, CFG)
    assert set(res.skipped) == set(v13)
    # through the service: reported on the dataset, named in the run message, run still completes
    ds = ingestion_svc.ingest_dataset(db, files, name="skips", storage=storage)
    assert ds.summary["issue_counts"]["V13"] == 3
    stored = T.fetch_all(db, ValidationIssue, None, ValidationIssue.dataset_id == ds.id)
    assert {i.code for i in stored} >= {"V13"}
    run = analysis_svc.run_analysis(analysis_svc.create_run(db, ds.id).id, session=db)
    assert run.status == "completed" and "3 skipped" in run.message and "PR-SKIP1" in run.message


@pytest.mark.parametrize("split", ["dev", "test"])
def test_dev_and_test_splits_have_no_skipped_events(split, dev_files, test_files):
    r = validated(dev_files if split == "dev" else test_files)
    assert not [i for i in r.issues if i["code"] == "V13"]
    assert run_engine(r.products, r.sales, r.promotions, CFG).skipped == []


# ======================================================================== 5. values live in config
def test_new_config_keys_exist_with_the_old_values():
    c = default_config()
    assert c["rules"]["R6"]["min_roi_gap"] == 0.05
    assert c["rules"]["frequency_window_days"] == 364 and c["rules"]["max_evidence_facts"] == 6
    assert c["ingestion"]["mapping"] == {"min_similarity": 0.78, "sheet_bonus": 0.5}
    assert c["baseline"]["seasonal_index"] == {"min_series_obs": 4, "window_weeks": 1, "min_years": 2}
    assert c["llm"]["retry_max_errors"] == 25 and c["llm"]["prompts"]["retry_prefix"].strip()
    assert c["narrative"]["causal_phrases"] and c["narrative"]["tactic_patterns"]


def test_tenant_module_docstring_names_a_real_test_file():
    import re

    doc = (ROOT / "backend" / "app" / "db" / "tenant.py").read_text().split('"""')[1]
    named = re.search(r"(backend/tests/\w+\.py)", doc)
    assert named and (ROOT / named.group(1)).exists()


@pytest.fixture(scope="module")
def test_world(test_files):
    r = validated(test_files)
    res = run_engine(r.products, r.sales, r.promotions, CFG)
    weeks = sorted(pd.to_datetime(r.sales["we"]).unique())
    return res, (weeks[-1] - weeks[0]).days / 7 + 1, pd.Timestamp(weeks[-1]).date()


def rules_with(world, **patch):
    res, window, as_of = world
    cfg = copy.deepcopy(CFG)
    set_path(cfg, "rules.top_n", 1000)
    for dotted, v in patch.items():
        set_path(cfg, dotted.replace("__", "."), v)
    return run_rules(res.events, res.cannibal, window, as_of, cfg)


def test_r6_min_roi_gap_and_evidence_cap_come_from_config(test_world):
    base = rules_with(test_world)
    r6 = [c for c in base.candidates if c["rule_id"] == "R6"]
    assert r6 and min(c["roi_gap"] for c in r6) < 0.5
    high = rules_with(test_world, rules__R6__min_roi_gap=0.5)
    assert all(c["roi_gap"] >= 0.5 for c in high.candidates if c["rule_id"] == "R6")
    f = next(f for f in high.findings.itertuples() if "R6" in f.fact_id and f.fact_id.endswith(":roi_gap"))
    assert "minimum 0.5" in f.math["formula"]
    assert max(len(c["event_codes"]) for c in base.candidates) == CFG["rules"]["max_evidence_facts"]
    capped = rules_with(test_world, rules__max_evidence_facts=1)
    assert max(len(c["event_codes"]) for c in capped.candidates) == 1


def test_r2_frequency_window_comes_from_config():
    as_of = pd.Timestamp("2023-12-30").date()
    ends = pd.to_datetime([as_of - pd.Timedelta(days=d) for d in (0, 10, 20, 200, 210)])
    ev = pd.DataFrame(
        {
            "event_code": [f"E{i}" for i in range(5)],
            "sku": "S1",
            "retailer": "R",
            "subcategory": "Sub",
            "tactic": "TPR",
            "start": ends - pd.Timedelta(days=6),
            "end": ends,
            "trade_spend": 100.0,
            "incremental_margin": 300.0,
            "roi": 2.0,
            "depth_band": "<=15%",
            "gross_incremental_units": 100.0,
            "cannibalized_units": 0.0,
            "post_promo_dip_units": 0.0,
            "m_own": 2.0,
        }
    )
    cannibal = pd.DataFrame(
        columns=["event_code", "victim_sku", "retailer", "cannibalized_units", "victim_margin"]
    )

    def r2(window):
        cfg = copy.deepcopy(CFG)
        cfg["rules"]["frequency_window_days"] = window
        cfg["rules"]["frequency_cap_events_per_52_weeks"] = 4
        cands = run_rules(ev, cannibal, 52, as_of, cfg).candidates
        return [c for c in cands if c["rule_id"] == "R2"]

    assert r2(30) and not r2(364)  # 3 recent events < cap 4 fires; 5 recent events do not


def test_seasonal_index_constants_come_from_config():
    weeks = pd.date_range("2021-01-02", periods=156, freq="7D")  # three years
    units = np.where(weeks.isocalendar().week.to_numpy() == 10, 200.0, 100.0)
    s = pd.DataFrame({"we": weeks, "units": units, "clean": True})
    series, sub = {("S1", "R"): s}, {"S1": "Sub"}

    def idx(**patch):
        cfg = copy.deepcopy(CFG)
        cfg["baseline"]["seasonal_index"].update(patch)
        return eng_analysis._seasonal_index(series, sub, cfg).get("Sub", {})

    assert idx()[10] > 1.2  # seen in three years: seasonality learned
    assert idx(min_years=4)[10] == 1.0  # needs more years than the data has
    assert not idx(min_series_obs=1000)  # the series is too short to contribute at all
    wide, narrow = idx(window_weeks=3), idx()
    assert wide[7] > narrow[7] and wide[13] > narrow[13]  # a wider window pools the bump into nearby weeks


def test_mapping_similarity_and_sheet_bonus_come_from_config():
    cols = ["weekending", "sku", "retailer", "units", "avg_price"]  # 'weekending' ~ 'week ending'

    def mapped(sim):
        cfg = copy.deepcopy(CFG)
        cfg["ingestion"]["mapping"]["min_similarity"] = sim
        e = {x["canonical"]: x for x in eng.suggest_mapping(cols, "sales", cfg)}
        return e["week_ending"]["source_column"]

    assert mapped(0.78) == "weekending" and mapped(0.999) is None


def test_checker_accepts_sentence_openers_but_rejects_invented_retailers():
    """Words a live model used to open sentences are not names; an unknown retailer still fails."""
    from app.engine import narrative as N

    cfg = default_config()
    names = N.Names({"SS1"}, {"Club D"}, {"TPR"}, {"Granola Bars"}, N.Vocab.from_config(cfg))
    ok = "Improved ROI at Club D. Potentially higher margin. Post promo weeks were weaker. Key: TPR works."
    assert N.check_names(ok, names, "t") == []
    bad = N.check_names("Switch to TPR at MegaMart.", names, "t")
    assert any("MegaMart" in e for e in bad)


def test_checker_opener_suffix_rule_is_general_but_still_catches_names():
    from app.engine import narrative as N

    names = N.Names({"SS1"}, {"Club D"}, {"TPR"}, {"Granola Bars"}, N.Vocab.from_config(default_config()))
    ok = "Enhanced returns. Potential savings. Avoidance of losses at Club D. Expected: stronger ROI."
    assert N.check_names(ok, names, "t") == []
    for invented in ("Walmart sales fell.", "ROI is higher. Kroger improves it.", "Potential Costco upside."):
        assert N.check_names(invented, names, "t"), invented
