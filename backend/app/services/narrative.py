"""M4 orchestration: LLM (through llm.py only) -> grounding checker -> retry once -> template per card.

The LLM only ever sees facts (fact_id, value, unit, label, display) and the rule candidates. It never sees
raw rows, and it cannot add or change an action: the checker rejects any card whose rule_id/action differ
from the candidate.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.engine import narrative as N
from app.llm import LLMClient, LLMInvalidJSON, LLMUnavailable


@dataclass
class NarrativeResult:
    mode: str  # llm | template
    summary: dict
    cards: list[dict]
    notes: list[str] = field(default_factory=list)
    attempts: int = 0


def _evaluate(parsed: N.NarrativeOut, cands, facts, names, bands) -> tuple[list[str], dict, list[list[str]]]:
    """Return (all errors, summary errors, per-candidate errors)."""
    s_err = N.check_summary(parsed.executive_summary, facts, names, [c["action"] for c in cands], bands)
    per = []
    for i, c in enumerate(cands):
        per.append(
            N.check_card(parsed.cards[i], c, facts, names)
            if i < len(parsed.cards)
            else [f"card {c['rank']}: missing"]
        )
    extra = (
        [f"cards: expected {len(cands)} cards, got {len(parsed.cards)}"]
        if len(parsed.cards) != len(cands)
        else []
    )
    return s_err + [e for p in per for e in p] + extra, s_err, per


def generate(
    session: Session,
    cfg: dict,
    run_id: str,
    facts: dict[str, dict],
    cands: list[dict],
    names: N.Names,
    shortlist_facts: list[str],
    bands: list[str],
    tenant_id: str,
    transport=None,
) -> NarrativeResult:
    template_cards = [N.template_card(c, facts) for c in cands]
    template_sum = (
        N.template_summary(facts, cands)
        if "portfolio:n_events" in facts and "portfolio:trade_spend" in facts
        else None
    )

    def pack(card: N.CardOut, source: str, c: dict) -> dict:
        errs = N.check_card(card, c, facts, names)
        return {**card.model_dump(), "source": source, "grounding_ok": not errs, "check_errors": errs}

    def pack_summary(sm: N.SummaryOut | None, source: str) -> dict:
        if sm is None:
            return {
                "text": "",
                "fact_ids": [],
                "source": "template",
                "grounding_ok": False,
                "check_errors": ["no portfolio facts"],
            }
        errs = N.check_summary(sm, facts, names, [c["action"] for c in cands], bands)
        return {**sm.model_dump(), "source": source, "grounding_ok": not errs, "check_errors": errs}

    def all_template(note: str) -> NarrativeResult:
        return NarrativeResult(
            "template",
            pack_summary(template_sum, "template"),
            [pack(tc, "template", c) for tc, c in zip(template_cards, cands, strict=False)],
            [note],
        )

    client = LLMClient(session, cfg, tenant_id, transport)
    if not client.available:
        return all_template("ANTHROPIC_API_KEY is not set: running in template mode (no LLM calls).")
    if not cands:
        return all_template("no rule candidates: nothing for the LLM to explain.")
    payload = N.build_llm_input(facts, cands, names, shortlist_facts)
    system = (
        cfg["llm"]["prompts"]["narrative_system"] + "\n" + cfg["llm"]["prompts"]["narrative_output_format"]
    )
    base_user = "Explain these rule candidates.\n" + json.dumps(payload, ensure_ascii=False)
    notes, parsed, errors, user = [], None, [], base_user
    attempts = 1 + cfg["llm"]["retries_on_grounding_failure"]
    for attempt in range(attempts):
        try:
            obj = client.complete_json(purpose="narrative", system=system, user=user, run_id=run_id)
            parsed, errors = N.parse_output(obj)
            s_err, per = [], []
            if parsed is not None:
                errors, s_err, per = _evaluate(parsed, cands, facts, names, bands)
        except LLMInvalidJSON as exc:
            parsed, errors = None, [f"output was not valid JSON: {exc}"]
        except LLMUnavailable:
            return all_template("ANTHROPIC_API_KEY is not set: running in template mode (no LLM calls).")
        except Exception as exc:  # network/API failure: never block the run
            notes.append(f"LLM call failed ({type(exc).__name__}: {exc}); using template text")
            return NarrativeResult(
                "template",
                pack_summary(template_sum, "template"),
                [pack(tc, "template", c) for tc, c in zip(template_cards, cands, strict=False)],
                notes,
                attempt + 1,
            )
        if parsed is not None and not errors:
            notes.append(f"all cards grounded on attempt {attempt + 1}")
            break
        notes.append(f"attempt {attempt + 1}: {len(errors)} grounding/structure error(s)")
        user = (
            base_user
            + "\n\nYour previous answer failed these checks. "
            "Fix every one and answer again with the full JSON:\n"
            + "\n".join(f"- {e}" for e in errors[:25])
        )
    # final assembly: keep each LLM card that passed, template for the rest
    cards = []
    for i, c in enumerate(cands):
        use_llm = (
            parsed is not None
            and i < len(parsed.cards)
            and not N.check_card(parsed.cards[i], c, facts, names)
        )
        cards.append(pack(parsed.cards[i], "llm", c) if use_llm else pack(template_cards[i], "template", c))
    s_ok = parsed is not None and not N.check_summary(
        parsed.executive_summary, facts, names, [c["action"] for c in cands], bands
    )
    summary = (
        pack_summary(parsed.executive_summary, "llm") if s_ok else pack_summary(template_sum, "template")
    )
    n_llm = sum(1 for c in cards if c["source"] == "llm")
    mode = "llm" if n_llm or s_ok else "template"
    if n_llm < len(cards):
        notes.append(f"{len(cards) - n_llm} card(s) fell back to template text after the retry")
    return NarrativeResult(mode, summary, cards, notes, attempts)
