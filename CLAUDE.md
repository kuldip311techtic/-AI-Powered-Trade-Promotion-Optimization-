# CLAUDE.md — AI-Powered Trade Promotion Optimization (TPO) POC

Source of truth: `poc/source/scope.pdf`. Sections 3–7 of the spec are the brief. If anything here
conflicts with the PDF, the PDF wins — stop and ask.

## The one question
Can our engine turn raw CPG sales + promo data into lift, ROI and cannibalization numbers that match
a known answer, and plain-English recommendations a revenue manager trusts?

Budget: 1 developer × 10 working days. Output: the web dashboard only (no PDF/PPT).

## Non-negotiable rules
1. **Do not widen scope.** Build now = core loop + M1–M6. Second wave (what-if simulator, "ask your
   data" chat, real dataset) is NOT built. Stubs: one hard-coded demo user, `tenant_id` on every table
   with one tenant, a simple "Past runs" list. Deferred: auth, billing, admin, teams, connectors,
   exports, forecasting, calendar optimizer.
2. **Rules decide, the LLM explains.** Numbers come only from M2; actions only from M3. The LLM never
   adds or changes an action and may only cite fact_ids from the `finding` table.
3. **No raw rows to the LLM.** Only facts (fact_id, value, unit, label) and rule candidates.
4. **All LLM calls go through `backend/app/llm.py`**, logged to `llm_call` (tokens, cost, latency).
   Model name in config, temperature 0.2, strict JSON output.
5. **Config, not code.** Thresholds, ROI options, rules, tactic mapping, depth bands, week-ending day,
   prompts, model → `config/default.yaml` (+ `tenant_config` table override).
6. **Engine is pure.** `backend/app/engine/` has no FastAPI or database imports.
7. **Every query filters by tenant_id through one helper** (`backend/app/db/tenant.py`).
8. **Never silently drop a row.** Input rows = loaded + excluded, per file.
9. **The app never reads `data/*/truth/`.** Only `make eval` does.
10. **Tune thresholds on `data/dev` only.** Score on `data/test` only. Label all scores SYNTHETIC.
11. **A module is done only when `make test` AND its `make eval` metric pass.** Run both after every
    module.
12. **Eval harness calls the same pipeline as the app** (`run_analysis(run_id)`).
13. Every number on screen has a fact_id and a "show the math" view. Every screen has empty,
    loading and error states.
14. Never commit `.env` or API keys.

## Build order and metrics
| Day | Work | Metric |
|-----|------|--------|
| 1 | Step 1 brief → **Checkpoint 1**; scaffold; generator start | — |
| 2 | Generator + truth files; data-reviewer → **Checkpoint 2**; eval skeleton | — |
| 3 | Approach table; M1 ingestion + Upload screen | S1 |
| 4–5 | M2 baseline, event metrics, cannibalization, dip | S2, S3, S5 |
| 6 | Tactic response, facts; Scorecard + Event detail screens | S4 |
| 7 | M3 rules; M4 LLM + grounding checker | S6 |
| 8 | Overview + Recommendations screens; `eval/hand_check.xlsx` | hand-check |
| 9 | Demo polish; timing + cost; Playwright click-through | S7 |
| 10 | eval-reviewer; `poc/eval_report.md`; `poc/demo_script.md` → **Checkpoint 3** | all |

If a day slips: cut Second wave, never the eval.

## Key formulas (M2) — m = list_price − unit_cogs
- Baseline per sku × retailer: log-linear regression (trend + 3 Fourier pairs on week-of-year/52 +
  holiday + log regular price), fit on clean weeks only (not promo, not 2 post-promo weeks, not
  V6-flagged); predict at regular price. Fallback if < 26 clean weeks: median of nearest 8 clean
  weeks × subcategory seasonal index. Store the method per series.
- Gross incremental = Σ(actual − baseline) over promo weeks; Lift % = gross ÷ baseline units.
- Post-promo dip = Σ max(0, baseline − actual) over post-promo weeks beyond 1.5 × residual std.
- Cannibalized = same subcategory, same retailer, victims not on promo: Σ max(0, baseline − actual)
  beyond the noise band during the event.
- Net = gross − cannibalized − dip.
- Trade spend = discount_per_unit × ALL promo-week units + fixed_fee.
- Incremental margin = gross × m(own) − cannibalized × m(victim) − dip × m(own).
- ROI = (incremental margin − trade spend) ÷ trade spend.
- Verdict: Strong ≥ 0.5, Profitable 0–0.5, Loser < 0.
- Tactic response: subcategory × tactic × depth band (≤15%, 16–25%, >25%); < 2 events = "low evidence".

## Rules (M3) — priority = annual trade spend at stake × ROI gap
R1 Stop: ROI < 0 in ≥ 2 of last 3 events (sku × retailer × tactic) ·
R2 Scale: ROI ≥ 0.5 in ≥ 2 events, below frequency cap ·
R3 Change tactic: A beats B by ≥ 0.3 ROI, both ≥ 2 events ·
R4 Reduce depth: deeper band ROI < shallower band (subcategory × tactic) ·
R5 Cannibalization: cannibalized ≥ 30% of gross ·
R6 Re-time: dip ≥ 25% of gross, or events < 4 weeks apart.
Output top 10 by priority; confidence High ≥ 3 events, Medium 2, Low otherwise (with caveat).
Next-quarter shortlist: top 5 sku × retailer × tactic × depth by ROI, ≥ 2 events, with min–max ROI range.

## LLM narrative (M4)
- Input: the run's facts (fact_id, value, unit, label) + rule candidates. No raw rows.
- Output (strict JSON): `executive_summary {text, fact_ids}` and
  `cards [{rule_id, title, action, why, expected_impact, fact_ids, caveats}]`.
- Style: plain English for a revenue manager; one action per card; money in $; percentages to
  1 decimal; say "low evidence" when confidence is Low; no claims about causes the data does not show.
- Grounding checker on the summary and every card: numbers match a cited fact within display
  rounding; SKU, retailer and tactic names exist in the dataset; rule_id and action match exactly.
- On failure retry once with the error list; on a second failure use the rule's template text and
  mark the card "template". Save `grounding_ok`. No API key → template mode.

## Ingestion (M1) reminders
- Three CSV/XLSX files or one workbook with three sheets, up to 50 MB, via the storage interface.
- Tactics normalized to TPR / Feature / Display / Feature+Display / BOGO / Other (config).
- Nothing is computed until the user clicks Run analysis on a validated dataset.

## Success criteria (data/test, SYNTHETIC)
S1 ≥ 95% planted issues, 0 silent drops · S2 total ±10% and ≥ 80% events ±20% · S3 ≥ 90% ROI sign ·
S4 Spearman ≥ 0.8 (tactic × depth) · S5 recall ≥ 80%, precision ≥ 70% · S6 100% grounded ·
S7 ≤ 2 min for ~10k rows + cost per run · S8 human expert, ≥ 8/10 cards (never computed).

## Spec gaps — propose a config default and confirm at Checkpoint 1
- R2 frequency cap value
- How "annual trade spend at stake" is annualized
- Holiday list for the baseline holiday term
- Regular price used for depth bands (list_price vs median non-promo avg_price)
- `cannibal_pair.confidence` definition and the S5 threshold
- Week alignment for promo start/end dates not on the week-ending day

## Spec coverage
Before calling the POC done, go through `poc/source/scope.pdf` pages 1–16 and record every
requirement as Done / Missing / Deferred-by-spec in `poc/spec_coverage.md`. Fix every Missing item
that is Build now or Stub.

## Commands
`make setup` · `make dev` · `make test` · `make lint` · `make data` · `make eval` · `make e2e` ·
`make db-create` · `make db-check` · `make db-reset` (see README.md)

## Techtic POC starter rules (this repo was cloned from `poc-starter`; these apply on top of the rules above)
Stack: Python 3.10+, FastAPI, SQLAlchemy 2, PostgreSQL (SQLite for tests) in `backend/`; React + TypeScript + Vite in
`frontend/`; LLM via `backend/app/llm.py` only: OpenAI (`openai` SDK) or Anthropic (`anthropic` SDK), chosen by `llm.provider` in config / `LLM_PROVIDER` in `.env`; model names come from config, never hard-coded. PostgreSQL is installed
locally: no Docker. Connection comes from `DATABASE_URL` in `.env` (`postgresql+psycopg://...`).
- Use the `poc-builder` skill's six steps and three checkpoints; every step writes a file in `poc/`
  (`poc_brief.md`, `data_spec.md`, `blockers.md`, `eval_report.md`, `demo_script.md`).
- Folders: `poc/` docs · `data/dev` tuning, `data/test` held out · `eval/` harness and `results.json` · `scripts/`
  generator and utilities · `poc/source/` client scope documents and `data/real/` real samples (both git-ignored).
- Test harness before the app. Run `make test` and `make eval` after each feature; fix regressions before moving on.
- Label synthetic scores SYNTHETIC in reports and the UI. Secrets in `.env` only; never commit `.env`, API keys or client
  data. Never use real client data for training; never hard-code connection strings or credentials.
- Anything we cannot do (licensed data, real samples, domain validation, security sign-off) goes in `poc/blockers.md`.
- Do not invent features outside `poc/poc_brief.md`. Keep it a POC: thinnest path first, no extra services.
- Tables come from the models on startup; run `make db-reset` locally after model changes. No Alembic unless the brief
  says the POC becomes a pilot. Never run `db-create` or `db-reset` against a non-local database.
- Python: ruff (line length 110, `make lint`), type hints on public functions, small modules. TypeScript: functional
  components; all API calls live in `frontend/src/api.ts`. Write a short test for each new backend endpoint or rule.
- Tooling: create and edit files with the Edit/Write tools, not Bash heredocs or sed, so the lint hook runs on every
  change. Check UI changes in the browser with Playwright (MCP, or `make e2e`) before calling a UI task done.
