# Spec coverage

> **The source PDF `poc/source/scope.pdf` is not in the repo (`poc/source/` is empty), so pages 1-16 could not be checked.**
> This table is built from `CLAUDE.md`, which restates sections 3-7 of the spec. Per `CLAUDE.md`, if it conflicts with the
> PDF, the PDF wins; that cannot be checked until the PDF is supplied (see `poc/blockers.md`).
> All scores are SYNTHETIC. Scores come from `poc/eval_report.md` (`data/test`).

Status: **Done** · **Missing** (Build now or Stub, not met) · **Deferred-by-spec**.
Summary: 7 items still Missing (listed at the end), including the S3 and S5 targets; everything else is Done, Done-with-limits, or Deferred-by-spec.

## Non-negotiable rules

| # | Requirement | Status | Evidence / note |
|---|---|---|---|
| 1 | No scope widening; stubs only (one demo user, `tenant_id` everywhere, Past runs list) | Done | Second wave not built. Auth, billing, admin, teams, connectors, exports, forecasting, optimizer absent. Past runs screen exists. |
| 2 | Rules decide, the LLM explains; LLM may cite only `finding` fact_ids | Done | `engine/rules.py` produces actions; grounding checker rejects changed `rule_id`/`action` and unknown facts (`test_m4_narrative.py`, `test_review_fixes.py`). |
| 3 | No raw rows to the LLM | Done | Prompt holds facts and rule candidates only (`services/narrative.py`). Token count in S7 estimate is of that prompt. |
| 4 | All LLM calls via `backend/app/llm.py`, logged to `llm_call`; model in config; temp 0.2; strict JSON | Done | Anthropic and OpenAI transports, `test_architecture.py` forbids SDK imports elsewhere. Run live against OpenAI `gpt-4o` on 2026-12-02 (S6 11/11 grounded); only a few runs, model is a placeholder (Missing item 6). |
| 5 | Config, not code (thresholds, ROI, rules, tactic map, depth bands, week-ending day, prompts, model; `tenant_config` override) | Done | `config/default.yaml`; `load_config` merges `tenant_config`. Remaining hard-coded values found in review were moved to config. |
| 6 | Engine is pure (no FastAPI or DB imports) | Done | `test_architecture.py`. |
| 7 | Every query filters by tenant through `db/tenant.py` | Done | Cross-dataset leak in `routes.py` found by the reviewer and fixed. Tenant isolation test passes on Postgres. |
| 8 | Never silently drop a row; input = loaded + excluded per file | Done | S1: 0 silent drops. Test split: sales 7,493 = 7,483 + 10; promotions 171 = 166 + 5; products 20 = 20 + 0. Skipped events are reported as V13. |
| 9 | App never reads `data/*/truth/` | Done | Architecture test; only `eval/run_eval.py` reads truth. |
| 10 | Tune on dev only; score on test only; label SYNTHETIC | Partly | Labels are in place and the harness scores test only. **Missing:** tuning on dev only cannot be proven (single commit, no history). Disclosed in the eval report. |
| 11 | Module done only when `make test` and its `make eval` metric pass | **Missing** | `make test` passes; M2's metrics S3 and S5 fail on test. M2 is therefore not "done" by this rule. |
| 12 | Eval harness calls the same pipeline as the app | Done | `run_eval.py` uses `ingest_dataset` then `run_analysis`. |
| 13 | Every number has a fact_id and "show the math"; every screen has empty, loading, error states | Partly | Every number opens the math panel (`FactNum`) except cannibal-pair confidence and the chart tooltip. Past runs figures are run bookkeeping. **Missing:** fact_id for cannibal-pair confidence (Missing item 4). States covered by Playwright on the demo path. |
| 14 | Never commit `.env` or keys | Done | `.env` git-ignored; `.env.example` has placeholders; secrets scan test. |

## Build order and deliverables

| Day | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | Step 1 brief; scaffold; **Checkpoint 1** | Missing (owner) | `poc/poc_brief.md` written with the defaults to confirm. Checkpoint 1 needs the project owner. |
| 2 | Generator, truth files, data-reviewer; **Checkpoint 2**; eval skeleton | Done / owner | `scripts/generate_data.py`, `data/{dev,test}/truth/`. Checkpoint 2 needs the owner. |
| 3 | Approach table; M1 ingestion + Upload screen (S1) | Done | `poc/poc_brief.md`; S1 PASS. |
| 4-5 | M2 baseline, event metrics, cannibalization, dip (S2, S3, S5) | Partly | Built. S2 PASS; S3 and S5 FAIL. |
| 6 | Tactic response, facts; Scorecard + Event detail (S4) | Done | S4 PASS. |
| 7 | M3 rules; M4 LLM + grounding checker (S6) | Done | S6 11/11 on live OpenAI output (one run). |
| 8 | Overview + Recommendations; `eval/hand_check.xlsx` | Done | Hand-check 50/50. |
| 9 | Demo polish; timing + cost; Playwright click-through (S7) | Done | S7 38.19 s for 9,613 rows (includes the live LLM call); `make e2e`. Cost: measured $0.080 for the live run (placeholder pricing). |
| 10 | eval-reviewer; `poc/eval_report.md`; `poc/demo_script.md`; **Checkpoint 3** | Done / owner | Reviewer ran; reports written. Checkpoint 3 needs the owner. |

## M1 Ingestion

| Requirement | Status | Evidence |
|---|---|---|
| Three CSV/XLSX files or one workbook with three sheets, up to 50 MB, via the storage interface | Done | `app/storage.py` (`LocalDiskStorage`), `ingestion.max_upload_mb`; demo uses `messy_workbook.xlsx`. |
| Validation V1-V13 with handling per code | Done | Spec defines V1-V12 only by name in `CLAUDE.md`; definitions are assumptions listed in the brief. V13 (skipped event) added. |
| Tactics normalized to TPR / Feature / Display / Feature+Display / BOGO / Other via config | Done | `ingestion.tactic_map`. |
| Nothing computed until the user clicks Run analysis on a validated dataset | Done | Separate upload and `POST /api/runs`. |
| Week alignment for promo dates off the week-ending day | Done (default to confirm) | `ingestion.week_alignment`: covers >= 4 of 7 days. |

## M2 Engine formulas

| Requirement | Status | Evidence |
|---|---|---|
| m = list_price − unit_cogs | Done | Hand-check recomputes it. |
| Baseline: log-linear, trend + 3 Fourier pairs + holiday + log regular price, clean weeks only, predict at regular price | Done | `engine/analysis.py`. The hand-check does **not** verify the regression (it takes the engine baseline as input). |
| Fallback baseline if < 26 clean weeks (median of nearest 8 clean weeks × subcategory seasonal index); method stored per series | Done (untested on real data) | Never triggers on the synthetic data (all 72 series >= 26 clean weeks). Covered by a trimmed-series fixture (PR-123222) and unit tests. |
| Gross incremental, lift % | Done | S2 PASS (0.77% total error). |
| Post-promo dip beyond 1.5 × residual std | Done | `metrics.dip_sigma`. |
| Cannibalization: same subcategory and retailer, victims not on promo, beyond the noise band | Done (accuracy Missing) | Band is 0.5σ, tuned on dev (1.5σ under-counted total cannibalization by ~45%). 47 of 55 test events with no planted cannibalization get a positive figure. |
| Net, trade spend, incremental margin, ROI, verdict (Strong >= 0.5, Profitable 0-0.5, Loser < 0) | Done | Hand-check 50/50 on these. |
| Tactic response: subcategory × tactic × depth band (≤15, 16-25, >25); < 2 events = "low evidence" | Done | S4 PASS (0.909). |
| Depth-band regular price (spec gap) | Done (default to confirm) | Median non-promo avg_price of the 8 clean weeks before the event. |

## M3 Rules

| Requirement | Status | Evidence |
|---|---|---|
| R1 Stop · R2 Scale (below frequency cap) · R3 Change tactic · R4 Reduce depth · R5 Cannibalization · R6 Re-time | Done | `engine/rules.py`, `test_rules.py`, `test_m1_rules.py`; thresholds in config. |
| Priority = annual trade spend at stake × ROI gap | Done (default to confirm) | Annualization: scale to 52 weeks. |
| Top 10 by priority; confidence High >= 3 events, Medium 2, Low otherwise with caveat | Done | `rules.top_n`, `rules.confidence`. |
| Next-quarter shortlist: top 5 sku × retailer × tactic × depth by ROI, >= 2 events, min-max range | Done (deviation) | Also requires average ROI >= 0 (`shortlist_min_avg_roi`), listed in the brief as a deviation. |
| R2 frequency cap value (spec gap) | Done (default to confirm) | 4 events per 52 weeks. |
| Observation | n/a | R2 "Run more" and R6 "Re-time" fire together on the same SKU × retailer in the demo; read as conflicting. Rules are as specified; not changed. |

## M4 LLM narrative

| Requirement | Status | Evidence |
|---|---|---|
| Input: facts + rule candidates only | Done | See rule 3. |
| Output: strict JSON `executive_summary {text, fact_ids}` and `cards [...]` | Done | Prompt and schema in config; parsing in `engine/narrative.py`. |
| Grounding checker: numbers within display rounding; SKU, retailer, tactic names exist; rule_id and action exact | Done | Retailer and tactic names added after review. Unit-tested with fake transports. |
| Retry once with error list; then template text marked "template"; `grounding_ok` saved; no key → template mode | Done | `test_m4_narrative.py`. |
| Plain English, $ and 1-decimal %, "low evidence", no causal claims | Done | Enforced by prompt and a causal-phrase check. Sampled 3 live cards by eye: plain wording, $ and 1-decimal %. Not a systematic review (that is S8). |

## Screens (dashboard only; no PDF/PPT)

| Requirement | Status | Evidence |
|---|---|---|
| Upload, Overview, Scorecard, Event detail (waterfall + math), Recommendations (cards + shortlist), Past runs | Done | `frontend/src/screens/`; the frontend is wired to the real API (`src/api.ts`, `VITE_API_URL`). |
| Playwright click-through of the 5-step demo path | Done | `frontend/e2e/demo_path.spec.ts`; `make e2e`. |
| Demo script | Done | `poc/demo_script.md` (about 5 minutes, numbers verified against the run). |

## Success criteria (data/test, SYNTHETIC)

| Criterion | Target | Result | Status |
|---|---|---|---|
| S1 | >= 95% issues, 0 silent drops | 32/32, 0 drops | Done |
| S2 | total ±10%, >= 80% events ±20% | 0.77%, 86.1% | Done |
| S3 | >= 90% ROI sign | 85.5% | **Missing (target missed)** |
| S4 | Spearman >= 0.8 | 0.909 | Done |
| S5 | recall >= 80%, precision >= 70% | 64.8% / 73.2% | **Missing (target missed)** |
| S6 | 100% grounded | 11/11, live LLM, 0 template cards (one run) | Done |
| S7 | <= 2 min for ~10k rows + cost | 38.19 s with live LLM; cost $0.080 measured | Done |
| S8 | Human expert >= 8/10 | Never computed | Deferred-by-spec (never computed) |
| Hand-check | `eval/hand_check.xlsx` | 50/50 | Done |

## Spec gaps (defaults proposed; confirm at Checkpoint 1)
All six are proposed in config and listed in `poc/poc_brief.md` and `poc/eval_report.md`: R2 frequency cap, annualization, holiday list, depth-band regular price, `cannibal_pair.confidence` plus the S5 threshold, week alignment. Status: **Done** (proposed), confirmation by the owner is outstanding.

## Deferred by spec (not built, correct)
What-if simulator, "ask your data" chat, real dataset, auth, billing, admin, teams, connectors, exports (PDF/PPT), forecasting, calendar optimizer.

## Reports and tooling

| Requirement | Status |
|---|---|
| `poc/poc_brief.md`, `data_spec.md`, `blockers.md`, `eval_report.md`, `demo_script.md`, `spec_coverage.md` | Done |
| Make targets setup, dev, test, lint, data, eval, e2e, db-create, db-check, db-reset | Done |
| Starter rules: Postgres local (no Docker), SQLite for tests, per-endpoint tests, ruff 110, API calls only in `src/api.ts`, labelled SYNTHETIC | Done |

## Items still Missing

1. **S3 target** (85.5% vs 90%): not met. The reviewer's oracle runs suggest about 89-93% is reachable with a better baseline; not shown to be impossible.
2. **S5 target** (recall 64.8% vs 80%): not met at any confidence cut-off; the matching rules used are already generous.
3. **Rule 11 for M2**: follows from 1 and 2.
4. **fact_id and math view for cannibal-pair confidence** (rule 13): needs a backend fact such as `evt:{code}:cannibal:{victim}:confidence`, an API field, and a frontend change.
5. **Proof of dev-only tuning** (rule 10): no version history to show it.
6. **Live LLM stability** (S6, rule 4): 4 of 4 live runs after the checker fix were fully grounded (earlier runs hit false positives and genuine model errors, both handled by the retry/template fallback); no larger sample, and the model and pricing in config are placeholders.
7. **The PDF and Checkpoints 1-3**: need the project owner. S8 needs a human expert.
