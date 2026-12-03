"""The only module that talks to an LLM. Every call is logged to llm_call (tokens, cost, latency).

Provider (anthropic | openai), model name and temperature come from config (temperature 0.2); LLM_PROVIDER and
LLM_MODEL in the environment / .env override the config. Output must be strict JSON.
No API key for the chosen provider -> LLMUnavailable, and callers fall back to template mode.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.config import default_config, settings
from app.db import tenant as T
from app.db.models import LLMCall

PROVIDERS = ("anthropic", "openai")


def provider(llm_cfg: dict | None = None) -> str:
    """LLM_PROVIDER (env / .env) overrides llm.provider in config/default.yaml."""
    llm_cfg = llm_cfg if llm_cfg is not None else default_config()["llm"]
    chosen = os.environ.get("LLM_PROVIDER") or settings.llm_provider or llm_cfg.get("provider")
    name = (chosen or "anthropic").lower()
    if name not in PROVIDERS:
        raise ValueError(f"unknown LLM provider '{name}' (use one of {', '.join(PROVIDERS)})")
    return name


def api_key(name: str | None = None) -> str:
    """The provider's key from the environment, else from .env. Empty string = template mode."""
    name = name or provider()
    if name == "openai":
        return os.environ.get("OPENAI_API_KEY") or settings.openai_api_key
    return os.environ.get("ANTHROPIC_API_KEY") or settings.anthropic_api_key


class LLMUnavailable(RuntimeError):
    """No API key / no transport: use template mode."""


class LLMInvalidJSON(ValueError):
    """The model did not return strict JSON."""


@dataclass
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int


Transport = Callable[[str, float, int, str, str], LLMResponse]  # model, temperature, max_tokens, system, user


def anthropic_transport(
    model: str, temperature: float, max_tokens: int, system: str, user: str
) -> LLMResponse:
    import anthropic  # imported lazily so template mode works without the SDK configured

    client = anthropic.Anthropic(api_key=api_key("anthropic"))
    msg = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        temperature=temperature,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    return LLMResponse(text, msg.usage.input_tokens, msg.usage.output_tokens)


def openai_transport(model: str, temperature: float, max_tokens: int, system: str, user: str) -> LLMResponse:
    from openai import OpenAI  # imported lazily so template mode works without the SDK configured

    client = OpenAI(api_key=api_key("openai"))
    resp = client.chat.completions.create(
        model=model,
        temperature=temperature,
        max_completion_tokens=max_tokens,
        response_format={"type": "json_object"},  # strict JSON; the prompts already say "JSON"
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
    )
    text = resp.choices[0].message.content or ""
    return LLMResponse(text, resp.usage.prompt_tokens, resp.usage.completion_tokens)


TRANSPORTS: dict[str, Transport] = {"anthropic": anthropic_transport, "openai": openai_transport}


class LLMClient:
    def __init__(
        self, session: Session, cfg: dict, tenant_id: str | None = None, transport: Transport | None = None
    ):
        self.session = session
        self.cfg = cfg["llm"]
        self.provider = provider(self.cfg)
        # the provider's own model + pricing (anthropic: top-level llm.model; openai: llm.openai.model)
        block = self.cfg["openai"] if self.provider == "openai" else self.cfg
        self.model = os.environ.get("LLM_MODEL") or settings.llm_model or block["model"]
        self.pricing = block["pricing_usd_per_mtok"]
        self.tenant_id = tenant_id or T.current_tenant_id()
        self._transport = transport

    @property
    def available(self) -> bool:
        return self._transport is not None or bool(api_key(self.provider))

    def _cost(self, in_tok: int, out_tok: int) -> float:
        p = self.pricing
        return round((in_tok * p["input"] + out_tok * p["output"]) / 1_000_000, 6)

    def complete_json(
        self,
        *,
        purpose: str,
        system: str,
        user: str,
        run_id: str | None = None,
        temperature: float | None = None,
        prompt_version: str | None = None,
    ) -> dict:
        """One JSON-object completion. The full prompt and response text are stored on the llm_call row."""
        transport = self._transport
        if transport is None:
            if not api_key(self.provider):
                env_name = "OPENAI_API_KEY" if self.provider == "openai" else "ANTHROPIC_API_KEY"
                raise LLMUnavailable(f"{env_name} is not set")
            transport = TRANSPORTS[self.provider]
        model, max_tokens = self.model, self.cfg["max_tokens"]
        temp = self.cfg["temperature"] if temperature is None else temperature
        t0 = time.perf_counter()
        status, error, resp, parsed = "ok", None, None, None
        try:
            resp = transport(model, temp, max_tokens, system, user)
            try:
                parsed = json.loads(resp.text)
            except json.JSONDecodeError as exc:
                status, error = "invalid_json", str(exc)
            else:
                if not isinstance(parsed, dict):
                    status, error, parsed = "invalid_json", "top-level JSON value must be an object", None
        except Exception as exc:
            status, error = "error", f"{type(exc).__name__}: {exc}"
            raise
        finally:
            latency = int((time.perf_counter() - t0) * 1000)
            in_tok = resp.input_tokens if resp else 0
            out_tok = resp.output_tokens if resp else 0
            self.session.add(
                LLMCall(
                    tenant_id=self.tenant_id,
                    run_id=run_id,
                    purpose=purpose,
                    model=model,
                    temperature=temp,
                    prompt_tokens=in_tok,
                    completion_tokens=out_tok,
                    cost_usd=self._cost(in_tok, out_tok),
                    latency_ms=latency,
                    status=status,
                    error=error,
                    prompt_text=(f"[prompt {prompt_version}]\n" if prompt_version else "")
                    + f"--- SYSTEM ---\n{system}\n--- USER ---\n{user}",
                    response_text=resp.text if resp else None,
                )
            )
            self.session.commit()
        if parsed is None:
            raise LLMInvalidJSON(error)
        return parsed
