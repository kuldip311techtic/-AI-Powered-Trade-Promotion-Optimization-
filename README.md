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
Follow `poc/demo_script.md` with `data/demo/messy_workbook.xlsx` (about 5 minutes). Screens: Upload and validate,
Overview, Scorecard, Event detail (waterfall + "show the math"), Recommendations (cards + next-quarter shortlist),
Past runs. Every number has a fact id and a math view; every screen has loading, empty and error states.
To work on screens without a backend: `VITE_USE_MOCKS=true npm run dev` in `frontend/`.

## Layout
```
backend/    FastAPI app (app/: api, services, engine, db, schemas, llm.py, config.py), tests/
frontend/   Vite + React + TypeScript (src/api.ts is the only place that calls the API), e2e/ Playwright
poc/        poc_brief, data_spec, blockers, eval_report, demo_script, spec_coverage
data/       dev/ (tuning), test/ (held out), demo/ (messy workbook), extra/ (more seeds for manual testing, `scripts/generate_extra.py`); truth in data/<split>/truth/
eval/       run_eval.py, metrics.py, hand_check.py + hand_check.xlsx, speed_cost.py, results.json
scripts/    generate_data.py, db_create.py, db_check.py, db_reset.py, gen_api_contract.py
config/     default.yaml (thresholds, rules, prompts), generator_priors.yaml
docs/       api_contract.md (generated), local-database.md, deploy.md, recipes/
.claude/    poc-builder skill, subagents, lint hook
```

## Rules that matter here
`CLAUDE.md` holds the POC rules (rules decide and the LLM explains, no raw rows to the LLM, pure engine, tenant helper,
never read `data/*/truth/` from the app, tune on dev only, a module is done only when `make test` and its `make eval`
metric pass). Deviations from the starter layout are listed in `poc/poc_brief.md`.
