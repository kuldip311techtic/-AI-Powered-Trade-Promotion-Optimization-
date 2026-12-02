import collections
from pathlib import Path

import pandas as pd
import pytest

from app.config import default_config
from app.engine import ingest as eng

ROOT = Path(__file__).resolve().parents[2]

CFG = default_config()


@pytest.mark.parametrize("split", ["dev", "test"])
def test_all_planted_issues_found_and_nothing_silently_dropped(split, dev_files, test_files):
    files = dev_files if split == "dev" else test_files
    r = eng.validate_and_normalize(eng.read_tables(files, CFG), CFG)
    for kind, a in r.accounting.items():
        assert a["input"] == a["loaded"] + a["excluded"], kind
    truth = pd.read_csv(
        ROOT / "data" / split / "truth" / "issues_truth.csv"
    )  # test-only: tests may read truth
    expected = set(zip(truth["code"], truth["locator"], strict=False))
    found = {(i["code"], i["locator"]) for i in r.issues}
    assert expected <= found, sorted(expected - found)


def test_xlsx_workbook_equals_csvs(dev_files):
    a = eng.validate_and_normalize(eng.read_tables(dev_files, CFG), CFG)
    wb = [("workbook.xlsx", (ROOT / "data" / "dev" / "workbook.xlsx").read_bytes())]
    b = eng.validate_and_normalize(eng.read_tables(wb, CFG), CFG)
    assert a.accounting == b.accounting
    assert collections.Counter(i["code"] for i in a.issues) == collections.Counter(
        i["code"] for i in b.issues
    )


def test_messy_demo_is_mapped_and_flagged():
    wb = [("messy_workbook.xlsx", (ROOT / "data" / "demo" / "messy_workbook.xlsx").read_bytes())]
    r = eng.validate_and_normalize(eng.read_tables(wb, CFG), CFG)
    codes = collections.Counter(i["code"] for i in r.issues)
    assert codes["V1"] == 1 and codes["V2"] == 1 and codes["V3"] == 2
    assert r.accounting["sales"]["excluded"] == 3


def test_tactics_normalized(dev_files):
    r = eng.validate_and_normalize(eng.read_tables(dev_files, CFG), CFG)
    assert set(r.promotions["tactic"]) <= set(CFG["ingestion"]["tactics"])
    assert (r.promotions.loc[r.promotions["flags"].map(lambda f: "V11" in f), "tactic"] == "Other").all()


def test_stockout_not_confused_with_post_promo_dip(dev_files):
    r = eng.validate_and_normalize(eng.read_tables(dev_files, CFG), CFG)
    assert sum(1 for i in r.issues if i["code"] == "V6") == 4


def test_missing_table_and_bad_file_are_clear_errors():
    with pytest.raises(eng.IngestError, match="could not find"):
        eng.read_tables(
            [("sales.csv", b"week_ending,sku,retailer,units,avg_price\n2023-01-07,A,B,1,1\n")], CFG
        )
    with pytest.raises(eng.IngestError, match="unsupported"):
        eng.read_tables([("notes.txt", b"hi")], CFG)
    with pytest.raises(eng.IngestError, match="exceeds"):
        eng.read_tables([("big.csv", b"x" * (51 * 1024 * 1024))], CFG)


def test_promo_week_alignment_majority_days():
    from datetime import date

    # Sunday 2023-01-01 .. Saturday 2023-01-07 is one full week ending 2023-01-07
    assert eng.promo_weeks(date(2023, 1, 1), date(2023, 1, 7), CFG) == [date(2023, 1, 7)]
    assert eng.promo_weeks(date(2023, 1, 4), date(2023, 1, 7), CFG) == [date(2023, 1, 7)]  # 4 days counts
    assert eng.promo_weeks(date(2023, 1, 5), date(2023, 1, 7), CFG) == []  # 3 days does not
    assert (
        eng.promo_weeks(date(2023, 1, 1), date(2023, 1, 18), CFG)
        == [date(2023, 1, 7), date(2023, 1, 14), date(2023, 1, 21)][:3]
    )
