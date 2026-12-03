"""Generate extra SYNTHETIC datasets for manual testing: data/extra/<name>/ (same layout as data/test).

Uses the same generator and priors as `make data`, with new seeds, so dev (seed 1) and test (seed 2) are not
touched. These sets are for clicking through the app only: they are not part of `make eval` and must not
be used to tune thresholds (CLAUDE.md rule 10).

Usage: backend/.venv/bin/python scripts/generate_extra.py [--seeds 11 12 13]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import generate_data as gen  # noqa: E402

RESERVED_SEEDS = set(gen.SPLITS.values()) | {3}  # dev, test, demo workbook


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, nargs="+", default=[11, 12, 13])
    ap.add_argument("--out", default=str(ROOT / "data" / "extra"))
    args = ap.parse_args(argv)
    clash = RESERVED_SEEDS & set(args.seeds)
    if clash:
        ap.error(f"seeds {sorted(clash)} are used by dev/test/demo; pick others")
    priors = gen.load_priors()
    out = Path(args.out)
    for seed in args.seeds:
        s = gen.write_split(f"seed{seed}", seed, out, priors)
        print(
            f"seed{seed}:",
            {
                k: s[k]
                for k in (
                    "n_events",
                    "events_by_verdict",
                    "n_issues",
                    "sales_rows_in_file",
                )
            },
        )
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
