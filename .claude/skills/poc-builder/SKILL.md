---
name: poc-builder
description: "Build a client POC from a scope document: brief and scope cut, synthetic data with known answers, test harness, build, and a scored POC report. Use when given a POC, SOW or scope document to build a proof of concept."
---

# POC Builder

Use when the user provides a POC / SOW / scope document and wants a working proof of concept built. Work in the six steps below, in order. Every step writes a file into `poc/` so the run is reviewable and repeatable. Stop at the three CHECKPOINTS and wait for the user.

## Core rules

- Build the test harness BEFORE the app. No feature counts as done until it is measured.
- Never present synthetic-data scores as real accuracy. Label them `SYNTHETIC` everywhere.
- Do not generate test data and evaluate it with the same prompt or model setup when avoidable. Prefer rule-based or templated generators plus deliberate degradation.
- Default approach is LLM + rules + statistics. Only propose model training / fine-tuning / classic ML when the document truly needs it, and state why.
- Never use real client data for training. Keep secrets in `.env`, never commit them.
- If the document is unclear or the POC type does not match a playbook, stop and ask. Do not invent requirements.
- Things you cannot do (license data, obtain real samples, validate domain rules, legal/security sign-off) go in `poc/blockers.md`, not worked around.
- Scope must fit the stated budget (people x time). If no budget is given, ask. "Build now" should usually be the core loop plus the 3-4 highest-value rules/features, with one output format (not both PDF and dashboard). Everything else goes to "Second wave" or "Defer".
- Never simulate a human reviewer, user or expert from ground truth. Report pre-review metrics only, and list post-review metrics as needing a real human.
- Plant anomalies against an independent reference (for example a fixed "true" benchmark table in the generator), never against a statistic derived from the same generated data. If a benchmark must come from the data, say how many samples per group it rests on and flag it when that number is thin.
- Deferring security hardening means no real client data is used until that blocker is closed. State this in the brief.
- Run only as far as the user asks. If they say "stop at Checkpoint N", stop there.

## Step 1: Brief and scope cut -> `poc/poc_brief.md`

Read the document fully. Write:

1. Objective (one paragraph)
2. POC type (pick from the playbooks below)
3. Success criteria as measurable targets (metric, target, how measured)
4. Scope split into four lists:
   - **Build now** (the thinnest end-to-end loop that proves the idea)
   - **Second wave** (valuable, built only if Build now lands early)
   - **Stub / fake** (present in the demo but mocked)
   - **Defer** (multi-tenant, integrations, security hardening, polish, etc.)
5. Assumptions
6. Open questions for the client
7. External dependencies and blockers (also copy into `poc/blockers.md`)
8. Throughput and concurrency assumptions, if any target depends on volume
9. Database choice: default PostgreSQL (JSONB for semi-structured data, pgvector for embeddings). Use another database only if the scope document or client stack requires it, or the POC will become a pilot on the client's infrastructure. Record the choice and the reason. If switching, follow `docs/recipes/<db>.md`.

**CHECKPOINT 1:** show the brief and scope cut. Wait for approval before continuing.

## Step 2: Data plan and synthetic data -> `poc/data_spec.md`, `data/`

1. Define the data schema (entities, fields, types, example values).
2. Decide what must be real versus what can be synthetic.
3. Write a generator script in `scripts/generate_data.py` that:
   - produces realistic records with a fixed random seed
   - plants known anomalies / target cases at a stated rate, and writes them to a ground-truth file (`data/ground_truth.json` or `.csv`)
   - adds realistic noise (for documents: scans, skew, blur, phone photos, handwriting-like fonts, missing fields)
   - splits into `data/dev/` and `data/test/`; never tune on `test`
4. Generate a small batch first (10-20 items) and show samples.
5. Ask the `data-reviewer` subagent to check the samples.

**CHECKPOINT 2:** ask the user, or the domain expert, to confirm the samples look like the real world.

## Step 3: Approach -> append to `poc/poc_brief.md`

State the chosen technical approach in a short table: component, method (LLM / rules / stats / ML model), why, fallback. Default to the simplest approach that can hit the targets.

## Step 4: Test harness first -> `eval/`

- `eval/run_eval.py` runs the pipeline on `data/test/` and compares against ground truth.
- Report each success-criteria metric (for example field-level accuracy, precision/recall per rule, latency/throughput, cost per item).
- Output `eval/results.json` plus a readable table. Make it runnable with one command.

## Step 5: Build

- Start from the existing backend/frontend skeleton in this repo.
- Build the thinnest end-to-end loop first, then add features from **Build now** one at a time.
- After each feature, run the tests and `eval/run_eval.py`; fix regressions before moving on.
- Keep configuration (thresholds, rules, prompts) in config files, not hard-coded, so they can be tuned.
- Update `README.md` with setup, run, and demo steps.

## Step 6: Report -> `poc/eval_report.md`, `poc/demo_script.md`

Ask the `eval-reviewer` subagent to review results and code first.

`eval_report.md`:
- Scores against every target (marked SYNTHETIC or REAL)
- What works, what is stubbed, what is deferred
- Failure analysis: top error types with examples
- What changes when real data arrives
- Blockers and next steps

`demo_script.md`: a 5-minute walkthrough a non-technical person can follow.

**CHECKPOINT 3:** present the scores and gaps. Nothing is shared with a client until the user signs off.

## POC type playbooks

**Document extraction / audit** (invoices, forms, contracts)
- Data: synthetic documents rendered to PDF/image with planted anomalies and degradation.
- Approach: vision LLM extraction to a strict JSON schema with per-field confidence; rules engine for checks; LLM only for explanations and classification.
- Metrics: field-level accuracy, flag precision/recall, % routed to human review, time per document.

**Prediction / classic ML** (churn, risk, forecasting)
- Data: synthetic tabular data with a known generating function plus noise; leakage checks.
- Approach: baseline first (rules or linear model), then gradient boosting if needed.
- Metrics: compare to baseline; AUC / MAE as appropriate; feature importance.

**Chat / search over documents (RAG)**
- Data: a document set plus a Q&A set with expected answers and source passages.
- Approach: chunking + embeddings + retrieval + grounded answers with citations.
- Metrics: retrieval hit rate, answer correctness, citation accuracy, refusal on out-of-scope questions.

**Workflow automation / agents**
- Data: synthetic trigger events and mocked third-party APIs.
- Approach: deterministic steps first; LLM only where judgement is needed.
- Metrics: task success rate, steps per task, error handling coverage.

**Image / vision**
- Data: real public images where licensing allows, plus augmentation; labelled test set.
- Approach: vision LLM or pretrained model before any training.
- Metrics: precision/recall per class, confusion matrix.

**Dashboard / analytics**
- Data: synthetic data with known trends and outliers.
- Approach: SQL / dataframe metrics + charts; LLM summary optional.
- Metrics: numbers match a hand-calculated reference.

If none fit, stop and ask the user how to treat the POC.
