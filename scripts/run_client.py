"""Run scorecard mode on the client's two files: results JSON + (optionally) the AI readout.

    backend/.venv/bin/python scripts/run_client.py --account <TPM account> [--readout] [--out PATH]
        [--consumption PATH] [--tpm PATH] [--margins CSV] [--margin-pct 0.35]

The account is never hard-coded: pass --account or set TPO_CLIENT_ACCOUNT. The repo is public, so nothing
derived from the client files is written inside it: --out must point outside the repo. The LLM call log
(llm_call, with the full prompt and response) goes to an in-memory SQLite database, never the app database.
--readout sends the results JSON's numbers (not the raw rows) to the configured LLM provider.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.config import default_config  # noqa: E402
from app.engine.client_import import build_client_data, load_unit_margins  # noqa: E402
from app.engine.scorecard import run_scorecard  # noqa: E402


def read_margins(path: str) -> dict[str, float]:
    p = Path(path)
    df = pd.read_csv(p) if p.suffix.lower() == ".csv" else pd.read_excel(p)
    return load_unit_margins(df)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--account", default=os.environ.get("TPO_CLIENT_ACCOUNT"))
    ap.add_argument(
        "--consumption", default=str(ROOT / "data/client/Consumption_Data_TEST.xlsx")
    )
    ap.add_argument("--tpm", default=str(ROOT / "data/client/TPM_Data.xlsx"))
    ap.add_argument(
        "--margins", help="optional CSV/XLSX with sku and unit_margin columns"
    )
    ap.add_argument(
        "--margin-pct", type=float, help="margin as a share of the regular price"
    )
    ap.add_argument(
        "--readout",
        action="store_true",
        help="also generate the AI readout (calls the LLM)",
    )
    ap.add_argument(
        "--out", help="write the results JSON here (must be outside the repo)"
    )
    a = ap.parse_args()
    cfg = default_config()
    cfg["mode"] = "scorecard"
    if a.margin_pct is not None:
        cfg["scorecard"]["margin_pct"] = a.margin_pct
    account = a.account or cfg["client"]["tpm"].get("account")
    if not account:
        ap.error("no TPM account: pass --account or set TPO_CLIENT_ACCOUNT")
    if a.out and ROOT in Path(a.out).resolve().parents:
        ap.error(
            "--out must be outside the repo (the repo is public; the results come from client data)"
        )

    cons = pd.read_excel(a.consumption, sheet_name=0)
    tpm = pd.read_excel(a.tpm, sheet_name=cfg["client"]["tpm"]["sheet"])
    margins = read_margins(a.margins) if a.margins else None
    data, ccfg = build_client_data(cons, tpm, cfg, account, margins)
    sc = run_scorecard(
        data.products,
        data.sales,
        data.promotions,
        ccfg,
        issues=data.issues,
        accounting=data.accounting,
        extra={"event_matching": data.counts},
    )
    results = sc.results

    if a.readout:
        from app.db.models import LLMCall
        from app.db.session import SessionLocal, init_db, reset_engine
        from app.services import scorecard as svc

        reset_engine(
            "sqlite://"
        )  # the llm_call log (full prompt and response) stays in memory
        init_db()
        session = SessionLocal()
        results["readout"] = svc.generate_readout(session, ccfg, None, results)
        results["readout"]["llm_calls"] = [
            {
                "model": c.model,
                "temperature": c.temperature,
                "tokens": [c.prompt_tokens, c.completion_tokens],
                "cost_usd": c.cost_usd,
                "status": c.status,
                "prompt_chars": len(c.prompt_text or ""),
                "response_chars": len(c.response_text or ""),
            }
            for c in session.query(LLMCall).all()
        ]
        session.close()

    text = json.dumps(results, indent=2, ensure_ascii=False, allow_nan=False)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"wrote {a.out} ({len(text):,} bytes)", file=sys.stderr)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
