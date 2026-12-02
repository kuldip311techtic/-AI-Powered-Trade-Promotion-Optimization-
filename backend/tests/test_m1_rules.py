"""M1: one test per V-rule on small hand-built tables (independent of the generator),
plus mapping behaviour."""

from datetime import date, timedelta

import pandas as pd
import pytest

from app.config import default_config
from app.db import tenant as T
from app.db.models import ColumnMapping, SalesWeek, ValidationIssue
from app.engine import ingest as eng
from app.services import ingestion as svc

CFG = default_config()
W0 = date(2023, 1, 7)


def wk(i):
    return (W0 + timedelta(days=7 * i)).isoformat()


def base(n=30):
    sales = [
        {
            "week_ending": wk(i),
            "sku": s,
            "retailer": "R1",
            "units": str(100 + (i % 3)),
            "avg_price": "4.0",
            "acv": "80",
        }
        for s in ("A", "B")
        for i in range(n)
    ]
    products = [
        {"sku": "A", "subcategory": "S", "list_price": "4.0", "unit_cogs": "2.0"},
        {"sku": "B", "subcategory": "S", "list_price": "4.0", "unit_cogs": "2.0"},
    ]
    promos = [
        {
            "event_code": "E1",
            "sku": "A",
            "retailer": "R1",
            "tactic": "TPR",
            "start_date": "2023-03-12",
            "end_date": "2023-03-18",
            "discount_per_unit": "0.8",
            "fixed_fee": "0",
        }
    ]
    return sales, products, promos


def run(sales, products, promos):
    t = {"sales": pd.DataFrame(sales), "products": pd.DataFrame(products), "promotions": pd.DataFrame(promos)}
    return eng.validate_and_normalize(t, CFG)


def codes(r, code):
    return [i for i in r.issues if i["code"] == code]


def test_clean_input_has_no_issues_and_reconciles():
    r = run(*base())
    assert r.issues == []
    assert all(a["input"] == a["loaded"] and a["excluded"] == 0 for a in r.accounting.values())


def test_V1_duplicate_row_excluded_first_kept():
    s, p, pr = base()
    s.insert(6, dict(s[5], units="999"))
    r = run(s, p, pr)
    (i,) = codes(r, "V1")
    assert i["severity"] == "error" and i["handling"] == "exclude_row"
    assert r.accounting["sales"] == {"input": 61, "loaded": 60, "excluded": 1}
    assert 999 not in set(r.sales["units"])


def test_V2_bad_dates_excluded_and_off_day_snapped():
    s, p, pr = base()
    s += [dict(s[0], week_ending="2023-02-30"), dict(s[0], week_ending="")]
    s[10] = dict(s[10], week_ending="2023-03-15")  # a Wednesday
    r = run(s, p, pr)
    errs = [i for i in codes(r, "V2") if i["severity"] == "error"]
    warn = [i for i in codes(r, "V2") if i["severity"] == "warning"]
    assert len(errs) == 2 and len(warn) == 1 and warn[0]["handling"] == "auto_fix_snap_date"
    assert r.accounting["sales"]["excluded"] == 2
    assert (pd.to_datetime(r.sales["we"]).dt.day_of_week == 5).all()


def test_V3_unknown_sku_in_sales_and_promotions():
    s, p, pr = base()
    s.append(dict(s[0], sku="ZZ"))
    pr.append(dict(pr[0], event_code="E9", sku="ZZ", start_date="2023-04-02", end_date="2023-04-08"))
    r = run(s, p, pr)
    assert {i["file"] for i in codes(r, "V3")} == {"sales", "promotions"}
    assert all(i["severity"] == "error" for i in codes(r, "V3"))
    assert r.accounting["sales"]["excluded"] == 1 and r.accounting["promotions"]["excluded"] == 1


@pytest.mark.parametrize("bad", ["-5", "abc", ""])
def test_V4_negative_or_non_numeric_units_excluded(bad):
    s, p, pr = base()
    s[8]["units"] = bad
    r = run(s, p, pr)
    assert len(codes(r, "V4")) == 1 and r.accounting["sales"]["excluded"] == 1
    assert not codes(r, "V7")  # the week is present in the file, so it is not "missing"


def test_V5_missing_zero_and_outlier_price_kept_but_nulled():
    s, p, pr = base()
    s[3]["avg_price"], s[4]["avg_price"], s[5]["avg_price"] = "", "0", "40"
    r = run(s, p, pr)
    assert len(codes(r, "V5")) == 3 and all(i["severity"] == "warning" for i in codes(r, "V5"))
    assert r.accounting["sales"]["excluded"] == 0
    assert r.sales["avg_price"].isna().sum() == 3 and all(
        "V5" in f for f in r.sales[r.sales["avg_price"].isna()]["flags"]
    )


def test_V6_stockout_flagged_info_and_row_kept_not_flagged_in_post_promo_dip():
    s, p, pr = base()
    s[20]["units"], s[21]["units"] = "1", "0"
    r = run(s, p, pr)
    (i,) = codes(r, "V6")
    assert i["severity"] == "info" and "weeks=2" in i["locator"] and r.accounting["sales"]["excluded"] == 0
    assert r.sales["flags"].map(lambda f: "V6" in f).sum() == 2
    s, p, pr = base()  # promo 2023-03-12..18 = week index 10; post-promo = 11, 12
    s[11]["units"], s[12]["units"] = "5", "5"
    assert not codes(run(s, p, pr), "V6")


def test_V7_missing_week():
    s, p, pr = base()
    del s[12]
    r = run(s, p, pr)
    (i,) = codes(r, "V7")
    assert i["severity"] == "warning" and f"week_ending={wk(12)}" in i["locator"] and i["rows_affected"] == 0
    assert r.accounting["sales"]["excluded"] == 0


def test_V8_swapped_dates_fixed():
    s, p, pr = base()
    pr[0]["start_date"], pr[0]["end_date"] = pr[0]["end_date"], pr[0]["start_date"]
    r = run(s, p, pr)
    (i,) = codes(r, "V8")
    assert (
        i["handling"] == "auto_fix_swap"
        and len(r.promotions) == 1
        and r.promotions.iloc[0]["start"] < r.promotions.iloc[0]["end"]
    )


def test_V9_overlap_later_event_excluded():
    s, p, pr = base()
    pr.append(dict(pr[0], event_code="E2", start_date="2023-03-15", end_date="2023-03-25"))
    r = run(s, p, pr)
    (i,) = codes(r, "V9")
    assert "E2" in i["locator"] and i["severity"] == "error" and list(r.promotions["event_code"]) == ["E1"]


@pytest.mark.parametrize("d", ["-0.5", "0", "4.2", "abc"])
def test_V10_invalid_discount_excluded(d):
    s, p, pr = base()
    pr[0]["discount_per_unit"] = d
    r = run(s, p, pr)
    assert len(codes(r, "V10")) == 1 and r.accounting["promotions"]["excluded"] == 1


def test_V11_unmapped_tactic_becomes_other_with_warning():
    s, p, pr = base()
    pr[0]["tactic"] = "Endcap"
    r = run(s, p, pr)
    (i,) = codes(r, "V11")
    assert (
        i["severity"] == "warning"
        and r.promotions.iloc[0]["tactic"] == "Other"
        and r.accounting["promotions"]["excluded"] == 0
    )


@pytest.mark.parametrize(
    "raw,norm",
    [
        ("Price Cut", "TPR"),
        ("f&d", "Feature+Display"),
        ("Buy One Get One", "BOGO"),
        ("DISP", "Display"),
        (" feature ", "Feature"),
    ],
)
def test_tactic_normalization_from_config(raw, norm):
    s, p, pr = base()
    pr[0]["tactic"] = raw
    r = run(s, p, pr)
    assert r.promotions.iloc[0]["tactic"] == norm and not codes(r, "V11")


@pytest.mark.parametrize("cogs,price", [("4.0", "4.0"), ("5.0", "4.0"), ("", "4.0"), ("2.0", "")])
def test_V12_invalid_margin_inputs_kept_flagged_roi_na(cogs, price):
    s, p, pr = base()
    p.append({"sku": "C", "subcategory": "S", "list_price": price, "unit_cogs": cogs})
    r = run(s, p, pr)
    (i,) = codes(r, "V12")
    assert (
        i["file"] == "products"
        and i["severity"] == "warning"
        and r.accounting["products"] == {"input": 3, "loaded": 3, "excluded": 0}
    )
    assert list(r.products[r.products["sku"] == "C"]["flags"].iloc[0]) == ["V12"]


def test_reconciliation_holds_with_everything_wrong_at_once():
    s, p, pr = base()
    s += [dict(s[0]), dict(s[1], sku="ZZ"), dict(s[2], week_ending="nope")]
    s[7]["units"] = "-1"
    pr += [dict(pr[0], event_code="E5", discount_per_unit="9")]
    r = run(s, p, pr)
    for a in r.accounting.values():
        assert a["input"] == a["loaded"] + a["excluded"]


# ---------------- mapping
def csv_files(sales_cols=None, sheet=False):
    s, p, pr = base(5)
    frames = {"sales": pd.DataFrame(s), "promotions": pd.DataFrame(pr), "products": pd.DataFrame(p)}
    if sales_cols:
        frames["sales"] = frames["sales"].rename(columns=sales_cols)
    return [(f"{k}.csv", df.to_csv(index=False).encode()) for k, df in frames.items()]


def test_mapping_suggests_by_alias_and_by_name_similarity():
    files = csv_files(
        {"week_ending": "Week Ending Date", "units": "Unit Sales", "avg_price": "Avg Retail Prce"}
    )
    _, info = eng.read_tables_with_mapping(files, CFG)
    by = {e["canonical"]: e for e in info["sales"]["entries"]}
    assert by["week_ending"]["suggested_by"] == "alias" and by["units"]["suggested_by"] == "alias"
    assert (
        by["avg_price"]["suggested_by"] == "similarity"
        and by["avg_price"]["source_column"] == "Avg Retail Prce"
    )
    assert info["sales"]["complete"] and by["sku"]["suggested_by"] == "exact"


def test_saved_mapping_wins_and_manual_override_wins_over_saved():
    files = csv_files({"units": "Qty Sold X"})  # not an alias, not similar enough
    _, info = eng.read_tables_with_mapping(files, CFG)
    assert not info["sales"]["complete"]
    saved = {"sales": {"units": "Qty Sold X"}}
    _, info = eng.read_tables_with_mapping(files, CFG, saved)
    assert (
        info["sales"]["complete"]
        and {e["canonical"]: e for e in info["sales"]["entries"]}["units"]["suggested_by"] == "saved"
    )
    _, info = eng.read_tables_with_mapping(files, CFG, saved, {"sales": {"units": "avg_price"}})
    assert {e["canonical"]: e for e in info["sales"]["entries"]}["units"]["suggested_by"] == "manual"


def test_incomplete_mapping_creates_dataset_needing_mapping_then_remap_validates_and_saves(db, storage):
    files = csv_files({"units": "Qty Sold X"})
    ds = svc.ingest_dataset(db, files, name="m", storage=storage)
    assert ds.status == "uploaded" and ds.summary["needs_mapping"] and not T.fetch_all(db, SalesWeek)
    ds = svc.remap_dataset(db, ds.id, {"sales": {"units": "Qty Sold X"}}, storage=storage)
    assert ds.status == "validated" and len(T.fetch_all(db, SalesWeek)) == 10
    saved = {m.kind: m.mapping for m in T.fetch_all(db, ColumnMapping)}
    assert saved["sales"]["units"] == "Qty Sold X"
    ds2 = svc.ingest_dataset(db, files, name="again", storage=storage)  # next upload reuses the saved mapping
    assert ds2.status == "validated"
    assert {e["canonical"]: e for e in ds2.mapping["sales"]["entries"]}["units"]["suggested_by"] == "saved"


def test_validation_issues_are_persisted_with_severity_and_fix(db, storage, dev_files):
    ds = svc.ingest_dataset(db, dev_files, name="dev", storage=storage)
    issues = T.fetch_all(db, ValidationIssue, None, ValidationIssue.dataset_id == ds.id)
    assert (
        len(issues) >= 32
        and {i.severity for i in issues} == {"error", "warning", "info"}
        and all(i.fix for i in issues)
    )
