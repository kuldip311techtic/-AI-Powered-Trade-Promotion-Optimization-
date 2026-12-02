import hashlib
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import generate_data as gen  # noqa: E402

REAL_NAMES = [
    "walmart",
    "kroger",
    "costco",
    "target",
    "albertsons",
    "publix",
    "safeway",
    "sam's club",
    "kellogg",
    "general mills",
    "nature valley",
    "goldfish",
    "cheez",
    "annie",
    "welch",
    "kind bar",
    "clif",
    "pepperidge",
    "fruit roll",
    "gushers",
    "pirate",
]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("gen")
    P = gen.load_priors()
    summaries = {n: gen.write_split(n, s, out, P) for n, s in gen.SPLITS.items()}
    return out, summaries


def digest(d: Path):
    h = hashlib.sha256()
    for f in sorted(d.rglob("*.csv")):
        h.update(f.read_bytes())
    return h.hexdigest()


def test_deterministic(built, tmp_path):
    out, _ = built
    P = gen.load_priors()
    gen.write_split("dev", 1, tmp_path, P)
    assert digest(tmp_path / "dev") == digest(out / "dev")


@pytest.mark.parametrize("split", ["dev", "test"])
def test_shape(built, split):
    out, summ = built
    s = summ[split]
    products = pd.read_csv(out / split / "products.csv")
    valid = products[products["list_price"].notna() & (products["unit_cogs"] < products["list_price"])]
    assert len(valid) == 18
    assert valid["subcategory"].value_counts().to_dict() == {
        "Fruit Snacks": 5,
        "Granola Bars": 5,
        "Cheese Crackers": 4,
        "Veggie Puffs": 4,
    }
    sales = pd.read_csv(out / split / "sales.csv")
    assert set(sales["retailer"]) == {"Mass A", "Grocery B", "Grocery C", "Club D"}
    assert s["n_weeks"] == 104 and s["sales_rows_clean"] == 18 * 4 * 104
    assert 7400 <= s["sales_rows_in_file"] <= 7600
    assert 150 <= s["n_events"] <= 200
    base = pd.read_csv(out / split / "truth" / "baseline_truth.csv")
    weeks = pd.to_datetime(base["week_ending"]).drop_duplicates()
    assert len(weeks) == 104 and (weeks.dt.day_of_week == 5).all()


def test_planted_counts_identical_across_splits(built):
    _, summ = built
    plan = gen.load_priors()["issues_plan"]
    for split in ("dev", "test"):
        assert summ[split]["issues_by_code"] == plan
        assert summ[split]["n_issues"] == sum(plan.values()) >= 28
    assert set(plan) == {f"V{i}" for i in range(1, 13)}


def test_every_planted_case_present(built):
    _, summ = built
    for s in summ.values():
        assert s["cannibal_pairs"] > 0
        assert s["events_dip_ge_25pct_of_gross"] > 0
        assert s["events_cannibal_ge_30pct_of_gross"] > 0
        assert s["events_less_than_4_weeks_apart"] > 0
        assert s["series_with_acv_step"] > 0 and s["series_with_regular_price_step"] > 0
        assert set(s["events_by_tactic"]) == {"TPR", "Feature", "Display", "Feature+Display", "BOGO", "Other"}
        assert set(s["events_by_verdict"]) == {"Strong", "Profitable", "Loser"}


def test_dev_and_test_drawn_separately(built):
    out, summ = built
    assert summ["dev"]["parameter_draws"] != summ["test"]["parameter_draws"]
    a = pd.read_csv(out / "dev" / "truth" / "events_truth.csv")
    b = pd.read_csv(out / "test" / "truth" / "events_truth.csv")
    assert not (set(a["event_code"]) & set(b["event_code"]))
    pa, pb = pd.read_csv(out / "dev" / "products.csv"), pd.read_csv(out / "test" / "products.csv")
    assert not (set(pa["sku"]) & set(pb["sku"])) or len(set(pa["sku"]) & set(pb["sku"])) < 5


def test_no_hints_in_codes_or_names(built):
    out, _ = built
    for split in ("dev", "test"):
        promos = pd.read_csv(out / split / "promotions.csv")
        assert promos["event_code"].str.fullmatch(r"PR-\d{6}").all()
        assert promos["event_code"].is_unique
        truth = pd.read_csv(out / split / "truth" / "events_truth.csv")
        merged = truth.assign(n=truth["event_code"].str[3:].astype(int))
        assert abs(merged["n"].corr(merged["roi"], method="spearman")) < 0.25
        assert abs(merged["n"].corr(merged["lift_pct"], method="spearman")) < 0.25
        for f in ("sales.csv", "promotions.csv", "products.csv"):
            text = (out / split / f).read_text().lower()
            assert not any(n in text for n in REAL_NAMES), f
            assert not re.search(
                r"unknown|invalid|dummy|test|planted|bad|error", text.replace("tactic", "")
            ), f


def test_truth_is_independent_and_internally_consistent(built):
    out, _ = built
    src = (ROOT / "scripts" / "generate_data.py").read_text()
    assert not re.search(r"^\s*(from|import)\s+app\b", src, re.M) and "backend" not in src
    t = pd.read_csv(out / "dev" / "truth" / "events_truth.csv")
    net = t["gross_incremental_units"] - t["cannibalized_units"] - t["post_promo_dip_units"]
    assert np.allclose(net, t["net_units"], atol=0.01)
    roi = (t["incremental_margin"] - t["trade_spend"]) / t["trade_spend"]
    assert np.allclose(roi, t["roi"], atol=2e-3)
    spend = t["discount_per_unit"] * t["promo_week_units"] + t["fixed_fee"]
    assert np.allclose(spend, t["trade_spend"], atol=0.02)
    c = pd.read_csv(out / "dev" / "truth" / "cannibal_truth.csv")
    assert np.allclose(
        c.groupby("event_code")["cannibalized_units"].sum().reindex(t["event_code"]).fillna(0).values,
        t["cannibalized_units"].values,
        atol=0.01,
    )


def test_events_respect_gap_so_dip_window_is_clean(built):
    out, _ = built
    t = pd.read_csv(out / "dev" / "truth" / "events_truth.csv")
    for _, g in t.groupby(["sku", "retailer"]):
        g = g.sort_values("start_week_ending")
        s, e = pd.to_datetime(g["start_week_ending"]).tolist(), pd.to_datetime(g["end_week_ending"]).tolist()
        assert all((s[i + 1] - e[i]).days >= 21 for i in range(len(g) - 1))


def test_messy_demo_workbook_exists():
    x = pd.read_excel(ROOT / "data" / "demo" / "messy_workbook.xlsx", sheet_name=None)
    assert set(x) == {"Weekly Sales", "Promo Events", "Product Master"}
    assert "UPC/Item" in x["Weekly Sales"].columns and "week_ending" not in x["Weekly Sales"].columns


def test_workbook_matches_csvs():
    for split in ("dev", "test"):
        d = ROOT / "data" / split
        x = pd.read_excel(d / "workbook.xlsx", sheet_name=None, dtype=str)
        assert list(x) == ["Sales", "Promotions", "Products"]
        assert len(x["Sales"]) == len(pd.read_csv(d / "sales.csv"))
