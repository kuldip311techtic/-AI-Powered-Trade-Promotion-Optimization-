# AI-Powered Trade Promotion Optimization (TPO) POC

Built from Techtic's POC starter (FastAPI + React/TypeScript + synthetic-data generator + eval harness).
Can the engine turn raw CPG sales + promotion data into lift, ROI and cannibalization numbers that match a known
answer, and plain-English recommendations a revenue manager trusts? Start with `poc/poc_brief.md`.
All data and scores are **SYNTHETIC**.

## Prerequisites
- Python 3.10+, Node 18+, PostgreSQL already installed and running locally
- LibreOffice (`libreoffice` on the PATH) for the hand-check inside `make eval`

## Quick start
```bash
make setup     # creates .env from .env.example and installs backend + frontend dependencies
# edit .env: your Postgres user/password, a database name for this POC, and OPENAI_API_KEY (provider chosen by LLM_PROVIDER, default openai in .env.example)
make db-create
make db-check
make data      # synthetic data + docs/api_contract.md
make dev       # backend :8001, frontend :5173
```
Without `DATABASE_URL` the backend falls back to SQLite (`backend/poc.db`) and logs a warning; without
the chosen provider's key (`OPENAI_API_KEY` or `ANTHROPIC_API_KEY`) the narrative runs in template mode. Details: [docs/local-database.md](docs/local-database.md),
deploying: [docs/deploy.md](docs/deploy.md).

## Make targets
| Target | What it does |
|---|---|
| `make env` | Copy `.env.example` to `.env` if missing |
| `make setup` | `env`, then create `backend/.venv` and install Python and npm dependencies |
| `make dev` | Run backend (8001) and frontend (5173). Does not start a database |
| `make test` | pytest for `backend/tests` and `eval/` (SQLite unless `TEST_DATABASE_URL` is set) |
| `make lint` | ruff (line length 110) on `backend`, `scripts`, `eval` |
| `make data` | Run `scripts/generate_data.py` (seeded) and regenerate `docs/api_contract.md` |
| `make eval` | S1-S7 on `data/test` (SYNTHETIC), the hand-check against `eval/hand_check.xlsx`, writes `eval/results.json` |
| `make e2e` | Playwright test of the 5-step demo path against the real backend and frontend |
| `make db-create` / `db-check` / `db-reset` | Create the Postgres database, test the connection, drop and recreate tables (local only) |

One-time for `make e2e`: `cd frontend && npm install && npx playwright install chromium`.

## Demo
Scorecard mode: follow `poc/demo_script.md` (about 5 minutes, with `poc/samples/plan_sample.csv`). Classic mode: the appendix of the same file, with `data/demo/messy_workbook.xlsx`.
Classic screens: Upload and validate,
Overview, Scorecard, Event detail (waterfall + "show the math"), Recommendations (cards + next-quarter shortlist),
Past runs. Every number has a fact id and a math view; every screen has loading, empty and error states.
To work on screens without a backend: `VITE_USE_MOCKS=true npm run dev` in `frontend/`.

## Scorecard mode (the default on this branch)
A one-page promotion scorecard: upload your sales and promotion data, get every promotion rated **Worked / Broke
even / Lost money**, lift, extra units, spend, ROI (or "needs margin data"), a chart of actual vs baseline sales
with the promo weeks shaded, cuts by promo type / discount depth / SKU, and a short AI readout. Every number opens
"show the math". It prints to one page (Print / save as PDF). `mode: classic` in `config/default.yaml` (or
`TPO_MODE=classic`) brings back the original R1-R6 recommendation pipeline; the code for both stays.

**Run it**
```bash
make dev                      # backend :8001, frontend :5173; open http://localhost:5173 (the Scorecard is the home page)
```
Upload `poc/samples/plan_sample.csv` (fictional, 5 SKUs x 52 weeks) or one of the templates: `poc/promo_template_plan_layout.xlsx` (the plan's one-file layout) or `poc/promo_template.xlsx` (consumption + TPM layout).
The scorecard works without an LLM key (the readout then uses a fixed template).

**Input formats** (detected automatically, scorecard mode only)
| Format | Files | Notes |
|---|---|---|
| One file (the Developer Plan) | one CSV/XLSX, one row per SKU per week: `week_start, retailer, sku_id, sku_name, units, revenue_usd, avg_price_usd, base_price_usd, promo_flag, promo_id, promo_type, discount_pct, trade_spend_usd, unit_margin_usd` | event trade spend goes on the event's first week; margin may also come from a second sheet (`sku_id`, `unit_margin_usd`); a missing column or a bad date is rejected with a message naming it |
| Consumption + TPM | one workbook (or two files): `Consumption` + `Allowances` sheets, optional `Margins` sheet (`SKU`, `Unit Margin`) | see `poc/promo_template.xlsx` and `poc/scorecard_mode.md`; set `TPO_CLIENT_ACCOUNT` when the TPM sheet lists several accounts |
| Three tables (classic) | sales + promotions + products | unchanged |

**Config** (`scorecard:` in `config/default.yaml`): verdict thresholds and labels, `margin_pct`, `roi_formula`
(`standard` or `plan`) with `spend_includes_discount_funding`, `subtract_post_promo_dip`, per-store baseline switch,
low-evidence threshold, readout checks. Prompt: `prompts/scorecard_v1.md` (versioned; full prompt and response stored in `llm_call`).
Results JSON per run: `GET /api/runs/{id}/results.json`. How the numbers are made: `poc/calculation_note.md`.

**Hosted demo password**: set `TPO_BASIC_AUTH_PASSWORD` (and optionally `TPO_BASIC_AUTH_USER`, default `demo`) in
the environment to require HTTP Basic auth on the whole app; `/api/health` stays open for liveness checks.
To serve the page from the API so one login covers both: `cd frontend && VITE_API_URL= npm run build`, then set
`TPO_FRONTEND_DIR=<repo>/frontend/dist` and run `uvicorn app.main:app` behind HTTPS (Basic auth sends the password
with every request; use TLS).

**Out of scope and where we differ from the plan:** see the last two sections of `poc/scorecard_mode.md`.

**Tests from the plan**: `cd backend && .venv/bin/python -m pytest tests/test_plan_scorecard.py` (planted lifts
within +/-10 points, 4-week hold-out WAPE < 15%, sanity checks, 10-run guardrail, upload to scorecard < 60 s,
missing column and bad dates). Plan coverage: `poc/scorecard_coverage.md`. Regenerate the handover files with
`scripts/make_plan_sample.py` and `scripts/make_template.py`. **This repo is public: never commit client files or
anything derived from them** (`data/client/` and `poc/source/` are git-ignored).

## Layout
```
backend/    FastAPI app (app/: api, services, engine, db, schemas, llm.py, config.py), tests/
frontend/   Vite + React + TypeScript (src/api.ts is the only place that calls the API), e2e/ Playwright
poc/        poc_brief, data_spec, blockers, eval_report, demo_script, spec_coverage, scorecard_mode, calculation_note, scorecard_coverage, promo_template.xlsx, samples/
data/       dev/ (tuning), test/ (held out), demo/ (messy workbook), extra/ (more seeds for manual testing, `scripts/generate_extra.py`); truth in data/<split>/truth/
eval/       run_eval.py, metrics.py, hand_check.py + hand_check.xlsx, speed_cost.py, results.json
scripts/    generate_data.py, db_create.py, db_check.py, db_reset.py, gen_api_contract.py, run_client.py, make_plan_sample.py, make_template.py
config/     default.yaml (thresholds, rules, prompts), generator_priors.yaml
docs/       api_contract.md (generated), local-database.md, deploy.md, recipes/
.claude/    poc-builder skill, subagents, lint hook
```

## Rules that matter here
`CLAUDE.md` holds the POC rules (rules decide and the LLM explains, no raw rows to the LLM, pure engine, tenant helper,
never read `data/*/truth/` from the app, tune on dev only, a module is done only when `make test` and its `make eval`
metric pass). Deviations from the starter layout are listed in `poc/poc_brief.md`.
