# ruff: noqa: F811  (the shared `client` fixture is imported, then used as a test argument)
"""The Developer Plan's own tests, on the one-file synthetic sample (1 retailer, 5 SKUs, 52 weeks).

 * planted lifts (+40%, +15%, -5%, ...) are recovered within +/-10 points
 * hold-out: 4 non-promo weeks per SKU hidden from training, baseline WAPE < 15%
 * sanity: no negative baseline, incremental units <= actual units
 * guardrail: 10 runs, every readout number grounded (100%), including runs where the model first lies
 * speed: upload -> scorecard in under 60 s for 5 SKUs x 52 weeks
 * clear messages for a missing column and for bad dates
The sample is fictional (scripts/make_plan_sample.py); its truth is never read by the app.
"""

import copy
import io
import json
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from test_api_pipeline_eval import client, upload  # noqa: F401  (fixtures/helpers shared with the flow tests)

from app.config import default_config
from app.db import tenant as T
from app.engine import ingest as eng
from app.engine import plan_import as plan
from app.engine import scorecard_readout as R
from app.engine.analysis import run_engine
from app.engine.scorecard import run_scorecard
from app.llm import LLMResponse
from app.services import scorecard as svc

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from make_plan_sample import make_plan_sample  # noqa: E402

pytestmark = pytest.mark.scorecard
TOLERANCE_POINTS = 10.0


def csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode()


def frames(df: pd.DataFrame, cfg=None):
    """products, sales, promotions, cfg, issues through the plan adapter + the normal validation."""
    cfg = copy.deepcopy(cfg or default_config())
    p = plan.read_plan([("sample.csv", df.astype(str).replace("nan", ""))], cfg)
    cfg["ingestion"]["week_ending_day"] = p.week_ending_day
    r = eng.validate_and_normalize(p.tables, cfg)
    return r.products, r.sales, r.promotions, cfg, r.issues


def scorecard(df: pd.DataFrame):
    products, sales, promos, cfg, issues = frames(df)
    return run_scorecard(products, sales, promos, cfg, issues=issues), cfg


# --------------------------------------------------------------------------- planted lifts
@pytest.mark.parametrize("seed", [7, 11])
def test_every_planted_lift_is_recovered_within_ten_points(seed):
    df, truth = make_plan_sample(seed=seed)
    sc, _ = scorecard(df)
    got = {e["event_code"]: e for e in sc.results["events"]}
    assert set(got) == {t["promo_id"] for t in truth}  # every planted event found, none invented
    for t in truth:
        e = got[t["promo_id"]]
        assert abs(e["lift_pct"] - t["planted_lift_pct"]) <= TOLERANCE_POINTS, (t, e["lift_pct"])
    planted = {t["promo_id"]: t["planted_lift_pct"] for t in truth}
    assert {40, 15, -5} <= set(planted.values())  # the plan's examples are in the sample


def test_across_many_samples_lifts_are_recovered_within_ten_points_nearly_always():
    """The dip rule only ever subtracts, so a noisy week after a promo can pull one lift further off; the
    rate over 10 differently seeded samples (100 events) shows it is rare and small."""
    errs = []
    for seed in range(1, 11):
        df, truth = make_plan_sample(seed=seed)
        sc, _ = scorecard(df)
        got = {e["event_code"]: e["lift_pct"] for e in sc.results["events"]}
        errs += [abs(got[t["promo_id"]] - t["planted_lift_pct"]) for t in truth]
    errs = np.array(errs)
    assert len(errs) == 100 and (errs <= TOLERANCE_POINTS).mean() >= 0.95 and errs.mean() < 5


def test_the_dip_after_a_promotion_is_subtracted_from_the_incremental_units():
    df, _ = make_plan_sample(seed=7)
    after = df[(df.sku_id == "SKU-A")].index[12:14]  # the 2 weeks after P11 (weeks 10-11)
    df.loc[after, "units"] = (df.loc[after, "units"] * 0.6).round()  # pantry loading: sales fall 40%
    with_dip, cfg = scorecard(df)
    cfg2 = copy.deepcopy(cfg)
    cfg2["scorecard"]["subtract_post_promo_dip"] = False
    products, sales, promos, _, issues = frames(df, cfg2)
    without = run_scorecard(products, sales, promos, cfg2, issues=issues)
    a = next(e for e in with_dip.results["events"] if e["event_code"] == "P11")
    b = next(e for e in without.results["events"] if e["event_code"] == "P11")
    assert a["post_promo_dip_units"] > 300
    assert a["incremental_units"] == pytest.approx(b["incremental_units"] - a["post_promo_dip_units"])
    assert a["lift_pct"] < b["lift_pct"] - 20 and a["roi"] < b["roi"]
    assert with_dip.results["settings"]["subtract_post_promo_dip"] is True


def test_events_use_the_files_own_spend_depth_and_type():
    df, truth = make_plan_sample()
    sc, _ = scorecard(df)
    e = next(x for x in sc.results["events"] if x["event_code"] == "P11")
    row = df[(df.promo_id == "P11")]
    assert e["trade_spend"] == pytest.approx(
        row["trade_spend_usd"].sum()
    )  # the event total on the first week
    assert e["depth_pct"] == pytest.approx(20.0) and e["tactic"] == "TPR" and e["n_weeks"] == 2
    assert e["unit_margin"] == 1.40 and e["margin_source"] == "unit_margin"
    assert e["roi"] is not None and e["verdict"] in {"Worked", "Broke even", "Lost money"}
    verdicts = {x["verdict"] for x in sc.results["events"]}
    assert verdicts == {"Worked", "Broke even", "Lost money"}  # the sample shows all three verdicts


# --------------------------------------------------------------------------- hold-out
def test_holdout_of_four_non_promo_weeks_per_sku_has_wape_under_15_percent():
    """Hide 4 clean weeks per SKU by treating each as a one-week event (so the baseline is fitted without it
    and predicts it), then compare the predicted baseline with what was actually sold."""
    df, _ = make_plan_sample()
    products, sales, promos, cfg, _ = frames(df)
    real = promos.copy()
    hidden = []
    for sku, g in sales.groupby("sku"):
        busy = set()
        for r in real[real["sku"] == sku].itertuples():
            busy |= set(eng.promo_weeks(r.start, r.end, cfg))
            busy |= {
                w + timedelta(days=7 * k) for w in eng.promo_weeks(r.start, r.end, cfg) for k in (1, 2, 3)
            }
            busy |= {w - timedelta(days=7) for w in eng.promo_weeks(r.start, r.end, cfg)}
        clean = [w for w in sorted(g["we"]) if w not in busy][3:-3]  # away from the series ends
        picks = [clean[int(i)] for i in np.linspace(0, len(clean) - 1, 4)]
        hidden += [(sku, w) for w in picks]
    extra = pd.DataFrame(
        [
            {**{c: None for c in promos.columns}, "event_code": f"H{i}", "sku": sku,
             "retailer": promos["retailer"].iloc[0], "tactic": "TPR", "tactic_raw": "TPR",
             "start": we - timedelta(days=6), "end": we, "discount_per_unit": 0.5, "fixed_fee": 0.0,
             "depth": 0.1, "trade_spend": 1.0, "flags": [], "source_row": 0}
            for i, (sku, we) in enumerate(hidden)
        ]
    )  # fmt: skip
    res = run_engine(products, sales, pd.concat([real, extra], ignore_index=True), cfg)
    held = res.events[res.events["event_code"].str.startswith("H")]
    assert len(held) == 20 and held.groupby("sku").size().eq(4).all()
    wape = (held["baseline_units"] - held["actual_units"]).abs().sum() / held["actual_units"].sum()
    assert wape < 0.15, f"hold-out WAPE {wape:.1%}"


# --------------------------------------------------------------------------- sanity checks
@pytest.mark.parametrize("seed", [7, 31])
def test_no_negative_baseline_and_incremental_never_exceeds_actual(seed):
    df, _ = make_plan_sample(seed=seed)
    sc, _ = scorecard(df)
    base = sc.engine.baseline["baseline_units"].dropna()
    assert len(base) > 200 and (base >= 0).all()
    for e in sc.results["events"]:
        assert e["baseline_units"] >= 0
        assert e["incremental_units"] <= e["actual_units"] + 1e-9


def test_a_sku_with_a_low_unit_count_never_gets_a_negative_baseline():
    df, _ = make_plan_sample(seed=3, skus=[("SKU-L", "Tiny", 2.0, 0.8, 3, [(80, 20, "TPR", [10, 11])])])
    sc, _ = scorecard(df)
    assert (sc.engine.baseline["baseline_units"].dropna() >= 0).all()
    assert all(e["incremental_units"] <= e["actual_units"] for e in sc.results["events"])


# --------------------------------------------------------------------------- guardrail
def stub(responses):
    it = iter(responses)

    def transport(model, temperature, max_tokens, system, user):
        return LLMResponse(next(it), 100, 50)

    return transport


def test_guardrail_ten_runs_every_readout_is_fully_grounded(db):
    """10 datasets. In every run the model's first answer invents a number (it must be caught), then answers
    properly; the readout that ships must pass the independent checker with no violation: 10 of 10."""
    clean = 0
    for seed in range(100, 110):
        df, _ = make_plan_sample(seed=seed)
        sc, cfg = scorecard(df)
        facts = R.results_facts(sc.results, cfg)
        names = R.names_for(sc.results, cfg)
        good = R.template_readout(sc.results, facts, cfg).model_dump()
        bad = {**good, "headline": {"text": "Sales hit 77,777 units.", "fact_ids": ["sum:n_events"]}}
        out = svc.generate_readout(
            db, cfg, None, sc.results, T.current_tenant_id(), stub([json.dumps(bad), json.dumps(good)])
        )
        assert out["attempts"] == 2 and out["source"] == "llm"
        parsed, errs = R.parse_readout({k: out[k] for k in ("headline", "takeaways", "try_next", "caveats")})
        assert errs == [] and R.check_readout(parsed, facts, names, sc.results, cfg) == []
        clean += 1
    assert clean == 10


def test_guardrail_a_model_that_keeps_lying_ends_on_the_grounded_template(db):
    df, _ = make_plan_sample(seed=5)
    sc, cfg = scorecard(df)
    facts = R.results_facts(sc.results, cfg)
    good = R.template_readout(sc.results, facts, cfg).model_dump()
    bad = json.dumps({**good, "headline": {"text": "Sales hit 77,777 units.", "fact_ids": ["sum:n_events"]}})
    out = svc.generate_readout(db, cfg, None, sc.results, T.current_tenant_id(), stub([bad, bad]))
    assert out["source"] == "template" and out["grounding_ok"]


# --------------------------------------------------------------------------- upload -> scorecard over HTTP
def run_via_api(client, df_or_files, name="plan_sample.csv"):
    files = [(name, csv_bytes(df_or_files))] if isinstance(df_or_files, pd.DataFrame) else df_or_files
    r = upload(client, files)
    assert r.status_code == 200, r.text
    ds = r.json()
    assert ds["status"] == "validated", ds
    run = client.post("/api/runs", json={"dataset_id": ds["id"]})
    assert run.status_code == 200, run.text
    return ds, run.json()


def test_upload_to_scorecard_in_under_a_minute_for_5_skus_by_52_weeks(client):
    df, truth = make_plan_sample()
    t0 = time.perf_counter()
    ds, run = run_via_api(client, df)
    results = client.get(f"/api/runs/{run['id']}/results.json").json()
    elapsed = time.perf_counter() - t0
    assert elapsed < 60, f"{elapsed:.1f}s"
    assert ds["summary"]["n_skus"] == 5 and ds["summary"]["n_weeks"] == 52 and ds["summary"]["n_events"] == 10
    assert results["summary"]["n_events"] == 10 and results["readout"]["headline"]["text"]
    got = {e["event_code"]: e["lift_pct"] for e in results["events"]}
    for t in truth:
        assert abs(got[t["promo_id"]] - t["planted_lift_pct"]) <= TOLERANCE_POINTS


def test_every_number_on_the_page_has_its_math(client):
    df, _ = make_plan_sample()
    _, run = run_via_api(client, df)
    rid = run["id"]
    results = client.get(f"/api/runs/{rid}/results.json").json()
    ids = set(results["summary"]["fact_ids"].values())
    for e in results["events"]:
        ids |= set(e["fact_ids"].values())
    for dim in results["cuts"].values():
        for row in dim:
            ids |= set(row["fact_ids"].values())
    assert len(ids) > 150
    for fid in sorted(ids):
        r = client.get(f"/api/runs/{rid}/facts/{fid}")
        assert r.status_code == 200, fid
        m = r.json()
        assert m["formula"] and m["steps"], fid
        for inp in m["inputs"]:  # a drill-down input resolves too
            if inp.get("fact_id"):
                assert client.get(f"/api/runs/{rid}/facts/{inp['fact_id']}").status_code == 200, inp
    roi = client.get(f"/api/runs/{rid}/facts/evt:P11:roi").json()
    assert "trade spend" in roi["formula"].lower() and "->" in roi["steps"][0]
    assert 0 < len(client.get(f"/api/runs/{rid}/facts/evt:P11:incremental_margin").json()["inputs"]) <= 3


def test_no_margin_column_means_roi_needs_margin_data(client):
    df, _ = make_plan_sample()
    _, run = run_via_api(client, df.drop(columns="unit_margin_usd"))
    results = client.get(f"/api/runs/{run['id']}/results.json").json()
    assert results["summary"]["roi_available"] is False
    assert all(e["roi"] is None and e["roi_reason"] == "needs margin data" for e in results["events"])
    assert results["summary"]["ranking_basis"] == "incremental_units_and_lift"


def test_per_sku_margin_sheet_in_a_workbook_is_used(client):
    df, _ = make_plan_sample()
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        df.drop(columns="unit_margin_usd").to_excel(xw, sheet_name="Weekly", index=False)
        pd.DataFrame({"sku_id": ["SKU-A", "SKU-B"], "unit_margin_usd": [1.5, 2.1]}).to_excel(
            xw, sheet_name="Margins", index=False
        )
    _, run = run_via_api(client, [("plan.xlsx", buf.getvalue())])
    ev = {e["event_code"]: e for e in client.get(f"/api/runs/{run['id']}/results.json").json()["events"]}
    assert ev["P11"]["unit_margin"] == 1.5 and ev["P21"]["unit_margin"] == 2.1
    assert ev["P31"]["roi"] is None and ev["P31"]["roi_reason"] == "needs margin data"  # SKU-C has none


# --------------------------------------------------------------------------- clear messages
def reject(client, df, *needles):
    r = upload(client, [("plan_sample.csv", csv_bytes(df))])
    assert r.status_code == 422, r.text
    msg = r.json().get("detail") or r.json().get("message") or r.text
    for n in needles:
        assert n.lower() in str(msg).lower(), (n, msg)
    return str(msg)


def test_a_missing_required_column_is_named(client):
    df, _ = make_plan_sample()
    msg = reject(client, df.drop(columns=["units"]), "missing required column", "units")
    assert "Columns found" in msg


def test_a_missing_promo_column_is_named_when_there_are_promo_weeks(client):
    df, _ = make_plan_sample()
    reject(client, df.drop(columns=["trade_spend_usd"]), "trade_spend_usd", "promo")


def test_bad_dates_are_reported_with_the_row_and_the_expected_format(client):
    df, _ = make_plan_sample()
    df.loc[4, "week_start"] = "13/45/2024"
    df.loc[9, "week_start"] = "soon"
    msg = reject(client, df, "week_start", "not valid dates", "2 value", "YYYY-MM-DD")
    assert "rows 6, 11" in msg and "13/45/2024" in msg


def test_a_promo_flag_that_is_not_0_or_1_is_reported(client):
    df, _ = make_plan_sample()
    df["promo_flag"] = df["promo_flag"].astype(object)
    df.loc[3, "promo_flag"] = "maybe"
    reject(client, df, "promo_flag", "0 or 1", "row 5")


def test_duplicate_weeks_negative_units_and_price_outliers_are_flagged_not_silent(client):
    df, _ = make_plan_sample()
    df = pd.concat([df, df.iloc[[5]]], ignore_index=True)  # a duplicate (week, SKU) row
    df.loc[7, "units"] = -4
    df.loc[20, "avg_price_usd"] = 40.0  # 10x the shelf price
    r = upload(client, [("plan_sample.csv", csv_bytes(df))])
    assert r.status_code == 200
    codes = r.json()["summary"]["issue_counts"]
    assert {"V1", "V4"} <= set(codes) and any(c in codes for c in ("V5",)), codes


def test_fewer_than_26_clean_weeks_is_flagged_as_not_enough_baseline_data(client):
    df, _ = make_plan_sample()
    short = df[df["week_start"] < (date(2024, 1, 1) + timedelta(days=7 * 30)).isoformat()]
    _, run = run_via_api(client, short)
    res = client.get(f"/api/runs/{run['id']}/results.json").json()
    assert res["baseline"]["events_with_limited_baseline"] > 0
    assert any("baseline" in c["text"].lower() for c in res["caveats"])


# --------------------------------------------------------------------------- handover files
def test_the_shipped_template_uploads_and_scores_in_the_client_layout(client):
    """poc/promo_template.xlsx (consumption + TPM 'Allowances' + Margins sheets) is a working input."""
    data = (ROOT / "poc" / "promo_template.xlsx").read_bytes()
    ds, run = run_via_api(client, [("promo_template.xlsx", data)], name="promo_template.xlsx")
    assert ds["summary"]["n_skus"] == 2 and ds["summary"]["n_events"] == 4 and ds["summary"]["n_weeks"] == 52
    res = client.get(f"/api/runs/{run['id']}/results.json").json()
    assert len(res["events"]) == 4 and res["summary"]["roi_available"] is True  # the Margins sheet is read
    assert {e["margin_source"] for e in res["events"]} == {"unit_margin"}
    assert all(
        e["tactic"] != "Unknown" and e["trade_spend"] > 0 and e["depth_pct"] > 0 for e in res["events"]
    )
    assert res["readout"]["headline"]["text"]


def test_the_shipped_sample_csv_matches_the_generator_and_uploads():
    df, _ = make_plan_sample()
    shipped = pd.read_csv(ROOT / "poc" / "samples" / "plan_sample.csv")
    pd.testing.assert_frame_equal(shipped, pd.read_csv(io.StringIO(df.to_csv(index=False))))


def test_the_sample_csv_runs_end_to_end_through_the_upload(client):
    data = (ROOT / "poc" / "samples" / "plan_sample.csv").read_bytes()
    ds, run = run_via_api(client, [("plan_sample.csv", data)])
    res = client.get(f"/api/runs/{run['id']}/results.json").json()
    assert res["summary"]["n_events"] == 10 and res["summary"]["roi_available"] is True


# --------------------------------------------------------------------------- one client: the TPM account
def workbook(retailer_in_consumption=None, extra_accounts=()):
    """The template, optionally renaming the Consumption retailer and adding TPM accounts."""
    import openpyxl

    wb = openpyxl.load_workbook(ROOT / "poc" / "promo_template.xlsx")
    if retailer_in_consumption:
        ws = wb["Consumption"]
        for row in ws.iter_rows(min_row=2, max_col=1):
            row[0].value = retailer_in_consumption
    ws = wb["Allowances"]
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    for acct in extra_accounts:
        for r in rows:
            ws.append([(acct if isinstance(v, str) and v == "SampleMart" else v) for v in r])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def uploaded_issue_codes(client, data):
    r = upload(client, [("w.xlsx", data)])
    return r, r.json().get("summary", {}).get("issue_counts", {})


def test_the_tpm_account_is_taken_from_the_consumption_files_single_retailer(client):
    data = workbook(
        extra_accounts=["OtherMart", "ThirdMart"]
    )  # 3 accounts in TPM; consumption says SampleMart
    r, codes = uploaded_issue_codes(client, data)
    assert (
        r.status_code == 200 and r.json()["summary"]["n_events"] == 4 and "T7" in codes
    )  # said so, as a warning
    msg = next(i["message"] for i in r.json()["issues"] if i["code"] == "T7")
    assert "matched to the consumption file's account" in msg and "SampleMart" in msg


def test_a_short_retailer_code_matches_the_one_account_that_contains_it(client):
    data = workbook(
        "sample", extra_accounts=["OtherMart", "ThirdMart"]
    )  # 'sample' is inside 'SampleMart' only
    r, _ = uploaded_issue_codes(client, data)
    assert r.status_code == 200 and r.json()["summary"]["n_events"] == 4


def test_an_unmatched_retailer_among_many_accounts_asks_for_the_setting(client):
    data = workbook("Nowhere", extra_accounts=["OtherMart"])
    r, _ = uploaded_issue_codes(client, data)
    assert r.status_code == 422 and "TPO_CLIENT_ACCOUNT" in r.json()["detail"]


def test_a_single_account_sheet_is_used_and_the_choice_is_still_reported(client):
    r, codes = uploaded_issue_codes(client, workbook())
    assert r.status_code == 200 and "T7" in codes  # automatic choice is always reported


# --------------------------------------------------------------------------- guardrail holes (audit)
def readout_with(df, headline=None, takeaway=None):
    sc, cfg = scorecard(df)
    facts = R.results_facts(sc.results, cfg)
    names = R.names_for(sc.results, cfg)
    out = R.template_readout(sc.results, facts, cfg)
    if headline:
        out.headline.text = headline
    if takeaway:
        out.takeaways[0].text = takeaway
    return R.check_readout(out, facts, names, sc.results, cfg), sc, facts


def test_the_guardrail_rejects_a_wrong_sign_a_spelled_out_number_and_a_takeaway_without_numbers():
    df, _ = make_plan_sample(seed=7)
    errs, sc, facts = readout_with(df)
    assert errs == []  # the template passes
    neg = next(f for f in facts.values() if f["unit"] == "pct" and f["value"] < -1)
    shown = f"{abs(neg['value']):.1f}%"
    fid = neg["fact_id"]
    sc_out = R.template_readout(sc.results, facts, scorecard(df)[1])
    sc_out.takeaways[0].fact_ids = [fid]
    names, cfg = R.names_for(sc.results, scorecard(df)[1]), scorecard(df)[1]
    for text, needle in [
        (f"Average lift was {shown} for this group.", "positive"),  # lost its minus sign
        ("There were ninety events in the data.", "spelled-out"),
        ("Results were mixed across the group.", "at least one number"),
    ]:
        sc_out.takeaways[0].text = text
        got = R.check_readout(sc_out, facts, names, sc.results, cfg)
        assert any(needle in e for e in got), (text, got)
    sc_out.takeaways[0].text = f"Average lift was -{shown} for this group."
    assert not any(
        "positive" in e or "negative" in e for e in R.check_readout(sc_out, facts, names, sc.results, cfg)
    )


# --------------------------------------------------------------------------- plan import: data-loss cases
def xlsx_bytes(df):
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    return buf.getvalue()


def events_after_upload(client, data, name):
    ds, run = run_via_api(client, [(name, data)], name=name)
    res = client.get(f"/api/runs/{run['id']}/results.json").json()
    return ds, res


def test_blank_promo_ids_in_an_xlsx_never_lose_events(client):
    df, _ = make_plan_sample()
    df.loc[df["promo_id"] == "P11", "promo_id"] = None  # one event with no id
    ds, res = events_after_upload(client, xlsx_bytes(df), "p.xlsx")
    assert len(res["events"]) == 10
    assert "P5" in ds["summary"]["issue_counts"]  # and it says so
    df["promo_id"] = None  # no ids at all
    ds, res = events_after_upload(client, xlsx_bytes(df), "p2.xlsx")
    assert len(res["events"]) == 10


def test_a_promo_id_reused_for_two_windows_is_two_events_with_a_warning(client):
    df, _ = make_plan_sample()
    df.loc[df["promo_id"] == "P12", "promo_id"] = "P11"  # SKU-A: weeks 10-11 and 36-37 share an id
    ds, res = events_after_upload(client, csv_bytes(df), "p.csv")
    codes = [e["event_code"] for e in res["events"] if e["sku"] == "SKU-A"]
    assert len(res["events"]) == 10 and sorted(codes) == ["P11-1", "P11-2"]
    assert "P4" in ds["summary"]["issue_counts"]


def test_scope_warnings_two_retailers_ten_skus_and_non_monday_weeks(client):
    df, _ = make_plan_sample()
    other = df.copy()
    other["retailer"] = "OtherMart"
    other["sku_id"] = other["sku_id"].str.replace("SKU", "ALT")
    other["promo_id"] = other["promo_id"].map(lambda p: f"{p}x" if isinstance(p, str) else p)
    big = pd.concat([df, other], ignore_index=True)
    ds, _ = events_after_upload(client, csv_bytes(big), "big.csv")
    assert {"P1", "P2"} <= set(ds["summary"]["issue_counts"])  # accepted, not rejected, but warned
    df2 = df.copy()
    df2["week_start"] = (pd.to_datetime(df2["week_start"]) + pd.Timedelta(days=1)).dt.strftime("%Y-%m-%d")
    ds2, _ = events_after_upload(client, csv_bytes(df2), "tue.csv")
    assert "P3" in ds2["summary"]["issue_counts"]


def test_a_negative_base_price_is_rejected_with_the_row(client):
    df, _ = make_plan_sample()
    df.loc[6, "base_price_usd"] = -3.49
    reject(client, df, "base_price_usd", "negative", "row 8")


def test_sku_names_reach_the_results_json_events_and_sku_cut():
    df, _ = make_plan_sample()
    sc, _ = scorecard(df)
    assert {e["sku"]: e["sku_name"] for e in sc.results["events"]}["SKU-A"] == "Sample Crunch Bar"
    assert {r["sku"]: r["sku_name"] for r in sc.results["cuts"]["by_sku"]}["SKU-C"] == "Sample Oat Cups"


def test_the_plan_layout_template_uploads(client):
    data = (ROOT / "poc" / "promo_template_plan_layout.xlsx").read_bytes()
    ds, run = run_via_api(client, [("t.xlsx", data)], name="t.xlsx")
    res = client.get(f"/api/runs/{run['id']}/results.json").json()
    assert len(res["events"]) == 10 and res["summary"]["roi_available"] is True
