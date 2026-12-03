"""Scorecard-mode AI readout: LLM (llm.py only) -> grounding checker -> one retry -> template fallback.

The model sees the results JSON as (fact_id, display) pairs plus the caveats, never raw rows. The prompt
lives in a
versioned file (prompts/scorecard_v1.md, named by config); the full prompt and response text are stored on the
llm_call row by LLMClient.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import PROJECT_ROOT
from app.engine import scorecard_readout as R
from app.llm import LLMClient, LLMInvalidJSON, LLMUnavailable

PURPOSE = "scorecard_readout"


def load_prompt(cfg: dict) -> dict:
    """{version, system, output_format, retry_prefix} from the versioned prompt file."""
    path = Path(cfg["scorecard"]["readout"]["prompt_file"])
    path = path if path.is_absolute() else PROJECT_ROOT / path
    text = path.read_text(encoding="utf-8")
    version = re.search(r"prompt_version:\s*(\S+)", text)
    sections = dict(re.findall(r"^## ([A-Z ]+)\n(.*?)(?=^## |\Z)", text, flags=re.S | re.M))
    for need in ("SYSTEM", "OUTPUT FORMAT", "RETRY"):
        if need not in sections:
            raise ValueError(f"{path.name}: missing '## {need}' section")
    return {
        "version": version.group(1) if version else path.stem,
        "system": sections["SYSTEM"].strip(),
        "output_format": sections["OUTPUT FORMAT"].strip(),
        "retry_prefix": sections["RETRY"].strip(),
    }


def _pack(out: R.ReadoutOut, source: str, errors: list[str]) -> dict:
    return {**out.model_dump(), "source": source, "grounding_ok": not errors, "check_errors": errors}


def generate_readout(
    session: Session,
    cfg: dict,
    run_id: str | None,
    results: dict,
    tenant_id: str | None = None,
    transport=None,
) -> dict:
    """The readout dict stored under results['readout']."""
    prompt = load_prompt(cfg)
    facts = R.results_facts(results, cfg)
    names = R.names_for(results, cfg)
    template = R.template_readout(results, facts, cfg)
    t_errors = R.check_readout(template, facts, names, results, cfg) if results["summary"]["n_events"] else []
    meta = {"prompt_version": prompt["version"], "attempts": 0, "notes": []}

    def fallback(note: str, attempts: int = 0) -> dict:
        return {
            **_pack(template, "template", t_errors),
            **meta,
            "attempts": attempts,
            "notes": [*meta["notes"], note],
        }

    if results["summary"]["n_events"] == 0:
        return fallback("no promotions found: nothing for the LLM to explain")
    client = LLMClient(session, cfg, tenant_id, transport)
    if not client.available:
        return fallback("no API key for the chosen provider: template readout (no LLM call)")
    system = prompt["system"] + "\n\n" + prompt["output_format"]
    base_user = "Write the scorecard readout.\n" + json.dumps(
        R.llm_input(results, facts, names, cfg), ensure_ascii=False
    )
    user, notes = base_user, meta["notes"]
    attempts = 1 + cfg["llm"]["retries_on_grounding_failure"]
    temperature = cfg["scorecard"]["readout"]["temperature"]
    for attempt in range(attempts):
        try:
            obj = client.complete_json(
                purpose=PURPOSE,
                system=system,
                user=user,
                run_id=run_id,
                temperature=temperature,
                prompt_version=prompt["version"],
            )
            parsed, errors = R.parse_readout(obj)
            if parsed is not None:
                errors = R.check_readout(parsed, facts, names, results, cfg)
        except LLMInvalidJSON as exc:
            parsed, errors = None, [f"output was not valid JSON: {exc}"]
        except LLMUnavailable:
            return fallback("no API key for the chosen provider: template readout (no LLM call)")
        except Exception as exc:  # network / API failure never blocks the run
            return fallback(f"LLM call failed ({type(exc).__name__}: {exc}); template readout", attempt + 1)
        if parsed is not None and not errors:
            notes.append(f"grounded on attempt {attempt + 1}")
            return {**_pack(parsed, "llm", []), **meta, "attempts": attempt + 1, "notes": notes}
        notes.append(f"attempt {attempt + 1}: {len(errors)} grounding/structure error(s)")
        user = (
            base_user
            + "\n\n"
            + prompt["retry_prefix"]
            + "\n"
            + "\n".join(f"- {e}" for e in errors[: cfg["llm"]["retry_max_errors"]])
        )
    return fallback(
        "the model's readout failed the grounding checks after the retry; template readout", attempts
    )
