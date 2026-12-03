"""Scorecard-mode importers, event builder and benchmark. Synthetic fixtures only, no client data."""

import copy
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from app.config import default_config
from app.engine.analysis import run_engine
from app.engine.client_import import (
    benchmark_wape,
    build_client_data,
    client_cfg,
    import_consumption,
    import_tpm,
    load_unit_margins,
    map_columns,
)
from app.engine.ingest import IngestError

ACCOUNT = "Test_Banner"
FIRST_SUNDAY = date(2023, 1, 1)
N_WEEKS = 40


def week(i: int) -> date:
    return FIRST_SUNDAY + timedelta(days=7 * i)


def cons_rows(sku, family, group, promo_weeks=(), stores=150, n=N_WEEKS, units=100.0, price=5.0, first=0):
    rows = []
    for i in range(first, first + n):
        promo = i in promo_weeks
        rows.append(
            {
                "Account": ACCOUNT,
                "Ofarm BPT": family,
                "Ofarm SKU": sku,
                "Date": week(i),
                "Units": units * (2.0 if promo else 1.0),
                "Ofarm_Baselines": units * 1.05,
                "Avg Price": price * (0.8 if promo else 1.0),
                "Retail $'s": units * price,
                "# Stores Selling": stores,
                "Promo_1": 1 if promo else 0,
                "Product Group": group,
            }
        )
    return rows


def consumption() -> pd.DataFrame:
    rows = []
    rows += cons_rows("A1", "Fam A", "Group 1", promo_weeks={10, 11}, units=100)
    rows += cons_rows("A2", "Fam A", "Group 1", promo_weeks={10, 11}, units=300)
    rows += cons_rows("B1", "Fam B", "Group 2", promo_weeks={20})  # no TPM for this family
    rows += cons_rows("S1", "Fam A", "Group 1", n=2)  # only 2 weeks: excluded
    return pd.DataFrame(rows)


def tpm_row(code, family="Fam A", ptype="TPR", start=None, end=None, **kw):
    start = start or week(9) + timedelta(days=1)  # Monday of week 10
    end = end or week(11)
    row = {
        "Promotion Code": code,
        "Allowance Code": f"{code}-1",
        "Promotion Status": "Approved",
        "From Account Name": ACCOUNT,
        "To Account Name": "",
        "Direct To Account": "",
        "Product Name": family,
        "Performance Type": ptype,
        "Rate Type": "Per Unit",
        "Rate": 0.50,
        "Retail Event Start Date": start,
        "Retail Event End Date": end,
        "Allowance Start Date": start,
        "Allowance End Date": end,
        "Retail Event Everyday Price": 5.0,
        "Retail Event Promoted Price": 4.0,
        "Allowance Spend Actual": 1000.0,
        "Allowance Spend LE": 900.0,
        "Allowance Spend Forecast": 800.0,
        "Owner": "Jane Doe",
        "Created By": "John Roe",
        "Last Modified By": "Ann Poe",
        "Next Approver": "Max Moe",
    }
    row.update(kw)
    return row


def tpm() -> pd.DataFrame:
    return pd.DataFrame(
        [
            tpm_row("P1"),
            tpm_row(
                "P1",
                ptype="Display",
                **{
                    "Rate Type": "Lump Sum",
                    "Allowance Code": "P1-2",
                    "Allowance Spend Actual": np.nan,
                    "Allowance Spend LE": 200.0,
                },
            ),  # fmt: skip
            tpm_row("PX", **{"From Account Name": "Someone Else"}),
            tpm_row("PC", **{"Promotion Status": "Cancelled"}),
            tpm_row("PT", ptype="Coupon"),
        ]
    )


def cfg():
    return default_config()


def build():
    return build_client_data(consumption(), tpm(), cfg(), ACCOUNT)


# --------------------------------------------------------------------------- columns and config
def test_map_columns_uses_aliases_case_and_underscore_insensitive():
    df = pd.DataFrame({"ACCOUNT": [1], "ofarm_sku": ["x"], "Other": [0]})
    out = map_columns(df, cfg()["client"]["consumption"]["column_aliases"])
    assert list(out.columns) == ["retailer", "sku"]


def test_missing_required_consumption_column_is_a_clear_error():
    bad = consumption().drop(columns=["Units"])
    with pytest.raises(IngestError, match="units"):
        import_consumption(bad, client_cfg(cfg()), [])


def test_client_cfg_applies_the_files_week_ending_day_without_touching_the_original():
    base = cfg()
    out = client_cfg(base)
    assert out["ingestion"]["week_ending_day"] == "Sunday"
    assert base["ingestion"]["week_ending_day"] == "Saturday"


def test_tpm_needs_an_account():
    with pytest.raises(IngestError, match="account"):
        import_tpm(tpm(), client_cfg(cfg()), [])


# --------------------------------------------------------------------------- consumption
def test_zero_units_and_no_price_is_a_missing_week_not_zero_sales():
    raw = consumption()
    hit = (raw["Ofarm SKU"] == "A1") & (raw["Date"] == week(5))
    raw.loc[hit, ["Units", "Avg Price", "Retail $'s"]] = 0
    issues: list = []
    _, sales, acc = import_consumption(raw, client_cfg(cfg()), issues)
    assert acc["missing_weeks"] == 1
    a1 = sales[sales["sku"] == "A1"]
    assert week(5) not in set(a1["we"])
    assert (a1["units"] > 0).all()  # no zero-sales row was created
    assert any(i["code"] == "V14" for i in issues)


def test_zero_units_with_a_price_is_real_zero_sales():
    raw = consumption()
    hit = (raw["Ofarm SKU"] == "A1") & (raw["Date"] == week(5))
    raw.loc[hit, "Units"] = 0  # price still present
    _, sales, acc = import_consumption(raw, client_cfg(cfg()), [])
    assert acc["missing_weeks"] == 0
    assert 0.0 in set(sales.loc[sales["sku"] == "A1", "units"])


def test_skus_with_two_or_fewer_weeks_are_excluded_and_counted():
    issues: list = []
    products, sales, acc = import_consumption(consumption(), client_cfg(cfg()), issues)
    assert "S1" not in set(products["sku"]) and "S1" not in set(sales["sku"])
    assert acc["excluded_short_skus"] == 2 and acc["skus_excluded"] == 1
    assert [i["rows_affected"] for i in issues if i["code"] == "V16"] == [2]
    assert (
        acc["input"]
        == acc["missing_weeks"] + acc["excluded_short_skus"] + acc["excluded_by_validation"] + acc["loaded"]
    )


def test_a_sku_with_only_missing_weeks_is_excluded():
    raw = pd.concat([consumption(), pd.DataFrame(cons_rows("Z1", "Fam Z", "Group 1", units=0, price=0))])
    _, sales, acc = import_consumption(raw, client_cfg(cfg()), [])
    assert "Z1" not in set(sales["sku"])
    assert acc["missing_weeks"] == N_WEEKS
    assert acc["skus_excluded"] == 2


def test_low_store_weeks_are_flagged_not_dropped_and_threshold_is_config():
    raw = consumption()
    raw.loc[(raw["Ofarm SKU"] == "A1") & (raw["Date"] < week(3)), "# Stores Selling"] = 19
    raw.loc[(raw["Ofarm SKU"] == "A1") & (raw["Date"] == week(3)), "# Stores Selling"] = (
        20  # exactly 20 is fine
    )
    _, sales, acc = import_consumption(raw, client_cfg(cfg()), [])
    a1 = sales[sales["sku"] == "A1"]
    assert len(a1) == N_WEEKS  # nothing dropped
    flagged = a1[a1["flags"].map(lambda f: "V15" in f)]
    assert sorted(flagged["we"]) == [week(0), week(1), week(2)]
    assert acc["low_store_rows"] == 3
    c2 = copy.deepcopy(cfg())
    c2["client"]["consumption"]["min_stores"] = 21
    _, sales2, _ = import_consumption(raw, client_cfg(c2), [])
    assert sales2["flags"].map(lambda f: "V15" in f).sum() > 3


def test_benchmark_column_is_stored_and_sunday_dates_are_not_snapped():
    issues: list = []
    _, sales, _ = import_consumption(consumption(), client_cfg(cfg()), issues)
    assert sales["benchmark_baseline"].notna().all()
    assert not [i for i in issues if i["code"] == "V2"]
    assert {"stores", "benchmark_baseline", "promo_flag", "subcategory"} <= set(sales.columns)


def test_products_have_no_cost_so_roi_is_flagged_not_invented():
    issues: list = []
    products, _, _ = import_consumption(consumption(), client_cfg(cfg()), issues)
    assert products["unit_cogs"].isna().all()
    assert [i["code"] for i in issues if i["code"] == "V12"] == ["V12"]  # one summary line, not one per SKU
    # an optional unit_margin per SKU (a products sheet or CSV) makes the margin usable and clears V12
    issues2: list = []
    products2, _, _ = import_consumption(
        consumption(), client_cfg(cfg()), issues2, margins={"A1": 1.5, "A2": 2.0}
    )
    by = products2.set_index("sku")
    assert by.loc["A1", "unit_margin"] == 1.5 and by.loc["A2", "unit_margin"] == 2.0
    assert np.isnan(by.loc["B1", "unit_margin"])
    assert [i["rows_affected"] for i in issues2 if i["code"] == "V12"] == [1]  # only B1 still lacks a margin


def test_load_unit_margins_reads_a_sku_and_unit_margin_column():
    df = pd.DataFrame({"SKU": ["A1", "A2", "A3", " "], "Unit Margin": [1.5, "2.5", 0, 9]})
    assert load_unit_margins(df) == {"A1": 1.5, "A2": 2.5}  # zero and blank-sku rows ignored
    with pytest.raises(IngestError):
        load_unit_margins(pd.DataFrame({"sku": ["A"]}))


# --------------------------------------------------------------------------- TPM
def test_tpm_filters_account_status_and_type_and_counts_every_row():
    issues: list = []
    rows, acc = import_tpm(tpm(), client_cfg(cfg(), ACCOUNT), issues)
    assert len(rows) == 2 and set(rows["promotion_code"]) == {"P1"}
    assert acc["dropped_other_account"] == 1 and acc["dropped_cancelled"] == 1 and acc["dropped_type"] == 1
    assert acc["input"] == 5


@pytest.mark.parametrize("column", ["From Account Name", "To Account Name", "Direct To Account"])
def test_tpm_account_can_be_in_any_of_the_three_columns(column):
    raw = pd.DataFrame([tpm_row("P9", **{"From Account Name": "Other", column: ACCOUNT.lower() + " "})])
    rows, _ = import_tpm(raw, client_cfg(cfg(), ACCOUNT), [])
    assert len(rows) == 1


def test_tpm_performance_types_map_to_engine_tactics():
    raw = pd.DataFrame(
        [tpm_row("A", ptype="TPR"), tpm_row("B", ptype="Display"), tpm_row("C", ptype="Feature & Display")]
    )
    rows, _ = import_tpm(raw, client_cfg(cfg(), ACCOUNT), [])
    assert dict(zip(rows["promotion_code"], rows["tactic"], strict=True)) == {
        "A": "TPR",
        "B": "Display",
        "C": "Feature+Display",
    }


def test_tpm_window_is_retail_dates_else_allowance_dates():
    a = tpm_row("A")
    b = tpm_row("B", **{"Retail Event Start Date": None, "Retail Event End Date": None})
    b["Allowance Start Date"], b["Allowance End Date"] = date(2023, 5, 1), date(2023, 5, 7)
    rows, _ = import_tpm(pd.DataFrame([a, b]), client_cfg(cfg(), ACCOUNT), [])
    by = rows.set_index("promotion_code")
    assert by.loc["A", "window_source"] == "retail"
    assert (by.loc["B", "window_source"], by.loc["B", "start"]) == ("allowance", date(2023, 5, 1))


def test_tpm_row_without_any_window_is_excluded_and_counted():
    raw = pd.DataFrame(
        [
            tpm_row("A"),
            tpm_row(
                "B",
                **{
                    k: None
                    for k in [
                        "Retail Event Start Date",
                        "Retail Event End Date",
                        "Allowance Start Date",
                        "Allowance End Date",
                    ]
                },
            ),
        ]  # fmt: skip
    )
    issues: list = []
    rows, acc = import_tpm(raw, client_cfg(cfg(), ACCOUNT), issues)
    assert len(rows) == 1 and acc["dropped_no_window"] == 1
    assert any(i["code"] == "T2" and i["handling"] == "exclude_row" for i in issues)


def test_tpm_depth_is_one_minus_promoted_over_everyday():
    raw = pd.DataFrame(
        [
            tpm_row("A", **{"Retail Event Everyday Price": 5.0, "Retail Event Promoted Price": 4.0}),
            tpm_row("B", **{"Retail Event Promoted Price": np.nan}),
            tpm_row("C", **{"Retail Event Promoted Price": 6.0}),  # promoted above everyday: not a discount
        ]
    )
    rows, _ = import_tpm(raw, client_cfg(cfg(), ACCOUNT), [])
    d = rows.set_index("promotion_code")["depth"]
    assert d["A"] == pytest.approx(0.2)
    assert np.isnan(d["B"]) and np.isnan(d["C"])


def test_tpm_spend_is_actual_else_le_else_forecast_and_records_which():
    raw = pd.DataFrame(
        [
            tpm_row("A"),
            tpm_row("B", **{"Allowance Spend Actual": np.nan}),
            tpm_row("C", **{"Allowance Spend Actual": np.nan, "Allowance Spend LE": np.nan}),
            tpm_row(
                "D", **{"Allowance Spend Actual": 0, "Allowance Spend LE": np.nan}
            ),  # zero = not available
            tpm_row(
                "E",
                **{
                    "Allowance Spend Actual": np.nan,
                    "Allowance Spend LE": np.nan,
                    "Allowance Spend Forecast": np.nan,
                },
            ),  # fmt: skip
        ]
    )
    rows, acc = import_tpm(raw, client_cfg(cfg(), ACCOUNT), [])
    r = rows.set_index("promotion_code")
    assert (r.loc["A", "spend"], r.loc["A", "spend_basis"]) == (1000.0, "actual")
    assert (r.loc["B", "spend"], r.loc["B", "spend_basis"]) == (900.0, "le")
    assert (r.loc["C", "spend"], r.loc["C", "spend_basis"]) == (800.0, "forecast")
    assert (r.loc["D", "spend"], r.loc["D", "spend_basis"]) == (800.0, "forecast")
    assert np.isnan(r.loc["E", "spend"]) and r.loc["E", "spend_basis"] == "missing"
    assert acc["spend_basis"]["missing"] == 1


def test_tpm_never_uses_rate_times_units_and_marks_lump_sum_rows():
    low, high = tpm_row("A", Rate=0.01), tpm_row("A", Rate=999.0)
    for r in (low, high):
        r["Rate Type"] = "Lump Sum"
    a, _ = import_tpm(pd.DataFrame([low]), client_cfg(cfg(), ACCOUNT), [])
    b, _ = import_tpm(pd.DataFrame([high]), client_cfg(cfg(), ACCOUNT), [])
    assert a["spend"].iloc[0] == b["spend"].iloc[0] == 1000.0  # the rate is irrelevant
    assert a["is_lump_sum"].iloc[0]


def test_person_columns_never_leave_the_importer():
    data, _ = build()
    people = {"Jane Doe", "John Roe", "Ann Poe", "Max Moe"}
    frames = [data.tpm, data.event_meta, data.promotions, data.products, data.sales]
    for f in frames:
        for c in f.columns:
            assert c not in {"Owner", "Created By", "Last Modified By", "Next Approver"}
            assert not (f[c].astype(str).isin(people)).any()


# --------------------------------------------------------------------------- events
def test_one_event_per_run_of_consecutive_promo_weeks_per_sku():
    raw = pd.DataFrame(
        cons_rows("A1", "Fam A", "G", promo_weeks={5, 6, 7, 12, 20, 21}, units=100)
        + cons_rows("A2", "Fam A", "G", promo_weeks={5}, units=100)
    )
    data, _ = build_client_data(raw, tpm(), cfg(), ACCOUNT)
    ev = data.event_meta
    a1 = ev[ev["sku"] == "A1"].sort_values("start")
    assert list(a1["n_weeks"]) == [3, 1, 2]
    assert list(a1["start"]) == [week(5) - timedelta(days=6), week(12) - timedelta(days=6),
                                 week(20) - timedelta(days=6)]  # fmt: skip
    assert len(ev) == 4 and data.counts["events"] == 4
    assert len(data.promotions) == 4


def test_events_attach_to_the_same_family_tpm_window_and_split_spend_by_units():
    data, _ = build()
    ev = data.event_meta.set_index("sku")
    assert data.counts["events"] == 3 and data.counts["matched_to_tpm"] == 2
    assert ev.loc["A1", "promotion_key"] == ev.loc["A2", "promotion_key"] == "P1"
    # P1 spend = 1000 actual + 200 LE lump sum = 1200, split by event-week units (A1: 400, A2: 1200)
    assert ev.loc["A1", "trade_spend"] == pytest.approx(1200 * 400 / 1600)
    assert ev.loc["A2", "trade_spend"] == pytest.approx(1200 * 1200 / 1600)
    assert ev["trade_spend"].dropna().sum() == pytest.approx(1200)
    assert ev.loc["A1", "fixed_fee"] == pytest.approx(200 * 400 / 1600)  # the lump-sum part is a fixed fee
    assert ev.loc["A1", "spend_basis"] == "actual,le"
    assert ev.loc["A1", "depth"] == pytest.approx(0.2)
    assert ev.loc["A1", "tactic"] == "TPR"  # the largest-spend row decides the tactic


def test_unmatched_events_are_tactic_unknown_with_missing_spend_never_zero():
    data, _ = build()
    b1 = data.promotions.set_index("sku").loc["B1"]
    assert b1["tactic"] == "Unknown"
    assert np.isnan(b1["trade_spend"]) and np.isnan(b1["depth"])
    assert "T5" in b1["flags"]
    assert data.counts["unmatched"] == 1


def test_tpm_window_must_cover_at_least_four_days_of_a_week():
    def count(start_offset_days):
        # window ends Sunday of week 11; starts so that it covers N days of week 10 and all of week 11
        raw = pd.DataFrame(cons_rows("A1", "Fam A", "G", promo_weeks={10}, units=100))
        start = week(10) - timedelta(days=start_offset_days)  # week 10 ends on week(10)
        t = pd.DataFrame([tpm_row("P1", start=start, end=week(10))])
        data, _ = build_client_data(raw, t, cfg(), ACCOUNT)
        return data.counts["matched_to_tpm"]

    assert count(3) == 1  # covers 4 days of the week: attaches
    assert count(2) == 0  # covers 3 days: does not
    assert count(10) == 1


def test_tpm_promotions_with_no_promo_weeks_are_counted_with_a_reason():
    t = pd.concat(
        [
            tpm(),
            pd.DataFrame(
                [
                    tpm_row("PF", family="Fam Nowhere"),
                    tpm_row("PL", start=date(2020, 1, 1), end=date(2020, 1, 7)),
                ]
            ),
        ]
    )
    data, _ = build_client_data(consumption(), t, cfg(), ACCOUNT)
    assert data.counts["tpm_promotions_with_no_promo_weeks"] == 2
    assert data.counts["tpm_no_promo_weeks_why"] == {
        "family_not_in_consumption": 1,
        "window_outside_consumption_dates": 1,
        "in_range_but_no_promo_week": 0,
    }


def test_promotion_with_no_visible_price_cut_is_kept_with_a_warning():
    rows = cons_rows("A1", "Fam A", "G", promo_weeks={10, 11}, units=100)
    for r in rows:
        r["Avg Price"] = 5.0  # shelf price never moves
    data, _ = build_client_data(pd.DataFrame(rows), tpm(), cfg(), ACCOUNT)
    assert len(data.promotions) == 1  # kept
    v17 = [i for i in data.issues if i["code"] == "V17"]
    assert len(v17) == 1 and v17[0]["severity"] == "warning"
    assert "V17" in data.promotions["flags"].iloc[0]


def test_promotion_with_a_visible_price_cut_has_no_v17():
    data, _ = build()
    assert not [i for i in data.issues if i["code"] == "V17"]


# --------------------------------------------------------------------------- engine + benchmark
def test_engine_runs_on_client_data_and_roi_is_na_without_a_unit_cost():
    data, ccfg = build()
    res = run_engine(data.products, data.sales, data.promotions, ccfg)
    assert len(res.events) == 3
    assert (res.events["verdict"] == "n/a").all()
    ev = res.events.set_index("sku")
    assert ev.loc["A1", "trade_spend"] == pytest.approx(300.0)  # explicit TPM spend, not rate x units
    assert ev.loc["A1", "depth"] == pytest.approx(0.2)
    assert np.isnan(ev.loc["B1", "trade_spend"]) and ev.loc["B1", "depth_band"] == "n/a"


def test_engine_never_reads_the_benchmark_baseline():
    data, ccfg = build()
    r1 = run_engine(data.products, data.sales, data.promotions, ccfg)
    scrambled = data.sales.copy()
    scrambled["benchmark_baseline"] = np.random.default_rng(0).uniform(1, 9999, len(scrambled))
    r2 = run_engine(data.products, scrambled, data.promotions, ccfg)
    pd.testing.assert_frame_equal(r1.baseline, r2.baseline)
    pd.testing.assert_frame_equal(r1.events, r2.events)


def test_benchmark_wape_overall_and_by_store_count():
    data, ccfg = build()
    res = run_engine(data.products, data.sales, data.promotions, ccfg)
    sales = data.sales.copy()
    promo = res.baseline[res.baseline["is_promo"]].rename(columns={"week_ending": "we"})
    # benchmark = 1.1 x our baseline in every promo week -> WAPE = 0.1 / 1.1
    key = sales.set_index(["sku", "retailer", "we"]).index
    ours = promo.set_index(["sku", "retailer", "we"])["baseline_units"]
    sales["benchmark_baseline"] = [ours.get(k, 100.0) * 1.1 for k in key]
    out = benchmark_wape(res.baseline, sales, ccfg)
    assert out["overall"]["wape"] == pytest.approx(0.1 / 1.1)
    assert out["overall"]["weeks"] == 5  # A1 x2, A2 x2, B1 x1
    assert out["stores_ge_100"]["weeks"] == 5
    # two A1 promo weeks drop below 100 stores: they leave the subset but stay in the overall figure
    sales.loc[(sales["sku"] == "A1") & sales["promo_flag"], "stores"] = 50
    out = benchmark_wape(res.baseline, sales, ccfg)
    assert out["overall"]["weeks"] == 5 and out["stores_ge_100"]["weeks"] == 3


def test_benchmark_wape_with_no_promo_weeks_is_nan_not_a_crash():
    data, ccfg = build()
    res = run_engine(data.products, data.sales, data.promotions.iloc[0:0], ccfg)
    out = benchmark_wape(res.baseline, data.sales, ccfg)
    assert out["overall"]["weeks"] == 0 and np.isnan(out["overall"]["wape"])
