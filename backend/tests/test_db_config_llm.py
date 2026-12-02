import json

import pytest
from sqlalchemy import inspect

from app import config as cfgmod
from app.db import tenant as T
from app.db.models import AppUser, Dataset, LLMCall, Product, Tenant, TenantConfig
from app.db.session import get_engine
from app.llm import LLMClient, LLMInvalidJSON, LLMResponse, LLMUnavailable

EXPECTED_TABLES = {
    "tenant",
    "app_user",
    "dataset",
    "column_mapping",
    "product",
    "sales_week",
    "promo_event",
    "validation_issue",
    "analysis_run",
    "baseline_week",
    "event_result",
    "cannibal_pair",
    "tactic_response",
    "finding",
    "recommendation",
    "llm_call",
}


def test_all_tables_plus_tenant_config_have_base_columns(db):
    names = set(inspect(get_engine()).get_table_names())
    assert names == EXPECTED_TABLES | {"tenant_config"}
    for t in names:
        cols = {c["name"] for c in inspect(get_engine()).get_columns(t)}
        assert {"id", "tenant_id", "created_at"} <= cols, t


def test_one_seeded_tenant_and_demo_user(db):
    assert len(T.fetch_all(db, Tenant)) == 1
    users = T.fetch_all(db, AppUser)
    assert len(users) == 1 and users[0].id == T.DEMO_USER_ID


def test_tenant_helper_isolates_tenants(db):
    db.add(Dataset(id="d", tenant_id=T.DEMO_TENANT_ID, name="d"))  # Postgres enforces the FK
    db.flush()
    db.add_all(
        [
            Product(tenant_id=T.DEMO_TENANT_ID, dataset_id="d", sku="A"),
            Product(tenant_id="other-tenant", dataset_id="d", sku="B"),
        ]
    )
    db.commit()
    assert [p.sku for p in T.fetch_all(db, Product)] == ["A"]
    assert [p.sku for p in T.fetch_all(db, Product, "other-tenant")] == ["B"]
    assert T.get_by_id(db, Product, T.fetch_all(db, Product, "other-tenant")[0].id) is None
    assert T.scoped_delete(db, Product, "other-tenant") == 1


def test_config_defaults_and_tenant_override(db):
    base = cfgmod.load_config(db)
    assert base["llm"]["temperature"] == 0.2 and base["ingestion"]["week_ending_day"] == "Saturday"
    db.add(TenantConfig(tenant_id=T.DEMO_TENANT_ID, key="rules.R5.cannibalized_share_of_gross", value=0.4))
    db.add(TenantConfig(tenant_id="other-tenant", key="rules.R5.cannibalized_share_of_gross", value=0.9))
    db.commit()
    eff = cfgmod.load_config(db)
    assert eff["rules"]["R5"]["cannibalized_share_of_gross"] == 0.4
    assert eff["rules"]["R6"]["dip_share_of_gross"] == 0.25  # untouched keys survive the merge
    assert cfgmod.default_config()["rules"]["R5"]["cannibalized_share_of_gross"] == 0.30


def test_every_spec_gap_default_is_in_config():
    c = cfgmod.default_config()
    assert c["rules"]["frequency_cap_events_per_52_weeks"]
    assert c["rules"]["annualization"]["method"]
    assert "easter" in c["baseline"]["holidays"]
    assert c["baseline"]["regular_price_basis"]
    assert c["cannibalization"]["confidence"]["z_full"] and c["cannibalization"]["s5_match"]["min_confidence"]
    assert c["ingestion"]["week_alignment"]["min_days"] == 4


def make_client(db, text, calls):
    def transport(model, temperature, max_tokens, system, user):
        calls.append((model, temperature))
        return LLMResponse(text, 1000, 500)

    return LLMClient(db, cfgmod.load_config(db), transport=transport)


def test_llm_call_is_logged_with_tokens_cost_latency(db):
    calls = []
    out = make_client(db, json.dumps({"ok": True}), calls).complete_json(
        purpose="narrative", system="s", user="u", run_id="r1"
    )
    assert out == {"ok": True} and calls == [("claude-sonnet-5-5", 0.2)]
    row = T.fetch_all(db, LLMCall)[0]
    assert (row.prompt_tokens, row.completion_tokens, row.status, row.run_id) == (1000, 500, "ok", "r1")
    assert row.cost_usd == pytest.approx((1000 * 3 + 500 * 15) / 1e6) and row.latency_ms >= 0


def test_invalid_json_is_logged_and_raised(db):
    with pytest.raises(LLMInvalidJSON):
        make_client(db, "here you go: {}", []).complete_json(purpose="narrative", system="s", user="u")
    assert T.fetch_all(db, LLMCall)[0].status == "invalid_json"


def test_no_api_key_means_template_mode(db, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    client = LLMClient(db, cfgmod.load_config(db))
    assert not client.available
    with pytest.raises(LLMUnavailable):
        client.complete_json(purpose="narrative", system="s", user="u")
    assert T.fetch_all(db, LLMCall) == []
