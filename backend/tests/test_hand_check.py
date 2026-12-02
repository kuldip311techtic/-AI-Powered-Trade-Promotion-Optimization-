"""Hand-check workbook: it must be live formulas over raw inputs, and `evaluate` must catch an engine
that disagrees with it."""

import copy

import openpyxl
import pytest

from eval import hand_check as H


@pytest.fixture(scope="module")
def formulas():
    return openpyxl.load_workbook(H.WORKBOOK)


@pytest.fixture(scope="module")
def cached():
    return openpyxl.load_workbook(H.WORKBOOK, data_only=True)


@pytest.fixture(scope="module")
def runs():
    main = H.run_pipeline("test")
    fx = H.read_fixture()
    fallback = H.run_pipeline("test", files=H.trim_series_files(H.read_split_files("test"), **fx))
    return main, fallback


def event_sheets(wb):
    return [n for n in wb.sheetnames if n[0] == "E" and n[1].isdigit() and "fallback" not in n]


def test_five_events_with_the_required_cases(cached):
    sheets = event_sheets(cached)
    assert len(sheets) == 5
    s = cached["Summary"]
    rows = {}
    for r in range(H.SUMMARY_FIRST_ROW, s.max_row + 1):
        if s.cell(r, 1).value:
            rows.setdefault(s.cell(r, 1).value, {})[s.cell(r, 2).value] = s.cell(r, 3).value
    assert len(rows) == 5
    tactics = [cached[n]["B7"].value for n in sheets]
    assert "BOGO" in tactics
    bogo = next(n for n in sheets if cached[n]["B7"].value == "BOGO")
    assert cached[bogo]["H15"].value == "Loser"
    assert any(v["Cannibalized units"] > 0 for v in rows.values())
    assert any(v["Post-promo dip units"] > 0 for v in rows.values())
    assert "E4_fallback_calc" in cached.sheetnames


def test_every_derived_number_is_a_formula(formulas):
    for n in event_sheets(formulas):
        ws = formulas[n]
        for ref in ("B14", "E13") + tuple(f"H{r}" for r in range(5, 16)):
            assert str(ws[ref].value).startswith("="), f"{n}!{ref} is a pasted value, not a formula"
        r0, r1 = ws["B16"].value, ws["B17"].value
        for r in range(r0, r1 + 1):  # per-week derived columns
            for col in "FGHIJKL":
                assert str(ws[f"{col}{r}"].value).startswith("="), f"{n}!{col}{r}"
    s = formulas["Summary"]
    for r in range(H.SUMMARY_FIRST_ROW, s.max_row + 1):
        if s.cell(r, 1).value:
            assert str(s.cell(r, 3).value).startswith("=") and "!" in str(s.cell(r, 3).value), (
                "Summary workbook column must reference the event sheet formulas"
            )
    fb = formulas["E4_fallback_calc"]
    assert any(
        "MEDIAN(" in str(c.value) for row in fb.iter_rows(min_row=6, max_row=6) for c in row if c.value
    )
    assert any(str(c.value).startswith("=") and "SMALL(" in str(c.value) for c in fb[10] if c.value)
    assert (
        str(formulas[[n for n in event_sheets(formulas) if n.startswith("E4_")][0]]["E21"].value)
        .lstrip("=")
        .startswith(("E4_fallback_calc!", "'E4_fallback_calc'!"))
    )


def test_committed_values_match_the_live_engine(cached, runs):
    """No LibreOffice needed: the formula values cached in the committed workbook equal what the engine
    produces now."""
    main, fallback = runs
    s = cached["Summary"]
    seen = 0
    for r in range(H.SUMMARY_FIRST_ROW, s.max_row + 1):
        code = s.cell(r, 1).value
        if not code:
            continue
        src = fallback if s.cell(r, H.SUMMARY_COLS["dataset"]).value == H.DATASET_FALLBACK else main
        key = next(k for k, label in H.METRICS if label == s.cell(r, 2).value)
        ev = H._engine_value(src["events"].set_index("event_code").loc[code], key)
        wv = s.cell(r, 3).value
        assert (wv == ev) if key == "verdict" else H._close(float(wv), ev, 0.01, 0.01), (code, key, wv, ev)
        seen += 1
    assert seen == 50


@pytest.mark.skipif(H.find_libreoffice() is None, reason="LibreOffice is the calc engine of the hand-check")
def test_evaluate_passes_on_the_real_engine_and_fails_on_a_wrong_one(runs, tmp_path):
    main, fallback = runs
    good = H.evaluate(main, fallback, compared_out=tmp_path / "good.xlsx")
    assert good["status"] == "PASS", good["mismatches"] + good["input_mismatches"]
    assert good["n_metrics_checked"] == 50 and good["n_metrics_passed"] == 50
    assert {e["baseline_method"] for e in good["events"]} == {"regression", "fallback_median"}

    bad = copy.deepcopy(main)
    ev = bad["events"]
    i = ev.index[ev["event_code"] == good["events"][0]["event"]][0]
    ev.loc[i, "post_promo_dip_units"] += 50.0  # an engine bug: dip too large
    ev.loc[i, "roi"] = ev.loc[i, "roi"] * 0.5
    res = H.evaluate(bad, fallback, compared_out=tmp_path / "bad.xlsx")
    assert res["status"] == "FAIL"
    assert {m["metric"] for m in res["mismatches"]} >= {"dip", "roi"}
