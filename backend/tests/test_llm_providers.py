"""LLM provider selection (anthropic | openai): config, env override, keys, OpenAI request, cost, log."""

import sys
import types

import pytest

from app import llm as llm_mod
from app.config import load_config
from app.db import tenant as T
from app.db.models import LLMCall
from app.llm import LLMClient, LLMUnavailable


def test_default_provider_is_anthropic_with_its_own_model_and_pricing(db):
    cfg = load_config(db)
    c = LLMClient(db, cfg)
    assert c.provider == "anthropic" and c.model == cfg["llm"]["model"]
    assert c.pricing == cfg["llm"]["pricing_usd_per_mtok"]
    assert not c.available  # no key: template mode


def test_env_selects_openai_with_its_model_and_pricing(db, monkeypatch):
    cfg = load_config(db)
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    c = LLMClient(db, cfg)
    assert c.provider == "openai" and c.model == cfg["llm"]["openai"]["model"]
    assert c.pricing == cfg["llm"]["openai"]["pricing_usd_per_mtok"]
    assert not c.available
    with pytest.raises(LLMUnavailable, match="OPENAI_API_KEY"):
        c.complete_json(purpose="t", system="s", user="u")
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    assert LLMClient(db, cfg).available
    assert llm_mod.api_key() == "x"


def test_a_key_for_the_other_provider_does_not_enable_llm_mode(db, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert not LLMClient(db, load_config(db)).available


def test_llm_model_env_overrides_the_providers_model(db, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "my-model")
    assert LLMClient(db, load_config(db)).model == "my-model"


def test_unknown_provider_is_rejected(db, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "nope")
    with pytest.raises(ValueError, match="unknown LLM provider"):
        LLMClient(db, load_config(db))


def test_openai_transport_sends_strict_json_request_and_is_logged_and_costed(db, monkeypatch):
    seen = {}

    class FakeCompletions:
        def create(self, **kw):
            seen.update(kw)
            msg = types.SimpleNamespace(content='{"ok": true}')
            usage = types.SimpleNamespace(prompt_tokens=1000, completion_tokens=200)
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=usage)

    class FakeOpenAI:
        def __init__(self, api_key=None):
            seen["api_key"] = api_key
            self.chat = types.SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    cfg = load_config(db)
    out = LLMClient(db, cfg).complete_json(purpose="narrative", system="SYS JSON", user="USER")
    assert out == {"ok": True}
    assert seen["api_key"] == "sk-test"
    assert seen["model"] == cfg["llm"]["openai"]["model"] and seen["temperature"] == 0.2
    assert seen["response_format"] == {"type": "json_object"}
    assert [m["role"] for m in seen["messages"]] == ["system", "user"]
    row = T.fetch_all(db, LLMCall)[0]
    p = cfg["llm"]["openai"]["pricing_usd_per_mtok"]
    assert row.model == seen["model"] and (row.prompt_tokens, row.completion_tokens) == (1000, 200)
    assert row.cost_usd == pytest.approx((1000 * p["input"] + 200 * p["output"]) / 1_000_000)
