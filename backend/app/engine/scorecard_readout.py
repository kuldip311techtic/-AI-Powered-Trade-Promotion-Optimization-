"""Scorecard AI readout, pure parts: facts from the results JSON, LLM input, checker, template fallback.

The readout is {headline, takeaways[3-4], try_next[2-3], caveats[]}. Every text cites fact_ids; every number
in a text must match a cited fact (derived from the results JSON) within display rounding. The checker reuses
the M4 grounding checker (numbers, names, causal claims) and adds scorecard rules: no forecasts, no
unexplained jargon,
every caveat in the results JSON carried through.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.engine import narrative as N
from app.engine.scorecard import cut_prefix, depth_band_labels

CUT_DIMS = {
    "by_tactic": ("tactic", "promo type"),
    "by_depth_band": ("depth_band", "depth band"),
    "by_sku": ("sku", "SKU"),
}
CUT_METRICS = {
    "n_events": ("count", "events"),
    "avg_lift_pct": ("pct", "average lift per event"),
    "total_incremental_units": ("units", "extra units in total"),
    "avg_incremental_units": ("units", "extra units per event"),
    "avg_roi": ("ratio", "return on trade spend"),
    "total_spend": ("usd", "trade spend"),
}


# --------------------------------------------------------------------------- facts
def results_facts(results: dict, cfg: dict) -> dict[str, dict]:
    """Every number the readout may cite, keyed by fact_id: {fact_id, value, unit, label}."""
    facts: dict[str, dict] = {}

    def add(fid, value, unit, label):
        if value is not None:
            facts[fid] = {"fact_id": fid, "value": float(value), "unit": unit, "label": label}

    S, B = results["summary"], results["baseline"]
    add("sum:n_events", S["n_events"], "count", "Promotions analysed")
    add("sum:n_skus", S["n_skus"], "count", "SKUs with promotions")
    add(
        "sum:total_incremental_units",
        S["total_incremental_units"],
        "units",
        "Extra units sold in promo weeks",
    )
    add("sum:avg_lift_pct", S["avg_lift_pct"], "pct", "Average lift per promotion")
    add("sum:overall_lift_pct", S["overall_lift_pct"], "pct", "Overall lift (all promo weeks together)")
    add("sum:total_spend", S["total_spend"], "usd", "Trade spend on record")
    add("sum:roi", S["roi"], "ratio", "Return on trade spend (events with margin and spend)")
    for key, lab in results["settings"]["verdicts"]["labels"].items():
        add(f"sum:verdict:{key}", S["verdict_counts"].get(lab, 0), "count", f"Promotions rated '{lab}'")
    for dim, (field, nice) in CUT_DIMS.items():
        for row in results["cuts"][dim]:
            for metric, (unit, label) in CUT_METRICS.items():
                add(
                    f"{cut_prefix(field, row[field])}:{metric}",
                    row.get(metric),
                    unit,
                    f"{row[field]} ({nice}): {label}",
                )
    R = cfg["scorecard"]["roi_reasons"]
    bench = (B.get("benchmark") or {}).get("overall") or {}
    warn = {w["code"]: w for w in results["data_quality"]["warnings"]}
    add(
        "qa:events_no_margin", S["events_without_roi"].get(R["margin"], 0), "count", "Events without a margin"
    )
    add(
        "qa:events_no_spend",
        S["events_without_roi"].get(R["spend"], 0),
        "count",
        "Events without trade spend",
    )
    add("qa:events_limited_baseline", B["events_with_limited_baseline"], "count", "Events on short histories")
    add("qa:min_clean_weeks", B["min_clean_weeks"], "weeks", "Clean weeks needed for a reliable baseline")
    n_low = sum(r["low_evidence"] for c in results["cuts"].values() for r in c)
    add("qa:low_evidence_cuts", n_low, "count", "Groupings with low evidence")
    add(
        "qa:low_evidence_threshold",
        results["settings"]["low_evidence_below_events"],
        "count",
        "Events needed",
    )
    add(
        "qa:events_unknown_tactic",
        S["events_unknown_tactic"],
        "count",
        "Promotions with an unknown promo type",
    )
    if bench.get("wape") is not None and bench.get("weeks"):
        add(
            "qa:benchmark_gap_pct",
            bench["wape"] * 100,
            "pct",
            "Gap to the source's own baseline, promo weeks",
        )
    if "V15" in warn:
        add(
            "qa:low_store_weeks", warn["V15"]["rows_affected"], "count", "Weekly rows with few stores selling"
        )
    if "V17" in warn:
        add(
            "qa:events_no_price_cut",
            warn["V17"]["rows_affected"],
            "count",
            "Promotions with no visible price cut",
        )
    return facts


def _metrics(facts: dict, prefix: str, names: dict) -> dict:
    return {
        m: {"fact_id": f"{prefix}:{m}", "display": N.fmt_value(facts[f"{prefix}:{m}"]["value"], u)}
        for m, (u, _) in names.items()
        if f"{prefix}:{m}" in facts
    }


def llm_input(results: dict, facts: dict, names: N.Names, cfg: dict) -> dict:
    """What the model sees: summary + cuts as (fact_id, display) pairs, caveats, vocabulary. No raw rows."""
    summary = {
        k: {
            "fact_id": f"sum:{k}",
            "display": N.fmt_value(facts[f"sum:{k}"]["value"], facts[f"sum:{k}"]["unit"]),
        }
        for k in (
            "n_events",
            "n_skus",
            "total_incremental_units",
            "avg_lift_pct",
            "overall_lift_pct",
            "total_spend",
            "roi",
        )
        if f"sum:{k}" in facts
    }
    summary["verdicts"] = {
        lab: {
            "fact_id": f"sum:verdict:{k}",
            "display": N.fmt_value(facts[f"sum:verdict:{k}"]["value"], "count"),
        }
        for k, lab in results["settings"]["verdicts"]["labels"].items()
        if f"sum:verdict:{k}" in facts
    }
    cuts = {}
    for dim, (field, _) in CUT_DIMS.items():
        cuts[dim] = [
            {
                field: row[field],
                "rank": row["rank"],
                "low_evidence": row["low_evidence"],
                "metrics": _metrics(facts, cut_prefix(field, row[field]), CUT_METRICS),
            }
            for row in results["cuts"][dim]
        ]
    return {
        "ranking_basis": results["summary"]["ranking_basis"],
        "roi_available": results["summary"]["roi_available"],
        "summary": summary,
        "cuts": cuts,
        "caveats": [
            {"caveat_id": c["id"], "text": c["text"], "fact_ids": c["fact_ids"]} for c in results["caveats"]
        ],
        "dataset": {
            "skus": sorted(names.skus),
            "retailers": sorted(names.retailers),
            "promo_types": sorted(names.tactics),
            "depth_bands": [*depth_band_labels(cfg), cfg["scorecard"]["cuts"]["unknown_depth_label"]],
            "verdict_labels": list(results["settings"]["verdicts"]["labels"].values()),
        },
    }


def names_for(results: dict, cfg: dict) -> N.Names:
    ev = results["events"]
    vocab = N.Vocab.from_config(cfg)
    extra = {str(w).lower() for w in cfg["scorecard"]["readout"]["extra_allowed_words"]}
    for lab in [
        *results["settings"]["verdicts"]["labels"].values(),
        cfg["scorecard"]["cuts"]["unknown_depth_label"],
    ]:
        extra |= {w.lower() for w in re.findall(r"[A-Za-z]+", lab)}
    vocab.allowed_words = vocab.allowed_words | extra
    return N.Names(
        {e["sku"] for e in ev},
        {e["retailer"] for e in ev},
        {e["tactic"] for e in ev},
        {e["subcategory"] for e in ev if e["subcategory"]},
        vocab,
    )


# --------------------------------------------------------------------------- structure
class TextOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    fact_ids: list[str] = Field(default_factory=list)


class CaveatOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    caveat_id: str
    text: str
    fact_ids: list[str] = Field(default_factory=list)


class ReadoutOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    headline: TextOut
    takeaways: list[TextOut]
    try_next: list[TextOut]
    caveats: list[CaveatOut]


def parse_readout(obj: dict) -> tuple[ReadoutOut | None, list[str]]:
    try:
        return ReadoutOut.model_validate(obj), []
    except ValidationError as exc:
        return None, [f"structure: {'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()][
            :10
        ]


# --------------------------------------------------------------------------- checker
NUMBER_WORDS = {
    **{w: i for i, w in enumerate(
        "two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen twenty".split(), start=2)},
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    "hundred": 100,
}  # fmt: skip
WORD_RE = re.compile(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", re.I)


def _signed(fact: dict, has_pct: bool, has_usd: bool) -> list[float]:
    v, u = fact["value"], fact["unit"]
    if has_usd:
        return [v] if u == "usd" else []
    if has_pct:
        return [v] if u == "pct" else [v * 100] if u == "ratio" else []
    return [v] if u in ("units", "count", "weeks") else []


def check_signs_and_words(text: str, cited: list[dict], remove: list[str], where: str) -> list[str]:
    """Beyond the shared number check: a number must carry the sign of the fact it matches ("lift 7.3%" is
    wrong when the fact is -7.3), and a number spelled out in words ("ten") is checked like a digit."""
    errs = []
    clean = N.SKU_RE.sub(" ", N._strip(text, remove))
    for m in N.NUM_RE.finditer(clean):
        dollar, digits, suffix = m.group(1), m.group(2), m.group(3)
        n = float(digits.replace(",", ""))
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        has_pct = suffix == "%"
        scale = {"k": 1e3, "m": 1e6}.get((suffix or "").lower(), 1.0) if suffix and not has_pct else 1.0
        tol = 0.5 * 10**-decimals * scale + 1e-9
        signs = {
            c < 0
            for f in cited
            for c in _signed(f, has_pct, bool(dollar))
            if abs(abs(c) - n * scale) <= tol and c != 0
        }
        before = clean[: m.start() - (1 if dollar else 0)].rstrip(" ") if m.start() else ""
        minus = (
            bool(before)
            and (before[-1] in "\u2212\u2013" or (before[-1] == "-" and not before[:-1][-1:].isalnum()))
            or bool(re.search(r"\b(minus|negative)\s*$", before, re.I))
        )
        if signs and minus not in signs:
            errs.append(
                f"{where}: number '{m.group(0)}' is written "
                f"{'negative' if minus else 'positive'} but the fact it matches is "
                f"{'positive' if minus else 'negative'}"
            )
    plain = [c for f in cited for c in _signed(f, False, False)]
    for m in WORD_RE.finditer(clean):
        n = NUMBER_WORDS[m.group(1).lower()]
        if not any(abs(abs(c) - n) <= 0.5 for c in plain):
            errs.append(f"{where}: the spelled-out number '{m.group(0)}' does not match any cited count")
    return errs


@dataclass
class Checked:
    errors: list[str]


def _items(out: ReadoutOut):
    yield "headline", out.headline.text, out.headline.fact_ids, True
    for i, t in enumerate(out.takeaways, 1):
        yield f"takeaway {i}", t.text, t.fact_ids, True
    for i, t in enumerate(out.try_next, 1):
        yield f"try_next {i}", t.text, t.fact_ids, True
    for c in out.caveats:
        yield f"caveat {c.caveat_id}", c.text, c.fact_ids, False


def check_readout(
    out: ReadoutOut, facts: dict[str, dict], names: N.Names, results: dict, cfg: dict
) -> list[str]:
    R = cfg["scorecard"]["readout"]
    errs: list[str] = []
    lo, hi = R["takeaways"]
    if not lo <= len(out.takeaways) <= hi:
        errs.append(f"takeaways: need {lo}-{hi} items, got {len(out.takeaways)}")
    lo, hi = R["try_next"]
    if not lo <= len(out.try_next) <= hi:
        errs.append(f"try_next: need {lo}-{hi} items, got {len(out.try_next)}")
    want = {c["id"] for c in results["caveats"]}
    got = [c.caveat_id for c in out.caveats]
    if set(got) != want or len(got) != len(set(got)):
        errs.append(f"caveats: must carry exactly these caveat_ids once each: {sorted(want)} (got {got})")
    bands = [*depth_band_labels(cfg), cfg["scorecard"]["cuts"]["unknown_depth_label"]]
    remove = [*bands, *names.skus, *names.retailers]
    all_text = []
    for where, text, fids, need_facts in _items(out):
        all_text.append(text)
        if not text.strip():
            errs.append(f"{where}: empty text")
        missing = [f for f in fids if f not in facts]
        if missing:
            errs.append(f"{where}: unknown fact_ids {missing[:5]}")
        if need_facts and not fids:
            errs.append(f"{where}: cites no facts")
        cited = [facts[f] for f in fids if f in facts]
        errs += N.check_numbers(text, cited, remove, where)
        errs += check_signs_and_words(text, cited, remove, where)
        if where.startswith("takeaway") and not (re.search(r"\d", text) or WORD_RE.search(text)):
            errs.append(f"{where}: a takeaway must quote at least one number from the results")
        errs += N.check_names(text, names, where, bands)
        errs += N.check_causal(text, where, [*names.vocab.causal, *R["causal_verbs"]])
        low = text.lower()
        for ph in R["forecast_phrases"]:
            if re.search(rf"\b{re.escape(ph.lower())}\b", low):
                errs.append(
                    f"{where}: forecast wording '{ph}' is not allowed; describe only what already happened"
                )
        for pat in R["unsupported_phrases"]:
            m = re.search(pat, low)
            if m:
                errs.append(
                    f"{where}: '{m.group(0)}' describes something the data does not show; use names only"
                )
        for term in R["jargon_banned"]:
            if re.search(rf"\b{re.escape(term.lower())}\b", low):
                errs.append(f"{where}: jargon '{term}' is not allowed; say it in plain words")
    joined = " ".join(all_text)
    for term, gloss in R["jargon_gloss"].items():
        if re.search(rf"\b{re.escape(term)}\b", joined, re.I) and not re.search(gloss, joined, re.I):
            errs.append(f"jargon: '{term}' is used but never explained in plain words")
    return errs


# --------------------------------------------------------------------------- template (fallback)
def _fv(facts, fid):
    return N.fmt_value(facts[fid]["value"], facts[fid]["unit"])


def template_readout(results: dict, facts: dict[str, dict], cfg: dict) -> ReadoutOut:
    S, cuts = results["summary"], results["cuts"]
    caveats = [
        CaveatOut(caveat_id=c["id"], text=c["text"], fact_ids=list(c["fact_ids"])) for c in results["caveats"]
    ]
    if S["n_events"] == 0:
        return ReadoutOut(
            headline=TextOut(
                text="No promotions were found in this data, so there is nothing to score.", fact_ids=[]
            ),
            takeaways=[],
            try_next=[],
            caveats=caveats,
        )
    by_roi = S["ranking_basis"] == "roi"
    basis_txt = "return on trade spend" if by_roi else "extra units"
    head = TextOut(
        text=(
            f"{_fv(facts, 'sum:n_events')} promotions sold "
            f"{_fv(facts, 'sum:total_incremental_units')} extra units "
            f"compared with normal sales, an average lift of {_fv(facts, 'sum:avg_lift_pct')} per promotion."
        ),
        fact_ids=["sum:n_events", "sum:total_incremental_units", "sum:avg_lift_pct"],
    )

    def line(dim, row, lead):
        field = CUT_DIMS[dim][0]
        pre = cut_prefix(field, row[field])
        ids = [f"{pre}:n_events", f"{pre}:avg_lift_pct", f"{pre}:total_incremental_units"]
        txt = (
            f"{lead} {row[field]}: {facts[ids[1]]['value']:.1f}% average lift and "
            f"{_fv(facts, ids[2])} extra units across {_fv(facts, ids[0])} events"
        )
        if by_roi and f"{pre}:avg_roi" in facts:
            ids.append(f"{pre}:avg_roi")
            txt += f", with a return on trade spend of {_fv(facts, ids[3])}"
        txt += " (low evidence)." if row["low_evidence"] else "."
        return TextOut(text=txt, fact_ids=ids)

    take: list[TextOut] = []
    pool = [("by_tactic", "first", "Top promo type, ranked by " + basis_txt + ":"),
            ("by_depth_band", "first", "Best depth band, ranked by " + basis_txt + ":"),
            ("by_sku", "first", "Top SKU, ranked by " + basis_txt + ":"),
            ("by_tactic", "last", "Weakest promo type:")]  # fmt: skip
    for dim, which, lead in pool:
        rows = cuts[dim]
        if not rows or (which == "last" and len(rows) < 2):
            continue
        take.append(line(dim, rows[0] if which == "first" else rows[-1], lead))
    if len(take) < 3 and "sum:overall_lift_pct" in facts:
        take.append(
            TextOut(
                text=f"All promo weeks together sold {_fv(facts, 'sum:overall_lift_pct')} more than normal.",
                fact_ids=["sum:overall_lift_pct"],
            )
        )
    if len(take) < 3:
        take.append(
            TextOut(text=f"The promotions cover {_fv(facts, 'sum:n_skus')} SKUs.", fact_ids=["sum:n_skus"])
        )
    if by_roi:
        take = take[:3] + [
            TextOut(
                text=(
                    f"Overall return on trade spend (profit earned for each dollar spent) was "
                    f"{_fv(facts, 'sum:roi')}."
                ),
                fact_ids=["sum:roi"],
            )
        ]
    take = take[: cfg["scorecard"]["readout"]["takeaways"][1]]

    nxt: list[TextOut] = []
    if cuts["by_tactic"]:
        r = cuts["by_tactic"][0]
        pre = cut_prefix("tactic", r["tactic"])
        nxt.append(
            TextOut(
                text=f"Try more {r['tactic']} promotions: they ranked first by {basis_txt}"
                + (" (low evidence)." if r["low_evidence"] else "."),
                fact_ids=[f"{pre}:n_events"],
            )
        )
    solid = [
        r
        for r in cuts["by_depth_band"]
        if not r["low_evidence"] and r["depth_band"] in depth_band_labels(cfg)
    ]
    if solid:
        r = solid[0]
        pre = cut_prefix("depth_band", r["depth_band"])
        nxt.append(
            TextOut(
                text=f"Try the {r['depth_band']} depth band on more SKUs: it ranked best of the bands "
                "with enough events.",
                fact_ids=[f"{pre}:n_events"],
            )
        )
    if not S["roi_available"]:
        nxt.append(
            TextOut(
                text="Add profit margin per unit so promotions can be ranked by return on trade spend, "
                "not only by extra units.",
                fact_ids=["sum:n_events"],
            )
        )
    elif "qa:low_evidence_cuts" in facts and facts["qa:low_evidence_cuts"]["value"] > 0:
        nxt.append(
            TextOut(
                text="Run the groupings marked low evidence a few more times before changing the plan.",
                fact_ids=["qa:low_evidence_cuts"],
            )
        )
    while len(nxt) < cfg["scorecard"]["readout"]["try_next"][0]:
        nxt.append(
            TextOut(
                text="Re-check this scorecard after the next promotions have run.", fact_ids=["sum:n_events"]
            )
        )
    nxt = nxt[: cfg["scorecard"]["readout"]["try_next"][1]]
    return ReadoutOut(headline=head, takeaways=take, try_next=nxt, caveats=caveats)
