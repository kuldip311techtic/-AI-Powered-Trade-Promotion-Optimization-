"""S7: time from upload to readout on ~10k rows (target <= 2 minutes) and LLM cost per run.

Speed is measured through the real HTTP API (upload -> validate -> Run analysis -> overview, scorecard,
recommendations), in-process with FastAPI's TestClient, on a ~10k-row dataset built by cloning one retailer
of data/test (so every row is a real, well-formed row; nothing is invented).

Cost: with no LLM API key the app runs in template mode and a run costs $0.00. To size the cost of a
LIVE run without a key we replay the run with a stand-in transport that sees the REAL prompt the app builds
and returns the template narrative; tokens are ESTIMATED (characters / 4) and priced with config
llm.pricing_usd_per_mtok (a placeholder).
The estimate is labelled as an estimate. Replace it with the logged llm_call cost once a key is available.
"""

from __future__ import annotations

import os

os.environ.setdefault(
    "TPO_MODE", "classic"
)  # eval scores the classic engine against the synthetic truths

import json
import math
import sys
import tempfile
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.db import tenant as T  # noqa: E402
from app.db.models import LLMCall  # noqa: E402
from app.db.session import SessionLocal, init_db, reset_engine  # noqa: E402
from app.llm import LLMResponse  # noqa: E402
from app.llm import provider as llm_provider  # noqa: E402
from app.services import analysis as analysis_svc  # noqa: E402
from app.services import ingestion as ingestion_svc  # noqa: E402
from app.storage import LocalDiskStorage  # noqa: E402

TARGET_ROWS = 10_000
TARGET_SECONDS = 120.0


def build_10k(split: str = "test") -> list[tuple[str, bytes]]:
    """data/<split> plus a clone of its last retailer: ~9.4k sales rows + ~200 promo rows."""
    d = ROOT / "data" / split
    sales, promos, products = (
        pd.read_csv(d / f"{n}.csv", dtype=str, keep_default_na=False)
        for n in ("sales", "promotions", "products")
    )
    clone = sorted(sales["retailer"].unique())[-1]
    s2, p2 = (
        sales[sales["retailer"] == clone].copy(),
        promos[promos["retailer"] == clone].copy(),
    )
    s2["retailer"], p2["retailer"] = f"{clone} (copy)", f"{clone} (copy)"
    p2["event_code"] = p2["event_code"] + "-C"
    return [
        ("sales.csv", pd.concat([sales, s2]).to_csv(index=False).encode()),
        ("promotions.csv", pd.concat([promos, p2]).to_csv(index=False).encode()),
        ("products.csv", products.to_csv(index=False).encode()),
    ]


def _est_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


def measure(split: str = "test") -> dict:
    files = build_10k(split)
    rows = {
        n.split(".")[0]: len(pd.read_csv(__import__("io").BytesIO(b))) for n, b in files
    }
    out: dict = {
        "split": split,
        "rows": rows,
        "rows_total": sum(rows.values()),
        "target_rows": TARGET_ROWS,
        "target_seconds": TARGET_SECONDS,
    }
    from app.main import app

    with tempfile.TemporaryDirectory() as tmp:
        reset_engine(f"sqlite:///{tmp}/speed.sqlite")
        init_db()
        storage = LocalDiskStorage(Path(tmp) / "storage")
        orig = ingestion_svc.get_storage
        ingestion_svc.get_storage = lambda cfg=None: storage
        try:
            with TestClient(app) as c:
                t0 = time.perf_counter()
                up = c.post(
                    "/api/datasets", files=[("files", (n, b)) for n, b in files]
                )
                t_upload = time.perf_counter()
                ds = up.json()
                run = c.post("/api/runs", json={"dataset_id": ds["id"]}).json()
                t_run = time.perf_counter()
                for path in ("", "/scorecard", "/recommendations", "/tactics"):
                    assert c.get(f"/api/runs/{run['id']}{path}").status_code == 200
                t_read = time.perf_counter()
                out["seconds"] = {
                    "upload_and_validate": round(t_upload - t0, 2),
                    "run_analysis": round(t_run - t_upload, 2),
                    "readout": round(t_read - t_run, 2),
                    "total": round(t_read - t0, 2),
                }
                out["n_events"] = run["n_events"]
                out["llm_cost_usd_template_mode"] = run["llm_cost_usd"]
        finally:
            ingestion_svc.get_storage = orig
        out["pass_time"] = (
            out["seconds"]["total"] <= TARGET_SECONDS
            and out["rows_total"] >= 0.9 * TARGET_ROWS
        )

        # Live-LLM cost estimate: replay the narrative step with a stand-in transport that returns the
        # template cards.
        session = SessionLocal()
        try:
            run_row = analysis_svc.create_run(session, ds["id"])
            prompts: list[tuple[str, str]] = []
            template_json: dict = {}

            def transport(model, temperature, max_tokens, system, user):
                prompts.append((system, user))
                text = json.dumps(template_json)
                return LLMResponse(text, _est_tokens(system + user), _est_tokens(text))

            # pass 1: template mode, to obtain the template narrative as the stand-in answer
            first = analysis_svc.run_analysis(run_row.id, session=session)
            from app.db.models import Recommendation

            recs = sorted(
                T.fetch_all(
                    session, Recommendation, None, Recommendation.run_id == first.id
                ),
                key=lambda r: r.rank,
            )
            template_json.update(
                {
                    "executive_summary": {
                        "text": first.narrative["executive_summary"]["text"],
                        "fact_ids": first.narrative["executive_summary"]["fact_ids"],
                    },
                    "cards": [{"rule_id": r.rule_id, **r.card} for r in recs],
                }
            )
            second_row = analysis_svc.create_run(session, ds["id"])
            second = analysis_svc.run_analysis(
                second_row.id, session=session, llm_transport=transport
            )
            calls = T.fetch_all(session, LLMCall, None, LLMCall.run_id == second.id)
            out["live_llm_estimate"] = {
                "basis": "ESTIMATE: tokens = characters / 4 of the real prompt and of a template-length "
                "answer; pricing is config llm.pricing_usd_per_mtok (placeholder)",
                "model": calls[0].model if calls else None,
                "provider": llm_provider(),
                "calls": len(calls),
                "input_tokens": sum(c.prompt_tokens for c in calls),
                "output_tokens": sum(c.completion_tokens for c in calls),
                "cost_usd_per_run": round(sum(c.cost_usd for c in calls), 4),
                "narrative_mode": second.narrative.get("mode"),
                "note": "one call per run when the first answer is grounded; a retry doubles it",
            }
        finally:
            session.close()
    out["note"] = (
        "Template mode (no LLM API key): LLM cost per run is $0.00. "
        "Live-mode cost is an estimate until a key is available."
        if out["llm_cost_usd_template_mode"] == 0
        else ""
    )
    return out


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
