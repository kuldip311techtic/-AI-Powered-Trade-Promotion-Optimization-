"""One-file synthetic sample in the Developer Plan's input layout (fictional data, seeded).

1 retailer, 5 SKUs, 52 weeks (Monday week starts), two promotions per SKU with PLANTED lifts: +40%, +15%, -5%,
+25%, +60% (and a second event per SKU at a different lift). The truth is returned with the data and is never
read by the app; tests compare the app's lifts against it.

    python scripts/make_plan_sample.py            # writes poc/samples/plan_sample.csv (+ truth json)
"""

# ruff: noqa: E501  (instruction text and the sample table are data, kept on single lines)
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RETAILER = "SampleMart"
FUNDED_SHARE = 0.3  # share of the shelf discount the brand pays for
FEES = {"TPR": 100.0, "Feature": 300.0, "Display": 250.0, "BOGO": 300.0, "Feature+Display": 400.0}
# sku, name, base price, unit margin, base weekly units, [(planted lift %, discount %, promo type, [week idx])]
SKUS = [
    ("SKU-A", "Sample Crunch Bar", 3.49, 1.40, 900, [(40, 20, "TPR", [10, 11]), (35, 20, "Feature", [36, 37])]),
    ("SKU-B", "Sample Trail Mix", 4.99, 2.00, 600, [(15, 15, "TPR", [14, 15]), (18, 15, "Display", [40, 41])]),
    ("SKU-C", "Sample Oat Cups", 2.99, 1.10, 1200, [(-5, 10, "TPR", [8, 9]), (-4, 10, "TPR", [32, 33])]),
    ("SKU-D", "Sample Granola", 5.49, 2.30, 450, [(25, 25, "Feature", [20, 21]), (28, 25, "Feature+Display", [44, 45])]),
    ("SKU-E", "Sample Fruit Chews", 6.99, 2.90, 300, [(60, 30, "Feature+Display", [24, 25, 26]), (55, 30, "BOGO", [46, 47])]),
]  # fmt: skip


def make_plan_sample(
    seed: int = 7, start: str = "2024-01-01", n_weeks: int = 52, noise: float = 0.03, skus=None
) -> tuple[pd.DataFrame, list[dict]]:
    """(dataframe in the plan layout, truth = one dict per planted event)."""
    rng = np.random.default_rng(seed)
    d0 = date.fromisoformat(start)
    rows, truth = [], []
    for si, (sku, name, price, margin, base_units, events) in enumerate(skus or SKUS):
        phase = rng.uniform(0, 2 * np.pi)
        weeks = np.arange(n_weeks)
        season = 1 + 0.10 * np.sin(2 * np.pi * weeks / 52 + phase)
        trend = 1 + 0.0005 * weeks
        baseline = base_units * season * trend
        promo = {}
        for ei, (lift, disc, ptype, idx) in enumerate(events, start=1):
            pid = f"P{si + 1}{ei}"
            for w in idx:
                promo[w] = (pid, lift, disc, ptype)
            truth.append(
                {"promo_id": pid, "sku_id": sku, "planted_lift_pct": lift, "discount_pct": disc,
                 "weeks": idx, "baseline_units": [float(baseline[w]) for w in idx]}
            )  # fmt: skip
        for w in range(n_weeks):
            eps = rng.normal(0, noise)
            ws = d0 + timedelta(days=7 * w)
            if w in promo:
                pid, lift, disc, ptype = promo[w]
                units = baseline[w] * (1 + lift / 100) * (1 + eps)
                paid = price * (1 - disc / 100)
            else:
                units, paid, pid, disc, ptype = baseline[w] * (1 + eps), price, "", None, ""
            units = float(np.round(units))
            first = promo.get(w) is not None and (w - 1) not in promo
            spend = None
            if promo.get(w) is not None:
                ev_weeks = [x for x in promo if promo[x][0] == pid]
                if first:  # event total on the event's first week (the plan's rule)
                    funded = sum(baseline[x] for x in ev_weeks) * price * disc / 100
                    spend = float(np.round(FUNDED_SHARE * funded + FEES[ptype], 2))
            rows.append(
                {
                    "week_start": ws.isoformat(),
                    "retailer": RETAILER,
                    "sku_id": sku,
                    "sku_name": name,
                    "units": units,
                    "revenue_usd": float(np.round(units * paid, 2)),
                    "avg_price_usd": float(np.round(paid, 2)),
                    "base_price_usd": price,
                    "promo_flag": 1 if w in promo else 0,
                    "promo_id": pid or None,
                    "promo_type": ptype or None,
                    "discount_pct": disc,
                    "trade_spend_usd": spend,
                    "unit_margin_usd": margin,
                }
            )
    return pd.DataFrame(rows), truth


def main() -> int:
    out = ROOT / "poc" / "samples"
    out.mkdir(parents=True, exist_ok=True)
    df, truth = make_plan_sample()
    df.to_csv(out / "plan_sample.csv", index=False)
    (out / "plan_sample_truth.json").write_text(json.dumps(truth, indent=1))
    print(f"wrote {out / 'plan_sample.csv'}: {len(df)} rows, {df['sku_id'].nunique()} SKUs, "
          f"{df['week_start'].nunique()} weeks, {len(truth)} planted events")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
