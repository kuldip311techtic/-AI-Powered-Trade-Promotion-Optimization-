"""Scorecard AI readout: facts, checker, template, LLM flow (stub transport), API, schema upgrade."""

import copy
import json

import pytest
from sqlalchemy import create_engine, inspect, text
from test_api_pipeline_eval import client, upload  # noqa: F401  (fixtures/helpers shared with the flow tests)
from test_scorecard import scorecard

from app.config import default_config
from app.db import tenant as T
from app.db.models import LLMCall
from app.db.session import add_missing_columns
from app.engine import scorecard_readout as R
from app.llm import LLMResponse
from app.services import scorecard as svc

pytestmark = pytest.mark.scorecard


def setup(margin_pct=None):
    def f(c):
        c["scorecard"]["margin_pct"] = margin_pct
        return c

    _, ccfg, sc = scorecard(f)
    facts = R.results_facts(sc.results, ccfg)
    names = R.names_for(sc.results, ccfg)
    return sc.results, ccfg, facts, names


def good(results, ccfg, facts):
    return R.template_readout(results, facts, ccfg)


def check(out, results, ccfg, facts, names):
    return R.check_readout(out, facts, names, results, ccfg)


# --------------------------------------------------------------------------- facts
def test_every_number_in_the_summary_and_cuts_is_a_fact_with_a_display_value():
    results, ccfg, facts, _ = setup()
    assert facts["sum:n_events"]["value"] == 3
    assert facts["cut:tactic:TPR:n_events"]["value"] == 2
    assert facts["cut:depth_band:15-25%:avg_lift_pct"]["unit"] == "pct"
    assert "sum:roi" not in facts and "cut:tactic:TPR:avg_roi" not in facts  # null ROI is never a fact
    assert facts["qa:min_clean_weeks"]["value"] == 26
    for c in results["caveats"]:
        assert all(f in facts for f in c["fact_ids"]), c["id"]


def test_llm_input_has_displays_and_caveats_but_no_raw_rows():
    results, ccfg, facts, names = setup()
    payload = R.llm_input(results, facts, names, ccfg)
    text_ = json.dumps(payload)
    assert payload["ranking_basis"] == "incremental_units_and_lift" and payload["roi_available"] is False
    assert {c["caveat_id"] for c in payload["caveats"]} == {c["id"] for c in results["caveats"]}
    assert payload["cuts"]["by_tactic"][0]["metrics"]["avg_lift_pct"]["display"].endswith("%")
    assert "event_code" not in text_ and "baseline_units" not in text_
    assert "cannibal" not in text_.lower()


# --------------------------------------------------------------------------- template + checker
@pytest.mark.parametrize("margin_pct", [None, 0.4])
def test_template_readout_is_grounded_and_has_the_required_shape(margin_pct):
    results, ccfg, facts, names = setup(margin_pct)
    out = good(results, ccfg, facts)
    assert check(out, results, ccfg, facts, names) == []
    assert 3 <= len(out.takeaways) <= 4 and 2 <= len(out.try_next) <= 3
    assert {c.caveat_id for c in out.caveats} == {c["id"] for c in results["caveats"]}
    full = json.dumps(out.model_dump()).lower()
    for banned in ("forecast", "will deliver", "wape", "cannibal"):
        assert banned not in full
    assert ("return on trade spend" in full) == (margin_pct is not None) or margin_pct is None


def mutate(out, **kw):
    d = out.model_dump()
    d.update(kw)
    return R.ReadoutOut.model_validate(d)


def test_checker_rejects_numbers_not_in_a_cited_fact():
    results, ccfg, facts, names = setup()
    out = good(results, ccfg, facts)
    bad = mutate(
        out,
        headline={
            "text": "3 promotions sold 12,345 extra units, a lift of 99.9%.",
            "fact_ids": ["sum:n_events"],
        },
    )
    errs = check(bad, results, ccfg, facts, names)
    assert any("12,345" in e for e in errs) and any("99.9%" in e for e in errs)


def test_checker_rejects_forecasts_jargon_causes_and_missing_facts():
    results, ccfg, facts, names = setup()
    out = good(results, ccfg, facts)
    t = out.takeaways[0].model_dump()
    cases = {
        "forecast wording": "This will increase sales next quarter.",
        "jargon": "The WAPE of the regression is low.",
        "causal claim": "TPR won because shoppers like it.",
    }
    for key, txt in cases.items():
        bad = mutate(out, takeaways=[{**t, "text": txt}, *[x.model_dump() for x in out.takeaways[1:]]])
        errs = check(bad, results, ccfg, facts, names)
        assert any(key in e for e in errs), (key, errs)
    nofacts = mutate(out, takeaways=[{**t, "fact_ids": []}, *[x.model_dump() for x in out.takeaways[1:]]])
    assert any("cites no facts" in e for e in check(nofacts, results, ccfg, facts, names))
    unknown = mutate(
        out, takeaways=[{**t, "fact_ids": ["nope"]}, *[x.model_dump() for x in out.takeaways[1:]]]
    )
    assert any("unknown fact_ids" in e for e in check(unknown, results, ccfg, facts, names))


def test_checker_rejects_unknown_names_wrong_counts_and_dropped_caveats():
    results, ccfg, facts, names = setup()
    out = good(results, ccfg, facts)
    t = [x.model_dump() for x in out.takeaways]
    bad = mutate(
        out, takeaways=[{**t[0], "text": "Walmart sold the most.", "fact_ids": t[0]["fact_ids"]}, *t[1:]]
    )
    assert any("Walmart" in e for e in check(bad, results, ccfg, facts, names))
    assert any(
        "takeaways: need" in e for e in check(mutate(out, takeaways=t[:1]), results, ccfg, facts, names)
    )
    assert any(
        "caveats: must carry" in e for e in check(mutate(out, caveats=[]), results, ccfg, facts, names)
    )


def test_jargon_must_be_explained_in_plain_words():
    results, ccfg, facts, names = setup()
    c2 = copy.deepcopy(ccfg)
    out = mutate(
        good(results, ccfg, facts),
        headline={"text": "3 promotions had an ROI worth noting.", "fact_ids": ["sum:n_events"]},
        takeaways=[{"text": "TPR ranked first.", "fact_ids": ["cut:tactic:TPR:n_events"]}] * 3,
        try_next=[{"text": "Try TPR again.", "fact_ids": ["cut:tactic:TPR:n_events"]}] * 2,
        caveats=[
            {"caveat_id": c["id"], "text": "Treat this with care.", "fact_ids": []}
            for c in results["caveats"]
        ],
    )
    assert any("'roi' is used but never explained" in e for e in check(out, results, c2, facts, names))


# --------------------------------------------------------------------------- service (stub transport)
def stub(responses, seen):
    it = iter(responses)

    def transport(model, temperature, max_tokens, system, user):
        seen.append({"temperature": temperature, "system": system, "user": user})
        return LLMResponse(next(it), 100, 50)

    return transport


def run_service(db, results, ccfg, responses, seen):
    return svc.generate_readout(db, ccfg, None, results, T.current_tenant_id(), stub(responses, seen))


def test_prompt_lives_in_a_versioned_file():
    p = svc.load_prompt(default_config())
    assert p["version"] == "scorecard_v1"
    assert (
        "never forecast" in p["system"]
        and "caveat_id" in p["output_format"]
        and "failed these checks" in p["retry_prefix"]
    )


def test_grounded_llm_output_is_used_and_logged_in_full(db):
    results, ccfg, facts, _ = setup()
    reply = json.dumps(good(results, ccfg, facts).model_dump())
    seen: list = []
    out = run_service(db, results, ccfg, [reply], seen)
    assert out["source"] == "llm" and out["grounding_ok"] and out["attempts"] == 1
    assert out["prompt_version"] == "scorecard_v1" and seen[0]["temperature"] == 0.2
    row = db.query(LLMCall).one()
    assert row.purpose == "scorecard_readout" and row.temperature == 0.2 and row.status == "ok"
    assert row.response_text == reply
    assert "[prompt scorecard_v1]" in row.prompt_text and seen[0]["system"] in row.prompt_text
    assert seen[0]["user"] in row.prompt_text  # the full user prompt, with the facts, is stored


def test_one_retry_with_the_errors_then_success(db):
    results, ccfg, facts, _ = setup()
    bad = json.dumps(
        {
            **good(results, ccfg, facts).model_dump(),
            "headline": {"text": "Sales hit 77,777 units.", "fact_ids": ["sum:n_events"]},
        }
    )
    ok = json.dumps(good(results, ccfg, facts).model_dump())
    seen: list = []
    out = run_service(db, results, ccfg, [bad, ok], seen)
    assert out["source"] == "llm" and out["attempts"] == 2
    assert "failed these checks" in seen[1]["user"] and "77,777" in seen[1]["user"]
    assert db.query(LLMCall).count() == 2


def test_two_failures_fall_back_to_the_template(db):
    results, ccfg, facts, _ = setup()
    bad = json.dumps(
        {
            **good(results, ccfg, facts).model_dump(),
            "headline": {"text": "Sales hit 77,777 units.", "fact_ids": ["sum:n_events"]},
        }
    )
    out = run_service(db, results, ccfg, [bad, bad], [])
    assert out["source"] == "template" and out["grounding_ok"] and out["attempts"] == 2
    assert any("template readout" in n for n in out["notes"])


def test_invalid_json_and_no_key_fall_back_to_the_template(db):
    results, ccfg, facts, _ = setup()
    out = run_service(db, results, ccfg, ["not json", "still not json"], [])
    assert out["source"] == "template"
    assert db.query(LLMCall).filter_by(status="invalid_json").count() == 2
    nokey = svc.generate_readout(db, ccfg, None, results, T.current_tenant_id(), None)  # no transport, no key
    assert nokey["source"] == "template" and nokey["attempts"] == 0


def test_no_events_means_no_llm_call(db):
    results, ccfg, facts, _ = setup()
    empty = {
        **results,
        "summary": {**results["summary"], "n_events": 0},
        "events": [],
        "caveats": [
            {
                "id": "no_events",
                "text": "No promotions were found in this data, so there is nothing to score.",
                "fact_ids": [],
            }
        ],
    }
    out = run_service(db, empty, ccfg, [], [])
    assert out["source"] == "template" and out["takeaways"] == [] and db.query(LLMCall).count() == 0


# --------------------------------------------------------------------------- API + pipeline
def test_scorecard_run_exports_results_json_and_hides_classic_outputs(client, dev_files):  # noqa: F811
    assert client.get("/api/health").json()["mode"] == "scorecard"
    ds = upload(client, dev_files).json()
    run = client.post("/api/runs", json={"dataset_id": ds["id"]}).json()
    assert run["status"] == "completed" and run["mode"] == "scorecard"
    r = client.get(f"/api/runs/{run['id']}/results.json")
    assert r.status_code == 200
    res = r.json()
    assert res["schema"] == "scorecard_results_v1" and res["run_id"] == run["id"]
    assert len(res["events"]) == run["n_events"] == 150
    assert res["summary"]["roi_available"] is True  # the synthetic data carries cogs
    assert {e["verdict"] for e in res["events"]} <= {"Worked", "Broke even", "Lost money", "n/a"}
    assert res["readout"]["source"] == "template" and res["readout"]["grounding_ok"]
    assert res["cuts"]["by_tactic"] and res["cuts"]["by_depth_band"] and res["cuts"]["by_sku"]
    sc_rows = client.get(f"/api/runs/{run['id']}/scorecard")
    assert sc_rows.status_code == 200  # the new verdict labels pass the response model
    assert {r["verdict"] for r in sc_rows.json()["rows"]} <= {"Worked", "Broke even", "Lost money", "n/a"}
    some = sc_rows.json()["rows"][0]["event_id"]
    assert client.get(f"/api/runs/{run['id']}/events/{some}").status_code == 200
    rec = client.get(f"/api/runs/{run['id']}/recommendations").json()
    assert rec["cards"] == [] and rec["shortlist"] == []  # R1-R6 and the shortlist are not produced
    assert client.get("/api/runs/nope/results.json").status_code == 404


@pytest.mark.parametrize("mode", ["classic"])
def test_classic_run_has_no_results_json(client, dev_files, monkeypatch, mode):  # noqa: F811
    monkeypatch.setenv("TPO_MODE", mode)
    ds = upload(client, dev_files).json()
    run = client.post("/api/runs", json={"dataset_id": ds["id"]}).json()
    assert run["mode"] == "classic"
    assert client.get(f"/api/runs/{run['id']}/results.json").status_code == 404
    assert client.get(f"/api/runs/{run['id']}/recommendations").json()["cards"]


# --------------------------------------------------------------------------- schema upgrade
def test_add_missing_columns_upgrades_an_old_database_and_is_idempotent():
    eng = create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE llm_call (id VARCHAR(36) PRIMARY KEY, purpose VARCHAR(50))"))
        c.execute(text("CREATE TABLE analysis_run (id VARCHAR(36) PRIMARY KEY)"))
    added = add_missing_columns(eng)
    assert (
        "llm_call.prompt_text" in added
        and "llm_call.response_text" in added
        and "analysis_run.results" in added
    )
    assert {c["name"] for c in inspect(eng).get_columns("llm_call")} >= {"prompt_text", "response_text"}
    assert add_missing_columns(eng) == []
