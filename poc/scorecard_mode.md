# Scorecard mode (client files)

Importers for a consumption export and a TPM "Allowances" export, an event builder, and a benchmark. Code:
`backend/app/engine/client_import.py`. Config: the `client:` block of `config/default.yaml`. Run:
`backend/.venv/bin/python scripts/run_client.py --account <TPM account>` (prints to the terminal only).

This repo is public. Client files live in `data/client/` (git-ignored). Nothing derived from them is committed, and
the TPM account name is passed at run time, never stored in config.

## Rules implemented
- Consumption: headers map through `client.consumption.column_aliases`. The source's own baseline is kept as
  `benchmark_baseline`; only `benchmark_wape` reads it, the engine never does.
- 0 units with no price (and no dollars) = a missing week, not zero sales (V14). 0 units with a price is real.
- Weeks under `min_stores` are flagged (V15) and kept. SKUs with `exclude_skus_with_weeks_at_most` weeks or fewer
  are excluded (V16).
- TPM: only the configured account (any of the three account columns), not Cancelled, Performance Type TPR /
  Display / Feature & Display. Only columns named in config are read, so person-name columns never get in.
- Window = Retail Event dates, else Allowance dates. Depth = 1 - promoted / everyday shelf price.
- Spend = actual, else LE, else forecast, and the basis is recorded. Lump Sum rows are fixed fees. Rate x units is
  never used.
- Events: one per run of consecutive Promo_1 = 1 weeks per SKU. A TPM promotion attaches when the product family
  matches and its window covers at least `events.min_days` days of an event week. Spend is split across the
  family's SKUs by units in the event weeks. No match: tactic Unknown, depth and spend missing (n/a, never zero).
- A promotion with no visible price cut is kept with warning V17.

## Defaults to confirm
- **No unit cost in the consumption file**, so margin is invalid and every ROI shows n/a. Set
  `scorecard.margin_pct` (share of the regular price) only if the client confirms a margin, or add a `Margins`
  sheet (columns `sku`, `unit_margin`) to the consumption workbook.
- A spend figure of 0 or blank counts as "not available" and the next one in the chain is tried.
- When several TPM promotions match one event, the one covering the most event weeks wins (ties: earliest start).
- `min_visible_price_cut` (2%) for V17.
- The benchmark is WAPE = sum |ours - theirs| / sum theirs, over the weeks the engine treats as promo weeks.
- Thin-distribution weeks are only flagged; they still feed the baseline.

## Upload formats (API)
`POST /api/datasets` accepts, in scorecard mode, three layouts and picks by the headers it finds:
1. **Consumption + TPM** (`Allowances` sheet; optional `Margins` sheet): runs the importers above. The account comes
   from `TPO_CLIENT_ACCOUNT`, the tenant setting `client.tpm.account`, or the only account in the TPM sheet.
2. **One file in the Developer Plan layout** (`week_start`, `sku_id`, ... see `config/default.yaml` `plan_input`,
   code `backend/app/engine/plan_import.py`): week ending = week start + 6 days (the weekday is kept on the dataset and
   used by the run), depth = `discount_pct`, trade spend = the sum of `trade_spend_usd` over the event's weeks, unit
   margin = the per-SKU sheet or `unit_margin_usd`. Missing required column, dates that do not parse, a `promo_flag`
   other than 0/1, or promo weeks with no `promo_type` / `discount_pct` / `trade_spend_usd` column are rejected
   (HTTP 422) with a message naming the column and the file rows.
3. Three tables (sales, promotions, products): unchanged.
The dataset summary records `input_format` and `week_ending_day`; a dataset with an explicit `input_format` carries
its own depth and trade spend (`promo_event.depth`, `promo_event.trade_spend`), so a missing spend is "needs spend
data" and never a guess.

## Incremental units and the dip
`scorecard.subtract_post_promo_dip: true` (the Developer Plan): incremental units = actual - baseline over the promo
weeks - the dip below baseline in the 2 weeks after (only drops beyond normal week-to-week variation count, the
existing `metrics.dip_sigma` rule). Lift and ROI use that number. Set it to `false` for the gross figure.

## Out of scope for the PoC (Developer Plan: Phase 1)
Multiple retailers or banners (a file with several is accepted with warning P1), complex data mapping for
Circana / NielsenIQ / SPINS formats, cannibalisation, halo and pantry-loading effects beyond the post-promo dip,
forecasting and the "what to run next" optimiser, a polished dashboard, saved history and user management. The
classic-mode code for cannibalisation, R1-R6 cards, shortlist and Past runs stays in the repo but is hidden in
scorecard mode. The only access control is the optional hosted-demo password (`TPO_BASIC_AUTH_PASSWORD`).

## Where we differ from the Developer Plan (on purpose)
- **ROI default.** `roi_formula: standard` = (incremental units x margin - spend) / spend. The plan's version also
  subtracts baseline units x discount per unit; it is `roi_formula: plan` (with `spend_includes_discount_funding`
  to drop that term). Which one is right depends on whether `trade_spend_usd` already funds the discount: the plan
  lists that as an open question for the prospect, so it is a switch, not a guess. On the sample file the plan
  formula rates every event Lost money, the standard formula gives a mix.
- **Baseline order.** A regression on non-promo weeks (week-of-year Fourier terms, trend, observed non-promo
  price) is tried first; the plan's rolling median of the 8 nearest non-promo weeks is the fallback. The regression's
  price term is the observed non-promo price, not `base_price_usd`. numpy least squares is used; `statsmodels` is in
  `requirements.txt` from the starter but not imported.
- **Dip.** Only a shortfall clearly beyond normal variation (`metrics.dip_sigma` = 1.5 residual standard deviations)
  in the 2 weeks after counts, not every week below baseline, so noise does not bias every lift downward.
- **Missing weeks** are flagged (V7) and the series is analysed as is; they are never filled with zero units.
- **Cuts** report the pooled ROI of a group (sum of margin and spend), not the mean of event ROIs.
- **Readout input** is the results summary, cuts, data-quality counts and caveats (no event table). The checker
  matches numbers to cited facts within display rounding, requires the sign to match, checks numbers spelled out
  in words, and requires each takeaway to quote a number.
- **Scope checks** (one retailer, 3-5 SKUs, Monday weeks) warn (P1-P3) instead of rejecting.
- **Missing margin** shows "needs margin data"; missing spend shows "needs spend data".
