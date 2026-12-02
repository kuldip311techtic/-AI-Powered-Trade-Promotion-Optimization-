"""M4 pure parts: template text, LLM input builder, structure validation and the GROUNDING CHECKER.

The checker is deterministic code, not an LLM. A card/summary is grounded when
 - every number matches a cited fact within display rounding
   (units respected: $ -> usd, % -> pct or ratio x 100)
 - every percentage is written to 1 decimal
 - every SKU code, retailer and tactic named exists in the dataset
 - rule_id and action equal the rule candidate exactly (cards)
 - cited fact_ids exist; Low-confidence cards say "low evidence"; no causal claims
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field, ValidationError

SKU_RE = re.compile(r"\b[A-Z]{2}\d{3,6}\b")
PROPER_TOKEN = r"[A-Z][A-Za-z&'\u2019]*(?!\w)"
PROPER_RE = re.compile(rf"{PROPER_TOKEN}(?:[ ]+{PROPER_TOKEN})*")
NUM_RE = re.compile(r"(\$)?(\d[\d,]*(?:\.\d+)?)(%|[kKmM](?![A-Za-z]))?")
MASK = "\u00a7"  # stands in for a removed name, so neighbouring words are not glued into one phrase


@dataclass
class Vocab:
    """What the checker recognises as a tactic, a causal claim or an ordinary capitalised word.

    Built from config (narrative.*, ingestion.tactics, ingestion.tactic_map) by the caller.
    """

    causal: list[str] = field(default_factory=list)
    tactic_words: dict[str, str] = field(default_factory=dict)  # lowercase word or phrase -> tactic it names
    tactic_patterns: list[re.Pattern] = field(default_factory=list)
    allowed_words: set[str] = field(default_factory=set)  # lowercase
    # a sentence-initial word ending in one of these is an ordinary word (Improved, Potential), not a name
    opener_suffixes: tuple[str, ...] = ()
    opener_min_length: int = 6

    @classmethod
    def from_config(cls, cfg: dict) -> Vocab:
        n, ing = cfg["narrative"], cfg["ingestion"]
        words = {t.lower(): t for t in ing["tactics"]}
        words.update({re.sub(r"\s+", " ", k.strip().lower()): v for k, v in ing["tactic_map"].items()})
        words.update({w.lower(): w.title() for w in n["other_tactic_words"]})
        for w in n["ignore_tactic_words"]:
            words.pop(w.lower(), None)
        return cls(
            causal=[c.lower() for c in n["causal_phrases"]],
            tactic_words=words,
            tactic_patterns=[re.compile(p, re.I) for p in n["tactic_patterns"]],
            allowed_words={str(w).lower() for w in n["allowed_capitalised_words"]},
            opener_suffixes=tuple(str(x).lower() for x in n.get("opener_suffixes", [])),
            opener_min_length=int(n.get("opener_min_length", 6)),
        )


# ------------------------------------------------- display formatting (shared by templates and the LLM input)
def fmt_value(value: float, unit: str) -> str:
    if unit == "usd":
        return f"-${abs(value):,.0f}" if value < 0 else f"${value:,.0f}"
    if unit == "pct":
        return f"{value:.1f}%"
    if unit == "ratio":
        return f"{value * 100:.1f}%"
    return f"{value:,.0f}"


# --------------------------------------------------------------------------- output structure
class SummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    fact_ids: list[str]


class CardOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_id: str
    title: str
    action: str
    why: str
    expected_impact: str
    fact_ids: list[str]
    caveats: list[str] = Field(default_factory=list)


class NarrativeOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    executive_summary: SummaryOut
    cards: list[CardOut]


def parse_output(obj: dict) -> tuple[NarrativeOut | None, list[str]]:
    try:
        return NarrativeOut.model_validate(obj), []
    except ValidationError as exc:
        return None, [f"structure: {'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()][
            :10
        ]


# --------------------------------------------------------------------------- the grounding checker
@dataclass
class Names:
    """The dataset's own vocabulary: the only SKUs, retailers, subcategories and tactics a text may name."""

    skus: set
    retailers: set
    tactics: set
    subcategories: set = field(default_factory=set)
    vocab: Vocab = field(default_factory=Vocab)


def _strip(text: str, remove: list[str]) -> str:
    for r in sorted({x for x in remove if x}, key=len, reverse=True):
        text = text.replace(r, " ")
    return text


def _candidates(fact: dict, has_pct: bool, has_usd: bool) -> list[float]:
    v, u = abs(fact["value"]), fact["unit"]
    if has_usd:
        return [v] if u == "usd" else []
    if has_pct:
        return [v] if u == "pct" else [v * 100] if u == "ratio" else []
    return [v] if u in ("units", "count", "weeks") else []


def check_numbers(text: str, cited: list[dict], remove: list[str], where: str) -> list[str]:
    errs = []
    clean = _strip(text, remove)
    clean = SKU_RE.sub(" ", clean)
    for m in NUM_RE.finditer(clean):
        dollar, digits, suffix = m.group(1), m.group(2), m.group(3)
        raw = m.group(0)
        n = float(digits.replace(",", ""))
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        scale = {"k": 1e3, "m": 1e6}.get((suffix or "").lower(), 1.0) if suffix and suffix != "%" else 1.0
        has_pct = suffix == "%"
        if has_pct and decimals != 1:
            errs.append(f"{where}: percentage '{raw}' must be written to 1 decimal place")
        tol = 0.5 * 10**-decimals * scale + 1e-9
        ok = any(abs(n * scale - c) <= tol for f in cited for c in _candidates(f, has_pct, bool(dollar)))
        if not ok:
            errs.append(f"{where}: number '{raw}' does not match any cited fact within display rounding")
    return errs


def _mask(text: str, remove: list[str]) -> str:
    for r in sorted({x for x in remove if x}, key=len, reverse=True):
        text = text.replace(r, MASK)
    return text


def _is_opener_word(word: str, vocab: Vocab) -> bool:
    low = word.lower()
    if not vocab.opener_suffixes or len(low) < vocab.opener_min_length:
        return False
    return low.endswith(vocab.opener_suffixes)


def _unknown_phrases(text: str, allowed: set[str], vocab: Vocab | None = None) -> list[str]:
    """Capitalised words or phrases that are neither ordinary words (config list) nor acronyms.

    They are names the dataset does not contain, reported as retailers. Sentence-initial words count too.
    """
    out: list[str] = []
    for m in PROPER_RE.finditer(text):
        cur: list[str] = []
        before = text[: m.start()].rstrip()
        opener = not before or before[-1] in ".!?:;"
        for i, tok in enumerate(m.group(0).split()):
            base = re.sub(r"['\u2019]s$", "", tok)
            if (
                base.lower() in allowed
                or (len(base) > 1 and base.isupper())
                or (i == 0 and opener and vocab is not None and _is_opener_word(base, vocab))
            ):
                if cur:
                    out.append(" ".join(cur))
                cur = []
            else:
                cur.append(base)
        if cur:
            out.append(" ".join(cur))
    return out


def check_names(text: str, names: Names, where: str, strip: list[str] | tuple = ()) -> list[str]:
    """SKUs, retailers and tactics named in `text` must exist in the dataset.

    `strip` holds texts that are allowed verbatim (the card's action, its scope, depth bands).
    """
    errs = []
    v = names.vocab
    for s in sorted(set(SKU_RE.findall(text))):
        if s not in names.skus:
            errs.append(f"{where}: SKU '{s}' does not exist in the dataset")
    work = _mask(text, [*strip, *names.skus, *names.retailers, *names.subcategories])
    present = {t.lower() for t in names.tactics}
    for word in sorted(v.tactic_words, key=len, reverse=True):  # longest first, so 'feature+display' wins
        pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", re.I)
        if pat.search(work):
            if v.tactic_words[word].lower() not in present and word not in present:
                errs.append(f"{where}: tactic '{word}' does not exist in the dataset")
            work = pat.sub(MASK, work)
    for pat in v.tactic_patterns:
        for m in pat.finditer(work):
            errs.append(f"{where}: tactic '{m.group(0).lower()}' does not exist in the dataset")
        work = pat.sub(MASK, work)
    for phrase in dict.fromkeys(_unknown_phrases(work, v.allowed_words, v)):
        errs.append(f"{where}: retailer '{phrase}' does not exist in the dataset")
    return errs


def check_causal(text: str, where: str, phrases: list[str] | tuple = ()) -> list[str]:
    low = text.lower()
    return [
        f"{where}: causal claim '{c}' is not supported by the data"
        for c in phrases
        if re.search(rf"\b{re.escape(c)}\b", low)
    ]


def check_card(card: CardOut, cand: dict, facts: dict[str, dict], names: Names) -> list[str]:
    where = f"card {cand['rank']} ({cand['rule_id']})"
    errs = []
    if card.rule_id != cand["rule_id"]:
        errs.append(f"{where}: rule_id '{card.rule_id}' must be '{cand['rule_id']}'")
    if card.action != cand["action"]:
        errs.append(f"{where}: action must equal exactly: {cand['action']!r}")
    if not card.fact_ids:
        errs.append(f"{where}: cites no facts")
    missing = [f for f in card.fact_ids if f not in facts]
    if missing:
        errs.append(f"{where}: unknown fact_ids {missing[:5]}")
    allowed = set(cand["fact_ids"]) | {f for f in facts if f.startswith("portfolio:")}
    outside = [f for f in card.fact_ids if f in facts and f not in allowed]
    if outside:
        errs.append(f"{where}: fact_ids not supplied for this rule: {outside[:5]}")
    cited = [facts[f] for f in card.fact_ids if f in facts]
    text_fields = {
        "title": card.title,
        "why": card.why,
        "expected_impact": card.expected_impact,
        **{f"caveat {i + 1}": c for i, c in enumerate(card.caveats)},
    }
    remove = [cand["action"], *names.skus, *names.retailers]
    remove += [cand["scope"].get(k) for k in ("from_band", "to_band") if cand["scope"].get(k)]
    strip = [cand["action"], *(str(x) for x in cand["scope"].values())]  # texts allowed verbatim in the card
    for field_name, text in text_fields.items():
        errs += check_numbers(text, cited, remove, f"{where} {field_name}")
        errs += check_names(text, names, f"{where} {field_name}", strip)
        errs += check_causal(text, f"{where} {field_name}", names.vocab.causal)
    if (
        cand["confidence"] == "Low"
        and "low evidence" not in " ".join([card.why, card.expected_impact, *card.caveats]).lower()
    ):
        errs.append(f"{where}: confidence is Low, so the card must say 'low evidence'")
    return errs


def check_summary(
    summary: SummaryOut, facts: dict[str, dict], names: Names, actions: list[str], bands: list[str]
) -> list[str]:
    where = "executive_summary"
    errs = []
    missing = [f for f in summary.fact_ids if f not in facts]
    if missing:
        errs.append(f"{where}: unknown fact_ids {missing[:5]}")
    if not summary.fact_ids:
        errs.append(f"{where}: cites no facts")
    cited = [facts[f] for f in summary.fact_ids if f in facts]
    errs += check_numbers(summary.text, cited, [*actions, *bands, *names.skus, *names.retailers], where)
    errs += check_names(summary.text, names, where, [*actions, *bands])
    errs += check_causal(summary.text, where, names.vocab.causal)
    return errs


# ------------------------------------------------------ LLM input (facts + candidates only, never raw rows)
def build_llm_input(
    facts: dict[str, dict], candidates: list[dict], names: Names, shortlist_facts: list[str]
) -> dict:
    ids: list[str] = [f for f in facts if f.startswith("portfolio:")]
    for c in candidates:
        ids += c["fact_ids"]
    ids += shortlist_facts
    seen = list(dict.fromkeys(i for i in ids if i in facts))
    return {
        "facts": [
            {
                "fact_id": i,
                "value": round(facts[i]["value"], 4),
                "unit": facts[i]["unit"],
                "label": facts[i]["label"],
                "display": fmt_value(facts[i]["value"], facts[i]["unit"]),
            }
            for i in seen
        ],
        "rule_candidates": [
            {
                "rank": c["rank"],
                "rule_id": c["rule_id"],
                "action": c["action"],
                "confidence": c["confidence"],
                "caveat": c["caveat"],
                "n_events": c["n_events"],
                "fact_ids": c["fact_ids"],
            }
            for c in candidates
        ],
        "dataset": {
            "skus": sorted(names.skus),
            "retailers": sorted(names.retailers),
            "tactics": sorted(names.tactics),
        },
    }


# ------------------------------------------------ templates (the fallback; also what runs with no API key)
def _f(facts, fid):
    return facts[fid]["value"], facts[fid]["unit"]


def template_card(c: dict, facts: dict[str, dict]) -> CardOut:
    r = c["rule_fact_ids"]
    n, _ = _f(facts, r["n_events"])
    spend, gap = facts[r["annual_spend"]]["value"], facts[r["roi_gap"]]["value"]
    s = c["scope"]
    spend_t, gap_t = fmt_value(spend, "usd"), fmt_value(gap, "ratio")
    n_t = fmt_value(n, "count")
    rid = c["rule_id"]
    if rid == "R1":
        title = f"Stop {s['tactic']} on {s['sku']} at {s['retailer']}"
        why = (
            f"The last {n_t} {s['tactic']} events on {s['sku']} at {s['retailer']} returned a combined ROI "
            f"of -{gap_t}, so each one lost money after trade spend."
        )
        impact = (
            f"About {spend_t} of annual trade spend is tied to this combination, which is losing {gap_t} "
            "for every dollar spent."
        )
    elif rid == "R2":
        title = f"Run more {s['tactic']} on {s['sku']} at {s['retailer']}"
        why = (
            f"{n_t} {s['tactic']} events on {s['sku']} at {s['retailer']} cleared the ROI target, "
            f"and their ROI is {gap_t} above the portfolio ROI."
        )
        impact = (
            f"About {spend_t} of annual trade spend is already earning this return; "
            f"the gap to the portfolio is {gap_t}."
        )
    elif rid == "R3":
        title = f"Switch {s['subcategory']} at {s['retailer']} from {s['from_tactic']} to {s['to_tactic']}"
        why = (
            f"At {s['retailer']}, {s['to_tactic']} beat {s['from_tactic']} on {s['subcategory']} "
            f"by {gap_t} of ROI across at least {n_t} events each."
        )
        impact = (
            f"About {spend_t} of annual trade spend currently goes to {s['from_tactic']}, "
            f"which trails by {gap_t}."
        )
    elif rid == "R4":
        title = f"Use shallower {s['tactic']} discounts on {s['subcategory']}"
        why = (
            f"The deeper discount band earns {gap_t} less ROI than the shallower band "
            f"for {s['tactic']} on {s['subcategory']}, based on at least {n_t} events in each band."
        )
        impact = f"About {spend_t} of annual trade spend sits in the deeper band, which trails by {gap_t}."
    elif rid == "R5":
        share = next(f for f in c["fact_ids"] if f.endswith(":cannibal_share"))
        title = f"Limit {s['tactic']} on {s['sku']} at {s['retailer']}: it takes sales from sister SKUs"
        why = (
            f"Sales lost on other SKUs equal {fmt_value(facts[share]['value'], 'pct')} "
            f"of the extra units this promotion sells ({n_t} events)."
        )
        impact = f"About {spend_t} of annual trade spend is involved; cannibalization costs {gap_t} of ROI."
    else:
        title = f"Re-time promotions on {s['sku']} at {s['retailer']}"
        dip = [f for f in c["fact_ids"] if f.endswith(":dip_share")]
        why = (
            f"Sales dip after promotions by {fmt_value(facts[dip[0]]['value'], 'pct')} "
            f"of the extra units sold ({n_t} events)."
            if dip
            else f"Promotions on this SKU run closer together than the minimum gap ({n_t} events)."
        )
        impact = (
            f"About {spend_t} of annual trade spend is involved; "
            f"the post-promo dip costs about {gap_t} of ROI."
        )
    caveats = [c["caveat"]] if c["caveat"] else []
    if c["confidence"] == "Low":
        why += " This is low evidence."
    return CardOut(
        rule_id=rid,
        title=title,
        action=c["action"],
        why=why,
        expected_impact=impact,
        fact_ids=list(c["fact_ids"]),
        caveats=caveats,
    )


def template_summary(facts: dict[str, dict], candidates: list[dict]) -> SummaryOut:
    g = lambda k: facts[f"portfolio:{k}"]["value"]  # noqa: E731
    ids = ["portfolio:n_events", "portfolio:trade_spend", "portfolio:incremental_margin", "portfolio:n_loser"]
    text = (
        f"Across {fmt_value(g('n_events'), 'count')} events, trade spend was "
        f"{fmt_value(g('trade_spend'), 'usd')} and incremental margin "
        f"{fmt_value(g('incremental_margin'), 'usd')}. {fmt_value(g('n_loser'), 'count')} of "
        f"{fmt_value(g('n_events'), 'count')} events lost money."
    )
    if "portfolio:roi" in facts:
        text += f" Portfolio ROI was {fmt_value(g('roi'), 'ratio')}."
        ids.append("portfolio:roi")
    if candidates:
        text += f" The highest-priority action is: {candidates[0]['action']}."
    return SummaryOut(text=text, fact_ids=ids)
