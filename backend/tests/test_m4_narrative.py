"""M4: grounding checker (good and bad cards), retry/fallback orchestration, template mode,
no raw rows to the LLM."""

import json

import pandas as pd
import pytest

from app.config import default_config, load_config
from app.db import tenant as T
from app.db.models import LLMCall, Recommendation
from app.engine import ingest as eng
from app.engine import narrative as N
from app.engine.analysis import run_engine
from app.engine.rules import run_rules
from app.llm import LLMResponse
from app.services import analysis as analysis_svc
from app.services import ingestion as ingestion_svc
from app.services import narrative as svc

CFG = default_config()
BANDS = ["<=15%", "16-25%", ">25%"]


@pytest.fixture(scope="module")
def world(dev_files):
    r = eng.validate_and_normalize(eng.read_tables(dev_files, CFG), CFG)
    res = run_engine(r.products, r.sales, r.promotions, CFG)
    weeks = sorted(pd.to_datetime(r.sales["we"]).unique())
    rules = run_rules(
        res.events, res.cannibal, (weeks[-1] - weeks[0]).days / 7 + 1, pd.Timestamp(weeks[-1]).date(), CFG
    )
    facts = {
        f.fact_id: {"fact_id": f.fact_id, "value": f.value, "unit": f.unit, "label": f.label}
        for df in (res.findings, rules.findings)
        for f in df.itertuples()
    }
    names = N.Names(
        set(r.products["sku"]),
        set(r.sales["retailer"]),
        set(res.events["tactic"]),
        set(r.products["subcategory"]),
        N.Vocab.from_config(CFG),
    )
    return {"facts": facts, "cands": rules.candidates, "names": names, "rules": rules}


def card_for(world, i=0):
    return N.template_card(world["cands"][i], world["facts"])


def errs(world, card, i=0):
    return N.check_card(card, world["cands"][i], world["facts"], world["names"])


# ---------------- checker: good
def test_every_template_card_and_summary_is_grounded(world):
    assert len(world["cands"]) == 10
    for i, c in enumerate(world["cands"]):
        assert errs(world, card_for(world, i), i) == [], c["rule_id"]
    s = N.template_summary(world["facts"], world["cands"])
    assert (
        N.check_summary(s, world["facts"], world["names"], [c["action"] for c in world["cands"]], BANDS) == []
    )


# ---------------- checker: bad
def test_wrong_number_is_rejected(world):
    import re

    c = card_for(world)
    bad = c.model_copy(
        update={"expected_impact": re.sub(r"\$[\d,]+", "$987,654", c.expected_impact, count=1)}
    )
    e = errs(world, bad)
    assert any("$987,654" in x and "does not match" in x for x in e), e


def test_invented_sku_is_rejected(world):
    c = card_for(world)
    e = errs(world, c.model_copy(update={"why": c.why + " SKU ZZ9999 behaves the same."}))
    assert any("SKU 'ZZ9999'" in x for x in e)


def test_changed_action_and_rule_id_are_rejected(world):
    c = card_for(world)
    e = errs(world, c.model_copy(update={"action": "Do something else entirely"}))
    assert any("action must equal exactly" in x for x in e)
    e = errs(world, c.model_copy(update={"rule_id": "R2" if c.rule_id != "R2" else "R1"}))
    assert any("rule_id" in x for x in e)


def test_unknown_fact_and_percentage_decimals_and_causal_and_low_evidence(world):
    c = card_for(world)
    assert any(
        "unknown fact_ids" in x
        for x in errs(world, c.model_copy(update={"fact_ids": c.fact_ids + ["evt:nope:roi"]}))
    )
    pct_fact = next(f for f in c.fact_ids if world["facts"][f]["unit"] in ("ratio", "pct"))
    v = world["facts"][pct_fact]["value"] * (100 if world["facts"][pct_fact]["unit"] == "ratio" else 1)
    two_dp = c.model_copy(update={"expected_impact": f"It moves by {abs(v):.0f}%."})
    assert any("1 decimal" in x for x in errs(world, two_dp))
    assert any(
        "causal claim" in x
        for x in errs(world, c.model_copy(update={"why": c.why + " This is because of shoppers."}))
    )
    low_cand = {**world["cands"][0], "confidence": "Low"}  # no Low candidate in the top 10 of dev
    stripped = c.model_copy(update={"why": c.why.replace(" This is low evidence.", ""), "caveats": []})
    assert any("low evidence" in x for x in N.check_card(stripped, low_cand, world["facts"], world["names"]))
    ok = stripped.model_copy(update={"caveats": ["low evidence"]})
    assert not any("low evidence" in x for x in N.check_card(ok, low_cand, world["facts"], world["names"]))


def test_invented_retailer_and_tactic_are_rejected(world):
    c = card_for(world)
    assert any(
        "retailer 'Mass B'" in x
        for x in errs(world, c.model_copy(update={"why": c.why + " Mass B shows the same."}))
    )
    assert any(
        "tactic 'coupon'" in x
        for x in errs(world, c.model_copy(update={"why": c.why + " A coupon would help."}))
    )


def test_facts_not_supplied_for_the_rule_are_rejected(world):
    other = next(
        f
        for f in world["facts"]
        if f.startswith("evt:") and f.endswith(":roi") and f not in world["cands"][0]["fact_ids"]
    )
    c = card_for(world)
    assert any(
        "not supplied for this rule" in x
        for x in errs(world, c.model_copy(update={"fact_ids": c.fact_ids + [other]}))
    )


@pytest.mark.parametrize(
    "phrase",
    [
        "Costco Z shows the same.",  # two-word invented retailer
        "Walmart shows the same.",  # one-word invented retailer, sentence-initial
        "The same holds at Walmart.",  # one-word invented retailer, mid-sentence
        "Walmart's shoppers behave the same.",  # possessive
        "That is true for Target Stores too.",
    ],
)
def test_invented_retailer_names_are_rejected(world, phrase):
    c = card_for(world)
    e = errs(world, c.model_copy(update={"why": c.why + " " + phrase}))
    assert any("retailer '" in x and "does not exist" in x for x in e), e


@pytest.mark.parametrize(
    "phrase,word",
    [
        ("Buy 2 get 1 would work better.", "buy 2 get 1"),
        ("Try 3 for $5 pricing.", "3 for $5"),
        ("Loyalty rewards could help.", "loyalty"),
    ],
)
def test_invented_tactic_phrases_are_rejected(world, phrase, word):
    c = card_for(world)
    e = errs(world, c.model_copy(update={"why": c.why + " " + phrase}))
    assert any(f"tactic '{word}'" in x for x in e), e


def test_real_names_and_ordinary_words_are_not_flagged(world):
    names = world["names"]
    ret, tac = sorted(names.retailers)[0], sorted(names.tactics - {"Other"})[0]
    c = card_for(world)
    extra = f"Results at {ret} for {tac} were Strong, with High confidence. Q3 ROI and SKUs."
    ok = c.model_copy(update={"why": f"{c.why} {extra}"})
    e = [x for x in errs(world, ok) if "retailer" in x or "tactic" in x]
    assert e == [], e


def test_unknown_sku_tokens_are_rejected_in_every_text_field(world):
    c = card_for(world)
    for field in ("title", "why", "expected_impact"):
        e = errs(world, c.model_copy(update={field: getattr(c, field) + " Compare AB1234 and XY99999."}))
        assert any("SKU 'AB1234'" in x for x in e) and any("SKU 'XY99999'" in x for x in e), (field, e)
    e = errs(world, c.model_copy(update={"caveats": ["see ZZ0001"]}))
    assert any("SKU 'ZZ0001'" in x for x in e)
    sku = sorted(world["names"].skus)[0]  # a real SKU is fine
    assert not any("SKU" in x for x in errs(world, c.model_copy(update={"why": c.why + f" Not {sku}."})))


def test_checker_vocabulary_comes_from_config(world):
    cfg = default_config()
    cfg["narrative"]["causal_phrases"] = ["as a rule"]
    cfg["narrative"]["other_tactic_words"] = ["flyer"]
    names = N.Names(
        world["names"].skus,
        world["names"].retailers,
        world["names"].tactics,
        world["names"].subcategories,
        N.Vocab.from_config(cfg),
    )
    c = card_for(world)

    def e(text, field="why"):
        return N.check_card(c.model_copy(update={field: text}), world["cands"][0], world["facts"], names)

    assert any("causal claim 'as a rule'" in x for x in e(c.why + " This is as a rule."))
    assert not any("causal" in x for x in e(c.why + " This is because of luck."))  # no longer configured
    assert any("tactic 'flyer'" in x for x in e(c.why + " A flyer would help."))
    assert not any("tactic 'coupon'" in x for x in e(c.why + " A coupon would help."))


def test_retry_prompt_and_error_cap_come_from_config(db, world):
    cfg = load_config(db)
    cfg["llm"]["prompts"]["retry_prefix"] = "REDO IT PLEASE:"
    cfg["llm"]["retry_max_errors"] = 1
    bad = good_output(world)
    bad["cards"][0]["why"] += " SKU ZZ9999 and SKU ZZ9998 too."
    calls = []

    def transport(model, temperature, max_tokens, system, user):
        calls.append(user)
        return LLMResponse(json.dumps(bad if len(calls) == 1 else good_output(world)), 10, 10)

    w = world
    svc.generate(db, cfg, "run-1", w["facts"], w["cands"], w["names"], [], BANDS, T.DEMO_TENANT_ID, transport)
    retry = calls[1].split("\n\n", 1)[1]
    assert "REDO IT PLEASE:" in retry and "failed these checks" not in retry
    assert retry.count("\n- ") == 1  # capped at retry_max_errors


def test_k_and_m_suffix_and_rounding_tolerance():
    facts = {"f": {"fact_id": "f", "value": 18437.2, "unit": "usd", "label": "x"}}
    ok = N.check_numbers("About $18.4K at stake", [facts["f"]], [], "t")
    assert ok == []
    assert N.check_numbers("About $18,437 at stake", [facts["f"]], [], "t") == []
    assert N.check_numbers("About $19,000 at stake", [facts["f"]], [], "t")


# ---------------- orchestration with a fake transport
def run_gen(db, world, responses):
    calls = []

    def transport(model, temperature, max_tokens, system, user):
        calls.append({"model": model, "temperature": temperature, "system": system, "user": user})
        r = responses[min(len(calls) - 1, len(responses) - 1)]
        return LLMResponse(r if isinstance(r, str) else json.dumps(r), 2000, 800)

    out = svc.generate(
        db,
        load_config(db),
        "run-1",
        world["facts"],
        world["cands"],
        world["names"],
        [],
        BANDS,
        T.DEMO_TENANT_ID,
        transport,
    )
    return out, calls


def good_output(world):
    s = N.template_summary(world["facts"], world["cands"])
    return {
        "executive_summary": s.model_dump(),
        "cards": [N.template_card(c, world["facts"]).model_dump() for c in world["cands"]],
    }


def test_good_llm_output_is_used_and_logged(db, world):
    out, calls = run_gen(db, world, [good_output(world)])
    assert (
        out.mode == "llm"
        and len(calls) == 1
        and all(c["source"] == "llm" and c["grounding_ok"] for c in out.cards)
        and out.summary["source"] == "llm"
    )
    assert calls[0]["temperature"] == 0.2 and calls[0]["model"] == CFG["llm"]["model"]
    row = T.fetch_all(db, LLMCall)[0]
    assert (row.prompt_tokens, row.completion_tokens, row.run_id, row.purpose) == (
        2000,
        800,
        "run-1",
        "narrative",
    ) and row.cost_usd > 0


def test_llm_receives_facts_and_candidates_only_never_raw_rows(db, world):
    _, calls = run_gen(db, world, [good_output(world)])
    sent = json.loads(calls[0]["user"].split("\n", 1)[1])
    assert set(sent) == {"facts", "rule_candidates", "dataset"}
    assert set(sent["facts"][0]) == {"fact_id", "value", "unit", "label", "display"}
    text = calls[0]["user"]
    assert "week_ending" not in text and "avg_price" not in text and "units_per_week" not in text
    assert all(
        set(c) <= {"rank", "rule_id", "action", "confidence", "caveat", "n_events", "fact_ids"}
        for c in sent["rule_candidates"]
    )


def test_bad_first_answer_is_retried_once_with_the_error_list(db, world):
    bad = good_output(world)
    bad["cards"][0]["why"] += " SKU ZZ9999 too."
    out, calls = run_gen(db, world, [bad, good_output(world)])
    assert len(calls) == 2 and "ZZ9999" in calls[1]["user"] and "failed these checks" in calls[1]["user"]
    assert out.mode == "llm" and all(c["source"] == "llm" for c in out.cards)
    assert len(T.fetch_all(db, LLMCall)) == 2


def test_second_failure_falls_back_to_template_per_card(db, world):
    bad = good_output(world)
    bad["cards"][0]["action"] = "Do something else"
    bad["cards"][1]["why"] += " It rose 123.4%."
    out, calls = run_gen(db, world, [bad, bad])
    assert len(calls) == 2
    assert [c["source"] for c in out.cards[:3]] == ["template", "template", "llm"]
    assert all(c["grounding_ok"] for c in out.cards)  # template text is itself grounded
    assert out.cards[0]["action"] == world["cands"][0]["action"]  # the rule's action survives


def test_invalid_json_then_valid_json(db, world):
    out, calls = run_gen(db, world, ["not json at all", good_output(world)])
    assert len(calls) == 2 and "not valid JSON" in calls[1]["user"] and out.mode == "llm"
    assert [c.status for c in sorted(T.fetch_all(db, LLMCall), key=lambda c: c.created_at)] == [
        "invalid_json",
        "ok",
    ]


def test_extra_or_missing_cards_are_flagged(db, world):
    short = good_output(world)
    short["cards"] = short["cards"][:5]
    out, calls = run_gen(db, world, [short, short])
    assert [c["source"] for c in out.cards[:5]] == ["llm"] * 5 and [c["source"] for c in out.cards[5:]] == [
        "template"
    ] * 5


def test_no_api_key_runs_in_template_mode(db, world, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    out = svc.generate(
        db,
        load_config(db),
        "run-1",
        world["facts"],
        world["cands"],
        world["names"],
        [],
        BANDS,
        T.DEMO_TENANT_ID,
    )
    assert (
        out.mode == "template"
        and "template mode" in out.notes[0]
        and all(c["source"] == "template" for c in out.cards)
    )
    assert T.fetch_all(db, LLMCall) == []


def test_network_failure_never_blocks_the_run(db, world):
    def boom(*a):
        raise TimeoutError("network down")

    out = svc.generate(
        db,
        load_config(db),
        "run-1",
        world["facts"],
        world["cands"],
        world["names"],
        [],
        BANDS,
        T.DEMO_TENANT_ID,
        boom,
    )
    assert out.mode == "template" and any("network down" in n for n in out.notes)
    assert T.fetch_all(db, LLMCall)[0].status == "error"


# ---------------- end to end through run_analysis
def test_run_analysis_saves_cards_with_grounding_and_source(db, storage, dev_files, monkeypatch):
    ds = ingestion_svc.ingest_dataset(db, dev_files, name="dev", storage=storage)
    run = analysis_svc.create_run(db, ds.id)

    def transport(model, temperature, max_tokens, system, user):
        payload = json.loads(user.split("\n", 1)[1])
        cards = []
        for c in payload[
            "rule_candidates"
        ]:  # a well-behaved "LLM": cites the facts it was given, copies action
            cards.append(
                {
                    "rule_id": c["rule_id"],
                    "title": "Recommendation for this rule",
                    "action": c["action"],
                    "why": "Based on the cited facts"
                    + (" (low evidence)." if c["confidence"] == "Low" else "."),
                    "expected_impact": "See the cited facts.",
                    "fact_ids": c["fact_ids"],
                    "caveats": [c["caveat"]] if c["caveat"] else [],
                }
            )
        return LLMResponse(
            json.dumps(
                {
                    "executive_summary": {
                        "text": "Trade spend and ROI are in the cited facts.",
                        "fact_ids": ["portfolio:roi"],
                    },
                    "cards": cards,
                }
            ),
            5000,
            1500,
        )

    run = analysis_svc.run_analysis(run.id, session=db, llm_transport=transport)
    recs = sorted(T.fetch_all(db, Recommendation), key=lambda r: r.rank)
    assert run.status == "completed" and len(recs) == 10 and [r.rank for r in recs] == list(range(1, 11))
    assert all(r.source == "llm" and r.grounding_ok for r in recs)
    assert run.narrative["mode"] == "llm" and run.narrative["executive_summary"]["grounding_ok"]
    assert (
        len(run.narrative["shortlist"]) >= 1
        and run.narrative["shortlist"][0]["avg_roi"]["fact_id"] == "short:1:avg_roi"
    )
    assert run.timings["narrative_mode"] == "llm" and run.timings["total_s"] < 120
