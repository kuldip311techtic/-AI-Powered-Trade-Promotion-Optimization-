# Blockers

Things that cannot be done without the client, a third party or the user.

| Blocker | Why it matters | Owner | Status |
|---|---|---|---|
| `poc/source/scope.pdf` is not in the repo | `CLAUDE.md` says the PDF wins on any conflict. Part B of the review (page-by-page spec coverage, pages 1-16) cannot be done against the PDF; `poc/spec_coverage.md` is built from `CLAUDE.md` and marked as such | User | Open |
| Live LLM only partly validated | `OPENAI_API_KEY` is set (`LLM_PROVIDER=openai`) and the live path ran against `gpt-4o` on 2026-12-02: strict JSON accepted, S6 11/11 grounded, 0 template cards in the final run. About 9 live runs so far. Early runs fell back to template for 1-7 cards because the checker flagged ordinary sentence openers as unknown retailers; fixed with a config word list and a suffix rule (`narrative.opener_suffixes`). After the fix, 4 of 4 runs were fully grounded on the first attempt; the checker also correctly rejected real model errors (a number with no matching fact, missing fact_ids). `gpt-4o` is a placeholder model (some newer OpenAI models reject a non-default temperature) and the pricing is a placeholder | User | Open (confirm model, pricing, run-to-run stability) |
| Local Postgres | Closed 2026-12-02: `.env` has `DATABASE_URL`; `tpo_poc` (app) and `tpo_poc_test` (tests) were created; the full test suite (168 tests) passes on Postgres via `TEST_DATABASE_URL`, and an upload + run was verified on `tpo_poc`. `make eval` and `make e2e` use SQLite temp databases by design | User | Closed |
| LLM pricing in `llm.pricing_usd_per_mtok` and `llm.openai.pricing_usd_per_mtok` is a placeholder | Cost per run (S7) is only as good as this number | User | Open |
| No real client dataset | All scores are SYNTHETIC. S3 and S5 miss their targets on the synthetic data (see `poc/eval_report.md`); they must be re-confirmed, ideally on real data | Client | Open |
| No domain expert | S8 (>= 8/10 cards useful) needs a real revenue manager; it is never computed from ground truth | Client | Open |
| Security sign-off (auth, billing, admin, teams, data handling) is deferred | No real client data may be loaded until this is closed | Client / Techtic security | Open |
| Zero data retention for LLM calls | `llm.zero_retention` is a documentation flag only: ZDR is an org-level Anthropic agreement, not a request parameter. Needed before real data is sent | Techtic / Anthropic account owner | Open |
| LibreOffice needed for the hand-check | `make eval` recalculates `eval/hand_check.xlsx` with LibreOffice headless (found on this machine). Machines without it cannot run the hand-check | Dev machine setup | Info |
