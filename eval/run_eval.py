"""make eval: run the SAME pipeline the app uses (ingestion service -> run_analysis) on data/test, score it.

Scores are SYNTHETIC. This is the only code allowed to read data/*/truth/ (rule 9).
Tune on data/dev, score on data/test (rule 10).
Scores S1-S7 plus the hand-check; S8 (human expert) is never computed. Run with `make eval`.
"""

from __future__ import annotations

import os

os.environ.setdefault(
    "TPO_MODE", "classic"
)  # eval scores the classic engine against the synthetic truths

import argparse
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(
    0, str(ROOT)
)  # so `python eval/run_eval.py` can import the `eval` package

from app.db import tenant as T  # noqa: E402
from app.db.models import (  # noqa: E402
    CannibalPair,
    EventResult,
    Finding,
    LLMCall,
    Product,
    Recommendation,
    SalesWeek,
    ValidationIssue,
)
from app.db.session import SessionLocal, init_db, reset_engine  # noqa: E402
from app.engine.narrative import Names, Vocab  # noqa: E402
from app.services import analysis as analysis_svc  # noqa: E402
from app.services import ingestion as ingestion_svc  # noqa: E402
from app.storage import LocalDiskStorage  # noqa: E402
from eval import hand_check, speed_cost  # noqa: E402
from eval.metrics import (  # noqa: E402
    per_event_table,
    score_s1,
    score_s2,
    score_s3,
    score_s4,
    score_s5,
    score_s6,
    worst_events,
)

NOT_YET = "not yet scored"
CRITERIA = {
    "S1": ">= 95% of planted data issues found, 0 silent drops",
    "S2": "total gross incremental within 10% and >= 80% of events within 20%",
    "S3": ">= 90% of events with the correct ROI sign",
    "S4": "Spearman >= 0.8 on tactic x depth ROI ranking",
    "S5": "cannibalization recall >= 80% and precision >= 70%",
    "S6": "100% of narrative cards grounded",
    "S7": "<= 2 minutes for ~10k rows, plus cost per run",
    "S8": "human expert rates >= 8/10 cards useful (never computed)",
}


def score_s7(m: dict) -> dict:
    """S7: upload-to-readout time on ~10k rows against the 2-minute target, plus LLM cost per run
    (measured in template mode, estimated for a live run)."""
    est = m.get("live_llm_estimate") or {}
    return {
        "value": m["seconds"]["total"],
        "unit": "seconds",
        "rows_total": m["rows_total"],
        "seconds": m["seconds"],
        "n_events": m["n_events"],
        "llm_cost_usd_measured": m["llm_cost_usd_template_mode"],
        "llm_cost_usd_live_estimate": est.get("cost_usd_per_run"),
        "live_estimate": est or None,
        "status": "PASS" if m["pass_time"] else "FAIL",
        "note": m.get("note"),
    }


def run_hand_check(collected: dict | None) -> dict:
    """Hand-check workbook (live Excel formulas) vs the engine, on the same pipeline run.

    Only meaningful on data/test.
    """
    if collected is None:
        return {"status": "not run", "note": "hand-check is defined on data/test only"}
    if not hand_check.WORKBOOK.exists():
        from eval import (
            build_hand_check,
        )  # rebuild only when the committed file is missing

        build_hand_check.build()
    fixture = hand_check.read_fixture()
    fallback = hand_check.run_pipeline(
        "test",
        files=hand_check.trim_series_files(
            hand_check.read_split_files("test"), **fixture
        ),
    )
    return hand_check.evaluate(collected, fallback)


def run_eval(split: str = "test", out_path: Path | None = None) -> dict:
    data_dir = ROOT / "data" / split
    files = [
        (f"{n}.csv", (data_dir / f"{n}.csv").read_bytes())
        for n in ("sales", "promotions", "products")
    ]
    with tempfile.TemporaryDirectory() as tmp:
        reset_engine(f"sqlite:///{tmp}/eval.sqlite")
        init_db()
        session = SessionLocal()
        try:
            ds = ingestion_svc.ingest_dataset(
                session,
                files,
                name=f"{split} (eval)",
                storage=LocalDiskStorage(Path(tmp) / "storage"),
            )
            run = analysis_svc.create_run(session, ds.id)
            run = analysis_svc.run_analysis(
                run.id, session=session
            )  # same entry point as the app
            sub_of = {
                p.sku: p.subcategory
                for p in T.fetch_all(
                    session, Product, None, Product.dataset_id == ds.id
                )
            }
            ems = T.fetch_all(session, EventResult, None, EventResult.run_id == run.id)
            est = pd.DataFrame(
                [
                    {
                        "event_code": e.event_code,
                        "gross_incremental_units": e.gross_incremental_units,
                        "roi": e.roi if e.roi is not None else float("nan"),
                        "verdict": e.verdict,
                        "tactic": e.tactic,
                        "depth_band": e.depth_band,
                        "trade_spend": e.trade_spend,
                        "incremental_margin": e.incremental_margin
                        if e.incremental_margin is not None
                        else float("nan"),
                        "subcategory": sub_of.get(e.sku),
                    }
                    for e in ems
                ],
                columns=[
                    "event_code",
                    "gross_incremental_units",
                    "roi",
                    "verdict",
                    "tactic",
                    "depth_band",
                    "trade_spend",
                    "incremental_margin",
                    "subcategory",
                ],
            )
            pairs = pd.DataFrame(
                [
                    {
                        "event_code": c.event_code,
                        "victim_sku": c.victim_sku,
                        "confidence": c.confidence,
                    }
                    for c in T.fetch_all(
                        session, CannibalPair, None, CannibalPair.run_id == run.id
                    )
                ],
                columns=["event_code", "victim_sku", "confidence"],
            )
            cfg = run.config_snapshot
            collected = (
                hand_check.collect(session, run, ds) if split == "test" else None
            )  # for the hand-check below
            facts = {
                f.fact_id: {
                    "fact_id": f.fact_id,
                    "value": f.value,
                    "unit": f.unit,
                    "label": f.label,
                }
                for f in T.fetch_all(session, Finding, None, Finding.run_id == run.id)
            }
            recs = [
                {
                    "candidate": r.candidate,
                    "card": r.card,
                    "rule_id": r.rule_id,
                    "source": r.source,
                }
                for r in sorted(
                    T.fetch_all(
                        session, Recommendation, None, Recommendation.run_id == run.id
                    ),
                    key=lambda r: r.rank,
                )
            ]
            names = Names(
                set(sub_of),
                {
                    s.retailer
                    for s in T.fetch_all(
                        session, SalesWeek, None, SalesWeek.dataset_id == ds.id
                    )
                },
                {e.tactic for e in ems},
                set(sub_of.values()),
                Vocab.from_config(cfg),
            )
            narrative = run.narrative or {}
            llm_cost = sum(
                c.cost_usd
                for c in T.fetch_all(session, LLMCall, None, LLMCall.run_id == run.id)
            )
            run_info = {
                "status": run.status,
                "engine_version": run.engine_version,
                "message": run.message,
                "timings": run.timings,
                "n_event_metrics": len(ems),
            }
            accounting, issue_counts = (
                ds.row_accounting,
                ds.summary.get("issue_counts", {}),
            )
            found_issues = [
                {
                    "code": i.code,
                    "file": i.file,
                    "locator": i.locator,
                    "handling": i.handling,
                    "rows_affected": i.rows_affected,
                }
                for i in T.fetch_all(
                    session, ValidationIssue, None, ValidationIssue.dataset_id == ds.id
                )
            ]
        finally:
            session.close()
    truth = pd.read_csv(
        data_dir / "truth" / "events_truth.csv"
    )  # eval only: truth is never read by the app
    table = per_event_table(truth, est)
    worst = worst_events(table, 10)
    tuning = split != "test"
    metrics = {
        k: {
            "criterion": v,
            "status": "never computed" if k == "S8" else NOT_YET,
            "value": None,
        }
        for k, v in CRITERIA.items()
    }
    metrics["S2"] = {"criterion": CRITERIA["S2"], **score_s2(table)}
    metrics["S3"] = {"criterion": CRITERIA["S3"], **score_s3(table)}
    metrics["S4"] = {"criterion": CRITERIA["S4"], **score_s4(truth, est)}
    s5cfg = cfg["cannibalization"]["s5_match"]
    metrics["S5"] = {
        "criterion": CRITERIA["S5"],
        **score_s5(
            pd.read_csv(data_dir / "truth" / "cannibal_truth.csv"),
            truth,
            pairs,
            s5cfg["min_confidence"],
            s5cfg["planted_min_share_of_gross"],
        ),
    }
    b1, b2 = cfg["metrics"]["depth_bands"]
    bands = [
        f"<={round(b1 * 100)}%",
        f"{round(b1 * 100) + 1}-{round(b2 * 100)}%",
        f">{round(b2 * 100)}%",
    ]
    metrics["S6"] = {
        "criterion": CRITERIA["S6"],
        **score_s6(
            recs,
            narrative.get("executive_summary"),
            facts,
            names,
            bands,
            narrative.get("mode", "none"),
            llm_cost,
        ),
    }
    metrics["S1"] = {
        "criterion": CRITERIA["S1"],
        **score_s1(
            pd.read_csv(data_dir / "truth" / "issues_truth.csv"),
            found_issues,
            accounting,
        ),
    }
    if not tuning:
        metrics["S7"] = {
            "criterion": CRITERIA["S7"],
            **score_s7(speed_cost.measure(split)),
        }
    results = {
        "hand_check": run_hand_check(collected),
        "label": "SYNTHETIC"
        if not tuning
        else "SYNTHETIC (dev: tuning only, not a score)",
        "split": split,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pipeline": "ingestion_svc.ingest_dataset -> analysis_svc.run_analysis (same as the app)",
        "run": run_info,
        "ingestion_row_accounting": accounting,
        "ingestion_issue_counts": issue_counts,
        "metrics": metrics,
        "narrative": {
            "mode": narrative.get("mode"),
            "notes": narrative.get("notes"),
            "executive_summary": narrative.get("executive_summary"),
            "cards_sample": [
                {
                    "rank": r["candidate"]["rank"],
                    "rule_id": r["rule_id"],
                    "source": r["source"],
                    **r["card"],
                }
                for r in recs[:2]
            ],
        },
        "n_truth_events": len(truth),
        "n_events_with_estimates": int(table["est_gross"].notna().sum()),
        "per_event_error": table.where(table.notna(), None).to_dict("records"),
        "worst_10_events": worst.where(worst.notna(), None).to_dict("records"),
        "worst_10_note": None if len(worst) else "no engine estimates",
    }
    out_path = out_path or (
        ROOT / "eval" / ("results.json" if not tuning else "results_dev.json")
    )
    out_path.write_text(json.dumps(results, indent=2))
    return results


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--split",
        default="test",
        choices=["test", "dev"],
        help="dev is for tuning only; scores are reported on test",
    )
    args = ap.parse_args(argv)
    r = run_eval(args.split)
    print(
        f"[{r['label']}] split={r['split']} truth_events={r['n_truth_events']} "
        f"with_estimates={r['n_events_with_estimates']}"
    )
    for k, v in r["metrics"].items():
        print(
            f"  {k}: {v['status']}"
            + (f"  value={v['value']}" if v.get("value") is not None else "")
            + f"  ({v['criterion']})"
        )
    hc = r["hand_check"]
    if hc["status"] != "not run":
        print("  " + hand_check.summary_line(hc))
        for e in hc.get("events", []):
            bad = [k for k, m in e["metrics"].items() if not m["pass"]]
            outcome = (
                "ok: all " + str(len(e["metrics"])) + " metrics match"
                if not bad
                else "MISMATCH on " + ", ".join(bad)
            )
            print(
                f"    {e['event']} {e['tactic']:<8} {e['baseline_method']:<16} {outcome}"
            )
        for m in hc.get("mismatches", []) + hc.get("input_mismatches", []):
            print("    mismatch:", m)
    print(
        "wrote",
        "eval/results.json" if args.split == "test" else "eval/results_dev.json",
    )
    if hc["status"] == "FAIL":
        sys.exit(1)


if __name__ == "__main__":
    main()
