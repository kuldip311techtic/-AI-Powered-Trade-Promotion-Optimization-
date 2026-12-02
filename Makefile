VENV := backend/.venv
PY := $(VENV)/bin/python
RUFF := $(VENV)/bin/ruff

.PHONY: env setup dev test lint data eval e2e contract db-create db-check db-reset

env:
	@if [ -f .env ]; then echo ".env already exists."; \
	else cp .env.example .env; echo "Created .env. Edit .env with your Postgres user/password and a database name for this POC."; fi

setup: env
	python3 -m venv $(VENV)
	$(PY) -m pip install -q --upgrade pip
	$(PY) -m pip install -q -r backend/requirements.txt
	cd frontend && npm install

# Postgres must already be running; make does not start any database.
dev:
	@trap 'kill 0' INT TERM EXIT; \
	(cd backend && .venv/bin/uvicorn app.main:app --reload --port 8001) & \
	(cd frontend && npm run dev) & \
	wait

# backend/tests and eval/test_*.py. SQLite unless TEST_DATABASE_URL is set. Generates data/ first if it is missing.
test: data/test/sales.csv
	cd backend && .venv/bin/python -m pytest -q tests ../eval

lint:
	$(RUFF) check --config backend/pyproject.toml backend scripts eval

# Synthetic data (seeded) + the generated API contract doc
data:
	$(PY) scripts/generate_data.py
	$(PY) scripts/gen_api_contract.py

data/test/sales.csv:
	$(MAKE) data

# S1-S7 on data/test (SYNTHETIC), hand-check against eval/hand_check.xlsx, writes eval/results.json
eval: data/test/sales.csv
	$(PY) eval/run_eval.py

# Playwright: the 5-step demo path against the real backend (fresh SQLite) and Vite.
# One-time: cd frontend && npm install && npx playwright install chromium
e2e:
	cd frontend && npx playwright test

contract:
	$(PY) scripts/gen_api_contract.py

db-create:
	$(PY) scripts/db_create.py

db-check:
	$(PY) scripts/db_check.py

db-reset:
	$(PY) scripts/db_reset.py
