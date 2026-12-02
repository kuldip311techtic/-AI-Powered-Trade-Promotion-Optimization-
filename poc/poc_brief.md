# POC Brief: AI-Powered Trade Promotion Optimization (TPO)

_Written in poc-builder Step 1; approach table from Step 3. Source of truth for scope: `CLAUDE.md` in this repo._

> **Source caveat.** `poc/source/scope.pdf` is not in the repository (`poc/source/` is empty). This brief is built from `CLAUDE.md` (which the owner confirmed is the same as the scope document) and the build prompts. Anything marked **(assumed)** is a reading that must be checked against the PDF; if the PDF disagrees, the PDF wins. See `poc/blockers.md`.

## Objective
Can our engine turn raw CPG sales + promotion data into lift, ROI and cannibalization numbers that match a known answer, and plain-English recommendations a revenue manager trusts? Budget: 1 developer x 10 working days. Output: the web dashboard only (no PDF/PPT).

## POC type
Dashboard / analytics (poc-builder playbook), with an LLM narrative layer. Data: synthetic data with known trends and a known answer. Approach: dataframe statistics + rules, LLM only to explain. Metric: engine numbers match the known answer and a hand-calculated reference.

## What the POC must prove (P1-P5, assumed)
P1 true incremental lift per event vs a clean baseline · P2 ROI and verdict per event, with trade spend and margin · P3 cannibalization and post-promo dip netted out · P4 which tactic x depth works per subcategory · P5 ranked, plain-English actions a revenue manager trusts (rules decide, the LLM explains).

## Success criteria
Targets are proposals for the client to confirm. All scores are on `data/test` and are **SYNTHETIC**.

| Metric | Target | How measured |
|---|---|---|
| S1 data issues | >= 95% of planted issues found, 0 silent drops | planted issues (`data/test/truth/issues_truth.csv`) vs the validation report; input rows = loaded + excluded per file |
| S2 lift | total gross incremental within 10% and >= 80% of events within 20% | engine gross units vs truth, per event |
| S3 ROI sign | >= 90% of events with the correct ROI sign | engine ROI sign vs truth |
| S4 tactic ranking | Spearman >= 0.8 on tactic x depth ranking | engine ROI per tactic x depth cell vs truth |
| S5 cannibalization | recall >= 80%, precision >= 70% | engine victim pairs vs planted pairs |
| S6 grounding | 100% of narrative claims grounded | grounding checker re-run on the stored cards and summary |
| S7 speed and cost | <= 2 min for ~10k rows, plus cost per run | upload to readout through the HTTP API; `llm_call` cost |
| S8 usefulness | human expert rates >= 8/10 cards useful | **never computed**: needs a real revenue manager |
| Hand-check | engine equals an Excel recalculation from raw inputs | `eval/hand_check.xlsx` (live formulas), compared by `make eval` |

## Scope
**Build now** (core loop + M1-M6):
- Core loop: upload, validate, Run analysis, results.
- M1 ingestion and validation · M2 baseline, event metrics, cannibalization, dip, tactic response · M3 rules R1-R6 and next-quarter shortlist · M4 LLM narrative + grounding checker · M5 dashboard screens (Upload, Overview, Scorecard, Event detail, Recommendations) · M6 eval harness and reports.

**Second wave (not built):** what-if simulator · "ask your data" chat · real client dataset.

**Stub / fake:** one hard-coded demo user, no login · `tenant_id` on every table with one seeded tenant · a simple "Past runs" list.

**Defer:** auth, billing, admin, teams · connectors · exports · forecasting · calendar optimizer.

## Assumptions
- Weekly data, week ending Saturday (config), 2 years, SKU x retailer panel.
- Regular price for depth bands = median non-promo price of the 8 clean weeks before the event (see defaults below).
- The engine is statistics + rules; no model training. The LLM never computes numbers or adds actions.

## Open questions for the client
- Confirm the defaults table below (R2 frequency cap, annualisation, holiday list, depth basis, cannibalization confidence, week alignment).
- S3 (ROI sign, engine 85.5%) and S5 (cannibalization, recall 64.8% at precision 73.3%) miss their targets on the synthetic test split. Should the targets be revised, or should the engine be improved first? See `poc/eval_report.md`.
- Is the synthetic ROI mix (about 60% Loser) representative of their portfolio?
- Real dataset: 2 years of weekly sales by SKU x retailer, promo calendar (tactic, dates, discount per unit, fixed fee), product list (list price, unit cost).

## External dependencies and blockers
See `poc/blockers.md`.

## Throughput and concurrency
One analysis at a time, synchronous. Target: upload to readout in <= 2 minutes for ~10k rows. No concurrency target.

## Security
Auth, billing, admin and teams are deferred, so **no real client data is used until that blocker is closed.** Secrets live in `.env` only; `.env` is git-ignored.

## Database choice
PostgreSQL (the starter default), connected through `DATABASE_URL` in `.env`; SQLite for tests and as the local fallback. Tables are created from the models on startup (no migrations in a POC). `tenant_id` is on every table; every query goes through `backend/app/db/tenant.py`. Postgres has not been exercised on this machine yet (credentials needed): see `poc/blockers.md`.

## Approach
| Component | Method (LLM / rules / stats / ML) | Why | Fallback |
|---|---|---|---|
| M1 ingestion + validation | rules (pandas): alias + fuzzy column mapping, V1-V12 checks | deterministic, auditable, every row accounted for | manual mapping override (`PUT /datasets/{id}/mapping`) |
| M2 baseline | stats: log-linear OLS per SKU x retailer (trend, 3 Fourier pairs, holiday, log regular price), Duan smearing, fit on clean weeks only | standard, explainable, matches the spec formulas | median of the nearest 8 clean weeks x subcategory seasonal index when < 26 clean weeks |
| M2 event metrics, cannibalization, dip | stats: actual minus baseline, residual-noise band (cannibalization 0.5 sigma, dip 1.5 sigma) | transparent arithmetic with a "show the math" view | events with no usable baseline are listed as skipped, never dropped silently |
| M2 tactic response | aggregation over subcategory x tactic x depth band | simple and explainable | "low evidence" flag when < 2 events |
| M3 rules R1-R6 + shortlist | rules in `config/default.yaml`; priority = annual spend at stake x ROI gap | rules decide, so actions are auditable | none (a rule that finds nothing yields no card) |
| M4 narrative | LLM (OpenAI or Claude, chosen in config, via `backend/app/llm.py`) explains the rule candidates and facts only; deterministic grounding checker | plain English for a revenue manager without letting the model invent numbers | retry once with the error list, then the rule's template text per card; no API key = template mode |
| Eval | seeded generator with truth files computed from generator parameters (not from the engine) + hand-check workbook with live Excel formulas | independent reference for every number | scores reported as defined in CLAUDE.md, with the near-zero-ROI count and the 3%-of-gross S5 filter disclosed next to the score |

No model training or fine-tuning is used.

## Flagged conflicts and risks
1. **Spec PDF missing.** The 17 tables, 12 endpoints, P1-P5, M1-M6, V1-V12 and the synthetic priors are a reconstruction (see `docs/api_contract.md`, `backend/app/db/models.py`, `config/generator_priors.yaml`).
2. **Few repeats per context.** 150-200 events over 72 SKU x retailer series and 6 tactics means R1/R2 (>= 2 events per SKU x retailer x tactic) fire rarely. The generator favours 2 preferred tactics per series (75% of events) so some repeats exist; confirm that is representative, or relax R1/R2 to subcategory level.
3. **S3 and S5 miss their targets on the synthetic data; whether they are reachable is not settled.** An earlier version of this brief claimed an oracle ceiling (89.3% dev / 85.5% test on S3, about 64% maximum S5 recall). The independent reviewer could not reproduce those figures and no script in the repo produces them, so the claim is withdrawn. The reviewer's own oracles give: S3 about 93% with the true baseline and true expected dip/cannibalization, and 89.2% (test) / 83.3% (dev) with the true baseline and the true victim set but dip and cannibalization estimated from noisy actuals. So S3 is 4 to 7 points under what a better baseline could reach, and 28 of 166 test events have |true ROI| < 0.10 (sign close to a coin flip). S5 is a recall-versus-precision trade-off: no confidence cut-off passes both targets on either split. The 0.5-sigma noise band also reports cannibalization on events with none (47 of the 55 test events with zero true cannibalization). The client should confirm the targets after this analysis.
4. **Postgres is untested** on this machine (no credentials). `make test` and `make eval` run on SQLite with the same SQLAlchemy models.
5. **"Never silently drop" vs "no raw rows to the LLM".** Compatible: dropped rows are reported in the validation screen, never sent to the LLM.
6. **Truth is expected value, scoring is on noisy data.** S2/S3 can never reach exactly 100%; noise sigma 0.08-0.15 sets the floor.
7. **Synthetic ROI mix** is about 60% Loser, 30% Profitable, 10% Strong (typical for CPG, but only about 15 Strong events per split).
8. **Pricing in config** (`llm.pricing_usd_per_mtok`) is a placeholder; verify before quoting cost per run.
9. **The fallback baseline never runs on the approved data** (every series has >= 26 clean weeks), so S2 does not validate it. It is covered by the hand-check fixture and unit tests only.

## Defaults to confirm with the client
All live in `config/default.yaml`; each can be overridden per tenant in `tenant_config`.

| Spec gap | Default chosen | Config key |
|---|---|---|
| R2 frequency cap | Max 4 events per SKU x retailer in any trailing 52 weeks | `rules.frequency_cap_events_per_52_weeks` |
| Annual trade spend at stake | Spend of the rule's events in the data window x 52 / window weeks | `rules.annualization` |
| Holiday list for baseline | New Year's, Easter, Memorial Day, July 4, Labor Day, Halloween, Thanksgiving, Christmas | `baseline.holidays` |
| Regular price for depth bands | Median non-promo avg_price of the 8 clean weeks before the event (not list_price) | `baseline.regular_price_basis` |
| `cannibal_pair.confidence` | clip(z / 3, 0, 1), z = cannibalized units / (residual std x sqrt(event weeks)) | `cannibalization.confidence.z_full` |
| S5 threshold | A pair counts as found at confidence >= 0.33 (tuned on dev; was 0.5); planted pairs below 3% of event gross are not required | `cannibalization.s5_match` |
| Cannibalization noise band | 0.5 x residual std (tuned on dev; 1.5 under-counted total cannibalization by about 45%). Dip keeps the spec's 1.5 | `metrics.noise_band_sigma` |
| Next-quarter shortlist | Also requires average ROI >= 0 (deviation from the brief: never shortlist a loser) | `rules.shortlist_min_avg_roi` |
| R3 context and cell ROI | R3 compares tactics within subcategory x retailer; cell and rule ROI are spend-weighted: (sum margin - sum spend) / sum spend | `rules.R3` |
| Rule ROI gap | R1 0 - ROI; R2 ROI - portfolio ROI; R3/R4 ROI difference; R5/R6 margin lost / spend (R6 min 0.05) | `rules` |
| Week alignment of promo dates | A week is a promo week when the event covers >= 4 of its 7 days (Sunday-Saturday) | `ingestion.week_alignment` |
| V1-V12 definitions (assumed) | V1 duplicate row · V2 bad/blank date (excluded) or off week-ending day (snapped) · V3 unknown SKU · V4 negative units · V5 missing/zero/outlier price (kept, price ignored) · V6 stockout window (kept, excluded from baseline fit) · V7 missing week · V8 promo end before start (swapped) · V9 overlapping promos (later one excluded) · V10 invalid discount · V11 unmapped tactic (becomes Other) · V12 product margin inputs invalid (kept, flagged, ROI shown as n/a) | `ingestion.validation` |

## Deviations from the poc-starter layout
Kept on purpose, because `CLAUDE.md` (the POC spec) requires them:
- `backend/app/db/` is a package (`tenant.py` is the single tenant-filter helper required by spec rule 7), not a single `db.py`; models live in `backend/app/db/models.py`.
- `backend/app/engine/` is pure (no FastAPI or database imports), a spec rule.
- Truth is several files under `data/<split>/truth/` (spec rule 9: only `make eval` reads them), not one `data/ground_truth.json`.
- `config/default.yaml` holds thresholds, rules and prompts (starter rule 4 allows `config/*.yaml`); `backend/app/config.py` holds environment settings (`DATABASE_URL`, `LLM_PROVIDER`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `LLM_MODEL`).
- The frontend keeps a mock-API switch (`VITE_USE_MOCKS=true`) for developing screens without a backend; the default is the real API.
- The starter names the Anthropic API; this POC also supports OpenAI (selected in `.env`) on the owner's request. Both go through `backend/app/llm.py`, with per-provider model and placeholder pricing in `config/default.yaml`.
- Playwright is used twice: the MCP server (`.mcp.json`) for interactive checks and `@playwright/test` (`make e2e`) for the demo-path regression test.
