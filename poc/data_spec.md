# Data Spec

All data is **SYNTHETIC** (fictional brand "SproutSnacks"). `make data` regenerates everything deterministically from `scripts/generate_data.py` and `config/generator_priors.yaml`.

## Schema
Three input tables (CSV, or three sheets of one workbook; column names are matched by alias and fuzzy match, see `config/default.yaml` `ingestion.column_aliases`).

| File | Columns | Example |
|---|---|---|
| `sales` | `week_ending`, `sku`, `retailer`, `units`, `avg_price`, `acv` | `2023-01-07, SS4420, Mass A, 349, 4.26, 63.4` |
| `promotions` | `event_code`, `sku`, `retailer`, `tactic`, `start_date`, `end_date`, `discount_per_unit`, `fixed_fee` | `PR-545449, SS4524, Mass A, Feature, 2023-03-19, 2023-03-29, 1.05, 950.0` |
| `products` | `sku`, `product_name`, `subcategory`, `pack_size`, `list_price`, `unit_cogs` | `SS4420, SproutSnacks Berry Bites, Fruit Snacks, 10 ct, 4.26, 2.12` |

Shape: 18 SKUs x 4 retailers x 104 Saturday weeks (about 7,490 sales rows), 150-166 promotion events, 6 tactics (TPR, Feature, Display, Feature+Display, BOGO, Other) written in the files with free-text labels ("Price Cut", "F&D", ...).

## Real vs synthetic
Everything is synthetic. A real client extract (2 years of weekly data in the same three tables) is needed before any claim about real accuracy. Real samples stay in `data/real/` (git-ignored), are never used for training, and are not used until the security blocker in `poc/blockers.md` is closed.

## Generator
- Seeds: 1 = `data/dev`, 2 = `data/test`, 3 = `data/demo` (messy workbook).
- Demand model: per-series base level, trend, seasonality (back-to-school, summer dip, Easter, Halloween, Thanksgiving, Christmas), regular-price and ACV steps, multiplicative noise (sigma 0.08-0.15).
- Promotions: tactic base lifts, depth response, pantry-loading dip after the event, and cannibalization of same-subcategory SKUs at the same retailer. Parameters are redrawn from the priors for each seed so dev and test differ.
- Planted data issues: 32 per split covering V1-V12 (duplicates, bad dates, unknown SKUs, negative units, price problems, stock-outs, missing weeks, swapped promo dates, overlapping promos, invalid discounts, unmapped tactics, bad product margins), listed in `data/planted_cases.md`.
- Independence: truth is computed from the generator's parameters (expected values before noise), never from the engine; the app never reads `data/*/truth/`.

## Splits
`data/dev/` for tuning, `data/test/` held out. Never tune on test. Thresholds changed during the build (noise band, S5 confidence cut-off) were tuned on dev only.

## Ground truth
`data/<split>/truth/` (read only by `make eval` and tests):
- `events_truth.csv`: per event baseline, gross incremental, dip, cannibalized, net units, trade spend, incremental margin, ROI, verdict, depth.
- `cannibal_truth.csv`: per event and victim SKU, cannibalized units and share of event gross.
- `baseline_truth.csv`: expected baseline units per SKU x retailer x week.
- `issues_truth.csv`: each planted data issue with code, file, locator, handling and rows affected.
- `planted_summary.json`: counts per planted case.
