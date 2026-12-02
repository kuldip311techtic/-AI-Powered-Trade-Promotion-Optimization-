"""The only module that talks to an LLM. Every call is logged to llm_call (tokens, cost, latency).

Model name and temperature come from config (temperature 0.2). Output must be strict JSON.
No API key -> LLMUnavailable, and callers fall back to template mode.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.config import settings
from app.db import tenant as T
from app.db.models import LLMCall


def api_key() -> str:
    """ANTHROPIC_API_KEY from the environment, else from .env (via settings). Empty string = template mode."""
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

    client = anthropic.Anthropic(api_key=api_key())
    msg = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        temperature=temperature,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    return LLMResponse(text, msg.usage.input_tokens, msg.usage.output_tokens)


class LLMClient:
    def __init__(
        self, session: Session, cfg: dict, tenant_id: str | None = None, transport: Transport | None = None
    ):
        self.session = session
        self.cfg = cfg["llm"]
        self.tenant_id = tenant_id or T.current_tenant_id()
        self._transport = transport

    @property
    def available(self) -> bool:
        return self._transport is not None or bool(api_key())

    def _cost(self, in_tok: int, out_tok: int) -> float:
        p = self.cfg["pricing_usd_per_mtok"]
        return round((in_tok * p["input"] + out_tok * p["output"]) / 1_000_000, 6)

    def complete_json(self, *, purpose: str, system: str, user: str, run_id: str | None = None) -> dict:
        transport = self._transport
        if transport is None:
            if not api_key():
                raise LLMUnavailable("ANTHROPIC_API_KEY is not set")
            transport = anthropic_transport
        # LLM_MODEL (env / .env) overrides the model named in config/default.yaml
        model = os.environ.get("LLM_MODEL") or settings.llm_model or self.cfg["model"]
        temp, max_tokens = self.cfg["temperature"], self.cfg["max_tokens"]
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
                )
            )
            self.session.commit()
        if parsed is None:
            raise LLMInvalidJSON(error)
        return parsed
