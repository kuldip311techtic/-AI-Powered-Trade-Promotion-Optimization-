# Eval report — AI-Powered Trade Promotion Optimization POC

**All scores are SYNTHETIC.** Held-out split `data/test` (166 planted events). Generated 2026-12-02T08:33:18+00:00 by `make eval`, which calls the same pipeline as the app (`ingest_dataset` → `run_analysis`). `data/dev` was used for tuning only.

## 1. Score table (SYNTHETIC, data/test)

| # | Criterion | Result | Status |
|---|---|---|---|
| S1 | >= 95% planted data issues, 0 silent drops | 32/32 found (100.0%), 0 extra, 0 silent drops | **PASS** |
| S2 | Total gross incremental ±10% and >= 80% events ±20% | total error 0.77%, 86.1% of events within 20% | **PASS** |
| S3 | >= 90% ROI sign correct | 85.5% (28 of 166 events have a true ROI within ±0.10 of zero); verdict agreement 78.9% | **FAIL** |
| S4 | Spearman >= 0.8, tactic × depth ROI | 0.909 over 12 cells (subcategory × tactic × band: 0.910 over 35 cells) | **PASS** |
| S5 | Cannibalization recall >= 80% and precision >= 70% | recall 64.8%, precision 73.2% (103/159 required pairs; confidence cut-off 0.33) | **FAIL** |
| S6 | 100% of narrative cards grounded | 11/11 grounded, mode `llm` (0 template cards; live OpenAI output, one run) | **PASS** |
| S7 | <= 2 min for ~10k rows + cost per run | 38.19 s for 9,613 rows; time includes a live LLM call; measured LLM cost $0.080 | **PASS** |
| S8 | Human expert rates >= 8/10 cards useful | Never computed. Left blank for the revenue-manager review | **NOT SCORED** |
| Hand-check | Workbook with live Excel formulas vs engine, rel tol 1% | 50/50 metrics across 5 events (PR-135956 BOGO, PR-507592 TPR, PR-159590 TPR, PR-123222 TPR, PR-665463 TPR); calc engine LibreOffice headless | **PASS** |

**Two targets are missed: S3 and S5.** They are reported as FAIL. The S3 verdict thresholds were not changed. S5's matching rules (confidence cut-off, 3%-of-gross filter) were adjusted on dev and are generous; they are listed in section 2. S5 still fails.

### Same metrics on data/dev (tuning only — not a score)

| S2 total error | S2 events ±20% | S3 | S4 | S5 recall | S5 precision |
|---|---|---|---|---|---|
| 0.01% | 80.0% | 79.3% | 0.853 | 56.3% | 75.3% |

The dev S2 total error (0.01%) is near zero because the noise band and S5 cut-off were tuned there; test is the number to quote.

## 2. Inflation guard — why these numbers may flatter the engine

- **Same author wrote generator and engine.** Truth is the generator's *expected* values, not an independent measurement. Held-out data protects against threshold over-fitting, not against shared blind spots.
- **Generator and engine are structurally different (a point in favour), but share holiday names by design** (a point against): the generator uses Gaussian seasonal bumps, price and ACV steps, multiplicative noise and parametric dip/cannibalization; the engine fits Fourier(3) + holiday dummy + log regular price with no ACV term. Because both use the same holiday list, the holiday term is easier here than on real data.
- **Dev-tuned parameters.** `noise_band_sigma` (0.5) and the S5 confidence cut-off (0.33) were set on `data/dev`. Dev S2 total error is 0.01% versus 0.77% on test. The repo has a single commit, so "dev only" tuning cannot be proven from history.
- **S5 is scored generously.** Planted pairs below 3% of event gross are not required (this lifts recall from 51.6% to 64.8% on test), and precision counts a found pair as correct if it is any planted pair. Even so S5 fails.
- **Phantom cannibalization.** At noise band 0.5σ, 47 of 55 test events with zero planted cannibalization get a positive figure; test total is 28,418 units vs 25,977 true (+9.4%). The total looks right partly because this over-count offsets missed pairs.
- **S2/S3 average only events with an estimate.** On test all 166 events have one, so nothing is excluded here, but the metric does not penalise a missing estimate.
- **S4 uses the engine's own depth band** to place events in cells.
- **S6 is one live run.** On `data/test` the model's cards all passed the checker on attempt 1 in the final run, but output is not deterministic (temperature 0.2). Earlier runs of the same model had 4-7 of 10 cards fall back to template after a retry, because the checker read ordinary capitalised words (Improved, Potentially, Post) as unknown retailers; a config word list and a sentence-opener suffix rule (`narrative.opener_suffixes`) now cover these, and a name such as Walmart is still rejected (unit-tested). 4 of 4 later runs were grounded on attempt 1; the checker also correctly rejected genuine model errors (a number with no matching fact, missing fact_ids). The checker is strict by design, so occasional template fallback is expected. S1 is partly circular (the author's own generator).
- **The fallback baseline (< 26 clean weeks) never runs on this data.** All 72 series have >= 26 clean weeks. It is covered by the hand-check fixture (PR-123222, trimmed series) and unit tests only, so S2 says nothing about it.
- **The hand-check validates arithmetic, not the regression.** The workbook takes the engine's baseline as input and recomputes lift, dip, cannibalization, net, spend, margin, ROI with live formulas. It would not catch a wrong baseline.
- **Oracle check (reviewer).** With the true baseline and true expected dip/cannibalization, S3 would be about 93%. With the true baseline and true victims but estimated dip/cannibalization, 89.2% on test and 83.3% on dev. So S3 is 4-7 points below what a better baseline could reach, and the 90% target is **not** shown to be unreachable. An earlier claim that it was has been withdrawn.

## 3. Speed and LLM cost (S7)

| Step | Seconds |
|---|---|
| upload_and_validate | 2.57 |
| run_analysis | 35.54 |
| readout | 0.09 |
| total | 38.19 |

Dataset: 9,613 rows, 224 events (one retailer cloned to reach ~10k rows), upload → readout through the HTTP API on SQLite. Target 120 s; actual 38.19 s. Postgres was not part of this timing.

- **Measured LLM cost for this run: $0.080** (live `openai` / `gpt-4o`, placeholder pricing). The S7 time above includes the LLM call(s); the narrative step on the 166-event test run took about 13 s for one call.
- Pre-run estimate (characters/4, one call): $0.0292, 5,529 in / 1,537 out. The measured figure is higher probably because that run made a second call after a grounding retry (call count is not recorded in results.json); a retry doubles the cost. **Model and pricing are placeholders** (`llm.openai.model`, `llm.openai.pricing_usd_per_mtok`); verify before quoting.

## 4. Hand-check

`eval/hand_check.xlsx` holds 5 events with live formulas (baseline, gross, lift, dip, cannibalized, net, trade spend, incremental margin, ROI, verdict). `make eval` recalculates it with LibreOffice headless and compares to the app's output: 50/50 metrics within tolerance, 0 input mismatches.

| Event | Tactic | Baseline method | Result |
|---|---|---|---|
| PR-135956 | BOGO | regression | all 10 metrics match |
| PR-507592 | TPR | regression | all 10 metrics match |
| PR-159590 | TPR | regression | all 10 metrics match |
| PR-123222 | TPR | fallback_median | all 10 metrics match |
| PR-665463 | TPR | regression | all 10 metrics match |

Events cover a BOGO Loser, a cannibalization case, a post-promo dip, a Strong event and a fallback-baseline fixture. Limitation: see section 2.

## 5. Per-event error (test)

### 10 worst events by gross error

| Event | SKU | Retailer | Tactic | True gross | Est gross | Gross error | True ROI | Est ROI | Sign |
|---|---|---|---|---|---|---|---|---|---|
| PR-186518 | SS6050 | Grocery B | Other | 160.9 | 323.7 | 101.2% | -0.22 | 0.40 | WRONG |
| PR-478606 | SS9497 | Grocery C | Other | 289.8 | 465.6 | 60.7% | -0.15 | -0.39 | ok |
| PR-629839 | SS9702 | Mass A | TPR | 1,237.5 | 580.3 | 53.1% | -0.08 | -0.67 | ok |
| PR-643448 | SS9497 | Mass A | TPR | 867.6 | 1,224.7 | 41.1% | 1.06 | 0.49 | ok |
| PR-522122 | SS4888 | Club D | Display | 227.1 | 133.8 | 41.1% | -0.81 | -1.04 | ok |
| PR-507592 | SS6694 | Mass A | TPR | 275.3 | 165.9 | 39.7% | -0.74 | -1.91 | ok |
| PR-235723 | SS7732 | Mass A | Other | 144.8 | 200.6 | 38.6% | -0.11 | 0.31 | WRONG |
| PR-666029 | SS9702 | Mass A | TPR | 914.1 | 565.7 | 38.1% | 0.26 | 0.04 | ok |
| PR-324127 | SS9408 | Mass A | TPR | 338.9 | 458.8 | 35.4% | 0.37 | 1.33 | ok |
| PR-423717 | SS6694 | Mass A | TPR | 420.1 | 563.9 | 34.2% | 0.23 | 0.36 | ok |

<details><summary>All 166 events</summary>

| Event | SKU | Retailer | Tactic | True gross | Est gross | Error % | True ROI | Est ROI | Sign | True verdict | Est verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| PR-100710 | SS7100 | Club D | TPR | 709.7 | 795.4 | 12.1 | -0.25 | -0.17 | ok | Loser | Loser |
| PR-102789 | SS4524 | Club D | TPR | 3,189.8 | 3,322.1 | 4.2 | 0.43 | 0.54 | ok | Profitable | Strong |
| PR-104198 | SS7732 | Grocery B | BOGO | 1,533.6 | 1,444.8 | 5.8 | -0.48 | -0.56 | ok | Loser | Loser |
| PR-105861 | SS4420 | Club D | Feature | 2,319.3 | 2,149.5 | 7.3 | -0.31 | -0.24 | ok | Loser | Loser |
| PR-110497 | SS7100 | Mass A | Feature+Display | 4,274.7 | 3,799.1 | 11.1 | -0.25 | -0.32 | ok | Loser | Loser |
| PR-120056 | SS3745 | Mass A | Feature+Display | 7,546.8 | 6,510.6 | 13.7 | 0.03 | 0.05 | ok | Profitable | Profitable |
| PR-123222 | SS9702 | Grocery B | TPR | 636.7 | 628.3 | 1.3 | 0.11 | 0.16 | ok | Profitable | Profitable |
| PR-123671 | SS4801 | Grocery B | TPR | 1,570.4 | 1,581.4 | 0.7 | 0.20 | 0.39 | ok | Profitable | Profitable |
| PR-133185 | SS6694 | Club D | Feature | 512.7 | 570.4 | 11.2 | -0.66 | -0.49 | ok | Loser | Loser |
| PR-135956 | SS3745 | Grocery B | BOGO | 2,937.9 | 3,039.0 | 3.4 | -0.35 | -0.28 | ok | Loser | Loser |
| PR-139058 | SS7145 | Grocery B | Display | 589.5 | 565.0 | 4.2 | -0.28 | -0.19 | ok | Loser | Loser |
| PR-144060 | SS9408 | Grocery B | TPR | 1,173.2 | 1,160.7 | 1.1 | -0.05 | -0.05 | ok | Loser | Loser |
| PR-146315 | SS7100 | Grocery B | TPR | 1,061.9 | 1,053.0 | 0.8 | 0.12 | 0.12 | ok | Profitable | Profitable |
| PR-159590 | SS3745 | Mass A | TPR | 1,117.5 | 829.7 | 25.8 | -0.60 | -0.90 | ok | Loser | Loser |
| PR-169229 | SS7016 | Grocery B | Display | 722.8 | 718.9 | 0.6 | 0.53 | 0.44 | ok | Strong | Profitable |
| PR-171524 | SS6050 | Grocery C | TPR | 249.3 | 210.1 | 15.8 | 0.01 | -0.69 | WRONG | Profitable | Loser |
| PR-186518 | SS6050 | Grocery B | Other | 160.9 | 323.7 | 101.2 | -0.22 | 0.40 | WRONG | Loser | Profitable |
| PR-194682 | SS7145 | Grocery B | Feature+Display | 550.6 | 618.0 | 12.2 | -0.72 | -0.56 | ok | Loser | Loser |
| PR-198631 | SS6694 | Grocery B | TPR | 1,205.8 | 1,194.3 | 0.9 | 0.05 | 0.36 | ok | Profitable | Profitable |
| PR-204101 | SS4420 | Grocery B | Feature+Display | 2,152.7 | 2,120.9 | 1.5 | -0.45 | -0.41 | ok | Loser | Loser |
| PR-207133 | SS8807 | Grocery B | Feature | 1,266.9 | 1,233.5 | 2.6 | -0.38 | -0.49 | ok | Loser | Loser |
| PR-211564 | SS3337 | Mass A | Feature | 5,894.0 | 5,752.9 | 2.4 | -0.23 | -0.17 | ok | Loser | Loser |
| PR-213224 | SS2348 | Grocery C | BOGO | 1,060.4 | 1,121.2 | 5.7 | -0.53 | -0.45 | ok | Loser | Loser |
| PR-214307 | SS3337 | Mass A | Other | 932.2 | 1,001.3 | 7.4 | -0.46 | -0.37 | ok | Loser | Loser |
| PR-214609 | SS7145 | Mass A | Display | 986.1 | 1,058.8 | 7.4 | -0.44 | -0.46 | ok | Loser | Loser |
| PR-231093 | SS3745 | Grocery B | TPR | 824.4 | 788.9 | 4.3 | -0.10 | -0.16 | ok | Loser | Loser |
| PR-233443 | SS8807 | Club D | Display | 1,305.8 | 1,387.6 | 6.3 | -0.19 | 0.47 | WRONG | Loser | Profitable |
| PR-235105 | SS6050 | Club D | Feature+Display | 2,543.6 | 2,413.1 | 5.1 | -0.39 | -0.46 | ok | Loser | Loser |
| PR-235723 | SS7732 | Mass A | Other | 144.8 | 200.6 | 38.6 | -0.11 | 0.31 | WRONG | Loser | Profitable |
| PR-261200 | SS3745 | Club D | Feature | 1,072.4 | 999.4 | 6.8 | -0.23 | -0.26 | ok | Loser | Loser |
| PR-262015 | SS9497 | Mass A | TPR | 467.7 | 546.7 | 16.9 | 0.23 | 0.58 | ok | Profitable | Strong |
| PR-270217 | SS7732 | Grocery C | TPR | 188.3 | 201.3 | 6.9 | 0.39 | 0.01 | ok | Profitable | Profitable |
| PR-270591 | SS9702 | Grocery B | BOGO | 3,013.5 | 3,205.4 | 6.4 | -0.37 | -0.26 | ok | Loser | Loser |
| PR-279570 | SS7016 | Grocery B | Display | 740.6 | 814.6 | 10.0 | 0.25 | 0.21 | ok | Profitable | Profitable |
| PR-281399 | SS7732 | Grocery B | Feature | 663.1 | 628.5 | 5.2 | -0.51 | -0.68 | ok | Loser | Loser |
| PR-289596 | SS2975 | Mass A | Display | 1,443.1 | 1,360.9 | 5.7 | -0.02 | -0.10 | ok | Loser | Loser |
| PR-293106 | SS6050 | Club D | Feature+Display | 2,456.2 | 2,424.2 | 1.3 | -0.33 | -0.37 | ok | Loser | Loser |
| PR-300548 | SS2975 | Grocery C | BOGO | 1,933.6 | 1,665.4 | 13.9 | -0.38 | -0.40 | ok | Loser | Loser |
| PR-302201 | SS7016 | Mass A | Feature+Display | 1,554.9 | 1,581.2 | 1.7 | -0.18 | -0.22 | ok | Loser | Loser |
| PR-306704 | SS9408 | Club D | TPR | 876.7 | 853.8 | 2.6 | 0.43 | 0.86 | ok | Profitable | Strong |
| PR-317453 | SS3745 | Club D | TPR | 678.3 | 708.2 | 4.4 | 0.58 | 0.57 | ok | Strong | Strong |
| PR-321674 | SS4524 | Mass A | TPR | 1,563.9 | 1,307.7 | 16.4 | -0.38 | -0.71 | ok | Loser | Loser |
| PR-322798 | SS6694 | Mass A | Feature | 1,202.9 | 1,251.5 | 4.0 | -0.42 | -0.02 | ok | Loser | Loser |
| PR-324127 | SS9408 | Mass A | TPR | 338.9 | 458.8 | 35.4 | 0.37 | 1.33 | ok | Profitable | Strong |
| PR-330010 | SS9497 | Mass A | Feature | 713.3 | 618.1 | 13.3 | -0.52 | -0.71 | ok | Loser | Loser |
| PR-341319 | SS8807 | Mass A | TPR | 1,392.6 | 1,406.5 | 1.0 | -0.18 | -0.38 | ok | Loser | Loser |
| PR-353143 | SS2975 | Club D | Display | 1,626.1 | 1,595.9 | 1.9 | 0.18 | 0.21 | ok | Profitable | Profitable |
| PR-358876 | SS4420 | Grocery B | TPR | 1,785.1 | 1,728.1 | 3.2 | -0.14 | 0.04 | WRONG | Loser | Profitable |
| PR-360288 | SS2975 | Grocery C | BOGO | 2,368.2 | 2,367.8 | 0.0 | -0.34 | -0.32 | ok | Loser | Loser |
| PR-376436 | SS7100 | Mass A | Display | 2,800.7 | 2,690.9 | 3.9 | 0.07 | -0.16 | WRONG | Profitable | Loser |
| PR-377088 | SS7100 | Mass A | Display | 2,655.2 | 2,867.5 | 8.0 | -0.22 | -0.10 | ok | Loser | Loser |
| PR-377862 | SS6050 | Grocery C | BOGO | 765.3 | 883.6 | 15.4 | -0.40 | -0.35 | ok | Loser | Loser |
| PR-377944 | SS7100 | Grocery B | TPR | 588.5 | 528.5 | 10.2 | 0.18 | 0.11 | ok | Profitable | Profitable |
| PR-385703 | SS3745 | Mass A | TPR | 964.8 | 1,000.5 | 3.7 | -0.24 | -0.00 | ok | Loser | Loser |
| PR-396556 | SS4524 | Grocery B | Feature | 9,143.4 | 7,297.4 | 20.2 | 0.22 | 0.04 | ok | Profitable | Profitable |
| PR-404410 | SS2348 | Grocery C | TPR | 280.9 | 283.8 | 1.0 | 0.00 | 0.04 | ok | Profitable | Profitable |
| PR-404759 | SS2348 | Grocery B | TPR | 1,445.8 | 1,252.7 | 13.4 | -0.16 | -0.25 | ok | Loser | Loser |
| PR-405258 | SS6694 | Grocery C | Feature | 777.5 | 536.1 | 31.0 | -0.44 | -0.88 | ok | Loser | Loser |
| PR-409127 | SS7145 | Mass A | Display | 1,347.4 | 1,457.7 | 8.2 | 0.12 | -0.02 | WRONG | Profitable | Loser |
| PR-412144 | SS6050 | Mass A | TPR | 737.5 | 634.6 | 13.9 | 0.56 | 0.15 | ok | Strong | Profitable |
| PR-412462 | SS7016 | Mass A | Feature+Display | 969.0 | 1,069.0 | 10.3 | -0.49 | -0.31 | ok | Loser | Loser |
| PR-417354 | SS7732 | Club D | Display | 466.9 | 543.5 | 16.4 | -0.29 | -0.17 | ok | Loser | Loser |
| PR-423717 | SS6694 | Mass A | TPR | 420.1 | 563.9 | 34.2 | 0.23 | 0.36 | ok | Profitable | Profitable |
| PR-431147 | SS2348 | Grocery B | TPR | 329.6 | 388.6 | 17.9 | 0.44 | 0.63 | ok | Profitable | Strong |
| PR-434276 | SS2975 | Mass A | Display | 1,816.3 | 1,516.9 | 16.5 | -0.28 | -0.36 | ok | Loser | Loser |
| PR-442111 | SS4524 | Grocery B | Feature | 1,661.5 | 1,608.4 | 3.2 | -0.23 | -0.17 | ok | Loser | Loser |
| PR-446060 | SS7145 | Mass A | Feature | 1,920.4 | 1,861.3 | 3.1 | -0.40 | -0.35 | ok | Loser | Loser |
| PR-455592 | SS2348 | Mass A | TPR | 1,005.1 | 1,053.1 | 4.8 | -0.60 | -0.46 | ok | Loser | Loser |
| PR-456470 | SS7145 | Grocery C | TPR | 510.9 | 460.9 | 9.8 | 0.06 | -0.05 | WRONG | Profitable | Loser |
| PR-462505 | SS3337 | Mass A | Other | 2,329.4 | 2,405.1 | 3.2 | -0.18 | -0.15 | ok | Loser | Loser |
| PR-468037 | SS8807 | Grocery B | Feature | 589.3 | 672.8 | 14.2 | -0.39 | -0.61 | ok | Loser | Loser |
| PR-478606 | SS9497 | Grocery C | Other | 289.8 | 465.6 | 60.7 | -0.15 | -0.39 | ok | Loser | Loser |
| PR-488783 | SS9702 | Mass A | TPR | 898.8 | 925.4 | 3.0 | -0.28 | -0.46 | ok | Loser | Loser |
| PR-490345 | SS3337 | Grocery B | TPR | 1,143.1 | 1,047.0 | 8.4 | -0.05 | -0.05 | ok | Loser | Loser |
| PR-494137 | SS7100 | Grocery B | TPR | 987.7 | 1,073.0 | 8.6 | 1.16 | 1.04 | ok | Strong | Strong |
| PR-503435 | SS6050 | Grocery C | BOGO | 1,863.7 | 1,833.7 | 1.6 | -0.25 | -0.28 | ok | Loser | Loser |
| PR-507592 | SS6694 | Mass A | TPR | 275.3 | 165.9 | 39.7 | -0.74 | -1.91 | ok | Loser | Loser |
| PR-510439 | SS8807 | Grocery B | TPR | 664.5 | 860.5 | 29.5 | -0.30 | 0.01 | WRONG | Loser | Profitable |
| PR-511287 | SS6694 | Club D | Feature | 1,937.7 | 1,857.5 | 4.1 | -0.10 | -0.05 | ok | Loser | Loser |
| PR-516410 | SS3745 | Grocery B | Feature+Display | 5,396.0 | 5,607.0 | 3.9 | -0.03 | 0.01 | WRONG | Loser | Profitable |
| PR-521903 | SS7100 | Grocery C | BOGO | 1,735.1 | 1,905.2 | 9.8 | -0.56 | -0.47 | ok | Loser | Loser |
| PR-522122 | SS4888 | Club D | Display | 227.1 | 133.8 | 41.1 | -0.81 | -1.04 | ok | Loser | Loser |
| PR-530184 | SS2348 | Grocery B | Feature | 488.0 | 513.1 | 5.1 | -0.32 | -0.29 | ok | Loser | Loser |
| PR-531270 | SS7145 | Club D | Feature | 1,191.8 | 1,319.5 | 10.7 | -0.24 | -0.14 | ok | Loser | Loser |
| PR-541659 | SS4888 | Club D | TPR | 269.5 | 257.1 | 4.6 | 0.73 | 0.12 | ok | Strong | Profitable |
| PR-543229 | SS7145 | Mass A | TPR | 273.6 | 362.5 | 32.5 | 0.67 | 1.27 | ok | Strong | Strong |
| PR-545288 | SS2975 | Mass A | Display | 1,226.5 | 1,377.6 | 12.3 | -0.08 | -0.13 | ok | Loser | Loser |
| PR-545449 | SS4524 | Mass A | Feature | 2,859.3 | 2,842.5 | 0.6 | -0.07 | -0.04 | ok | Loser | Loser |
| PR-547066 | SS9497 | Grocery C | Feature | 862.8 | 874.6 | 1.4 | -0.15 | -0.30 | ok | Loser | Loser |
| PR-566579 | SS7100 | Mass A | Display | 2,332.5 | 2,713.8 | 16.4 | -0.31 | -0.08 | ok | Loser | Loser |
| PR-573043 | SS7016 | Grocery C | Feature+Display | 735.6 | 796.5 | 8.3 | -0.51 | -0.44 | ok | Loser | Loser |
| PR-576604 | SS4420 | Grocery B | TPR | 1,347.3 | 1,535.7 | 14.0 | 0.57 | 0.57 | ok | Strong | Strong |
| PR-579544 | SS4888 | Mass A | Display | 610.5 | 495.8 | 18.8 | -0.24 | -0.26 | ok | Loser | Loser |
| PR-585995 | SS3337 | Grocery C | Feature | 1,806.0 | 1,534.4 | 15.0 | 0.01 | -0.25 | WRONG | Profitable | Loser |
| PR-590779 | SS6050 | Grocery B | Feature+Display | 650.4 | 769.1 | 18.2 | -0.29 | -0.05 | ok | Loser | Loser |
| PR-596763 | SS3745 | Grocery B | Feature | 949.4 | 989.9 | 4.3 | -0.48 | -0.51 | ok | Loser | Loser |
| PR-596972 | SS4420 | Grocery B | TPR | 765.1 | 909.0 | 18.8 | 0.21 | 0.43 | ok | Profitable | Profitable |
| PR-604233 | SS6694 | Grocery B | TPR | 1,198.0 | 1,190.6 | 0.6 | -0.16 | 0.06 | WRONG | Loser | Profitable |
| PR-606288 | SS9497 | Grocery B | TPR | 1,349.9 | 1,347.2 | 0.2 | 0.02 | 0.05 | ok | Profitable | Profitable |
| PR-618150 | SS4420 | Grocery C | TPR | 383.2 | 447.2 | 16.7 | -0.07 | 0.38 | WRONG | Loser | Profitable |
| PR-629839 | SS9702 | Mass A | TPR | 1,237.5 | 580.3 | 53.1 | -0.08 | -0.67 | ok | Loser | Loser |
| PR-631358 | SS6694 | Mass A | Feature | 336.7 | 361.6 | 7.4 | -0.51 | -0.48 | ok | Loser | Loser |
| PR-642722 | SS4801 | Mass A | Feature+Display | 3,227.4 | 3,304.0 | 2.4 | 0.17 | 0.18 | ok | Profitable | Profitable |
| PR-643448 | SS9497 | Mass A | TPR | 867.6 | 1,224.7 | 41.1 | 1.06 | 0.49 | ok | Strong | Profitable |
| PR-645491 | SS4801 | Mass A | Feature+Display | 8,857.5 | 8,877.3 | 0.2 | 0.06 | 0.03 | ok | Profitable | Profitable |
| PR-664658 | SS7145 | Club D | TPR | 450.4 | 481.6 | 6.9 | 0.43 | 0.86 | ok | Profitable | Strong |
| PR-665463 | SS3337 | Club D | TPR | 1,752.0 | 1,807.3 | 3.2 | 1.71 | 1.69 | ok | Strong | Strong |
| PR-666029 | SS9702 | Mass A | TPR | 914.1 | 565.7 | 38.1 | 0.26 | 0.04 | ok | Profitable | Profitable |
| PR-666126 | SS4888 | Mass A | Display | 552.8 | 711.9 | 28.8 | -0.58 | -0.34 | ok | Loser | Loser |
| PR-671187 | SS4420 | Club D | Other | 1,453.8 | 1,329.8 | 8.5 | -0.24 | -0.31 | ok | Loser | Loser |
| PR-674358 | SS9408 | Grocery C | TPR | 609.2 | 591.2 | 3.0 | -0.29 | 0.68 | WRONG | Loser | Strong |
| PR-691300 | SS2975 | Mass A | Feature | 1,685.1 | 1,744.8 | 3.5 | -0.26 | -0.25 | ok | Loser | Loser |
| PR-702744 | SS4801 | Mass A | TPR | 2,342.7 | 2,219.9 | 5.2 | -0.12 | 0.13 | WRONG | Loser | Profitable |
| PR-712353 | SS6050 | Mass A | Feature+Display | 2,796.6 | 2,763.7 | 1.2 | -0.33 | -0.36 | ok | Loser | Loser |
| PR-713024 | SS4888 | Grocery B | Feature+Display | 862.5 | 772.2 | 10.5 | -0.54 | -0.69 | ok | Loser | Loser |
| PR-714477 | SS9408 | Grocery B | TPR | 1,013.0 | 954.1 | 5.8 | -0.21 | 0.17 | WRONG | Loser | Profitable |
| PR-727719 | SS4420 | Grocery B | TPR | 2,358.4 | 2,570.0 | 9.0 | 0.30 | 0.20 | ok | Profitable | Profitable |
| PR-735977 | SS7145 | Mass A | Feature | 886.9 | 735.6 | 17.1 | -0.54 | -0.61 | ok | Loser | Loser |
| PR-737566 | SS4420 | Grocery C | TPR | 1,371.6 | 1,296.3 | 5.5 | 0.05 | 0.06 | ok | Profitable | Profitable |
| PR-743412 | SS9497 | Grocery C | TPR | 213.0 | 263.0 | 23.5 | 0.53 | 0.81 | ok | Strong | Strong |
| PR-743904 | SS6050 | Grocery C | TPR | 256.5 | 326.1 | 27.1 | -0.54 | -0.09 | ok | Loser | Loser |
| PR-744045 | SS4801 | Grocery B | Display | 2,834.8 | 2,895.2 | 2.1 | 0.28 | 0.33 | ok | Profitable | Profitable |
| PR-748627 | SS9702 | Grocery C | Feature | 725.9 | 849.1 | 17.0 | -0.35 | -0.30 | ok | Loser | Loser |
| PR-752847 | SS2975 | Mass A | Display | 911.3 | 1,112.7 | 22.1 | -0.63 | -0.49 | ok | Loser | Loser |
| PR-758639 | SS6694 | Club D | Feature+Display | 1,987.8 | 1,962.1 | 1.3 | -0.31 | -0.25 | ok | Loser | Loser |
| PR-760962 | SS4524 | Grocery B | Other | 837.8 | 943.9 | 12.7 | 0.91 | 1.17 | ok | Strong | Strong |
| PR-771918 | SS4524 | Grocery C | Feature+Display | 1,245.0 | 1,039.3 | 16.5 | -0.17 | -0.30 | ok | Loser | Loser |
| PR-776011 | SS8807 | Mass A | TPR | 941.7 | 962.9 | 2.2 | -0.33 | 0.01 | WRONG | Loser | Profitable |
| PR-778538 | SS9497 | Grocery B | TPR | 443.8 | 444.6 | 0.2 | 1.16 | 1.01 | ok | Strong | Strong |
| PR-780531 | SS4888 | Mass A | Display | 1,298.2 | 1,284.1 | 1.1 | 0.17 | -0.14 | WRONG | Profitable | Loser |
| PR-785628 | SS4524 | Grocery C | TPR | 1,050.1 | 948.0 | 9.7 | 0.83 | 0.35 | ok | Strong | Profitable |
| PR-807868 | SS8807 | Grocery B | TPR | 801.5 | 998.0 | 24.5 | 0.27 | 0.46 | ok | Profitable | Profitable |
| PR-812803 | SS7016 | Grocery B | Display | 1,550.8 | 1,829.7 | 18.0 | -0.01 | 0.06 | WRONG | Loser | Profitable |
| PR-813479 | SS6050 | Club D | Feature+Display | 2,009.8 | 2,105.8 | 4.8 | -0.26 | -0.10 | ok | Loser | Loser |
| PR-820685 | SS7732 | Club D | Display | 833.7 | 781.9 | 6.2 | -0.01 | -0.16 | ok | Loser | Loser |
| PR-825534 | SS3745 | Mass A | TPR | 916.2 | 938.9 | 2.5 | -0.05 | -0.11 | ok | Loser | Loser |
| PR-826286 | SS4420 | Mass A | Feature | 2,750.4 | 2,487.1 | 9.6 | -0.16 | -0.31 | ok | Loser | Loser |
| PR-827461 | SS7100 | Mass A | Display | 1,332.9 | 1,401.8 | 5.2 | -0.55 | -0.53 | ok | Loser | Loser |
| PR-835531 | SS9408 | Grocery B | Display | 916.5 | 868.6 | 5.2 | -0.28 | -0.41 | ok | Loser | Loser |
| PR-840601 | SS9497 | Mass A | Feature | 1,520.5 | 1,402.8 | 7.7 | -0.36 | -0.24 | ok | Loser | Loser |
| PR-844672 | SS7145 | Grocery C | Other | 236.4 | 188.5 | 20.3 | -0.48 | -0.66 | ok | Loser | Loser |
| PR-858350 | SS7100 | Grocery B | TPR | 940.1 | 791.8 | 15.8 | -0.35 | 0.03 | WRONG | Loser | Profitable |
| PR-868931 | SS8807 | Grocery C | BOGO | 2,001.5 | 2,033.4 | 1.6 | -0.44 | -0.42 | ok | Loser | Loser |
| PR-872399 | SS3745 | Club D | Display | 1,457.3 | 1,287.1 | 11.7 | 0.54 | 0.64 | ok | Strong | Strong |
| PR-882331 | SS7732 | Grocery B | Feature | 1,210.3 | 1,330.4 | 9.9 | -0.46 | -0.46 | ok | Loser | Loser |
| PR-886295 | SS7100 | Grocery B | TPR | 1,840.3 | 1,910.6 | 3.8 | 0.39 | 0.25 | ok | Profitable | Profitable |
| PR-886351 | SS3745 | Mass A | TPR | 2,248.1 | 2,107.1 | 6.3 | 0.03 | -0.01 | WRONG | Profitable | Loser |
| PR-886558 | SS6050 | Grocery B | Feature+Display | 677.8 | 702.1 | 3.6 | -0.48 | -0.35 | ok | Loser | Loser |
| PR-913977 | SS6694 | Club D | Feature | 1,274.1 | 1,641.1 | 28.8 | -0.25 | 0.22 | WRONG | Loser | Profitable |
| PR-915802 | SS8807 | Grocery B | TPR | 547.7 | 612.3 | 11.8 | 0.15 | 0.04 | ok | Profitable | Profitable |
| PR-925571 | SS2348 | Mass A | Other | 568.2 | 599.9 | 5.6 | -0.39 | -0.47 | ok | Loser | Loser |
| PR-934091 | SS9497 | Mass A | Feature | 1,046.8 | 1,032.2 | 1.4 | -0.24 | -0.38 | ok | Loser | Loser |
| PR-937603 | SS3337 | Mass A | Feature | 3,923.5 | 4,186.6 | 6.7 | -0.01 | -0.05 | ok | Loser | Loser |
| PR-940082 | SS2975 | Grocery B | Display | 1,272.6 | 1,222.0 | 4.0 | -0.04 | -0.21 | ok | Loser | Loser |
| PR-940232 | SS8807 | Mass A | Display | 1,220.7 | 1,443.6 | 18.3 | 0.61 | 0.77 | ok | Strong | Strong |
| PR-943977 | SS6694 | Club D | Feature | 2,433.3 | 2,646.1 | 8.7 | -0.13 | 0.07 | WRONG | Loser | Profitable |
| PR-946900 | SS2348 | Grocery B | Feature | 1,747.0 | 1,839.8 | 5.3 | 0.03 | 0.13 | ok | Profitable | Profitable |
| PR-955234 | SS4420 | Club D | Feature | 1,487.3 | 1,274.0 | 14.3 | -0.20 | -0.56 | ok | Loser | Loser |
| PR-962517 | SS4801 | Grocery B | TPR | 1,194.2 | 1,408.6 | 18.0 | 0.98 | 1.59 | ok | Strong | Strong |
| PR-973189 | SS7145 | Club D | Feature | 1,641.3 | 1,587.8 | 3.3 | 0.07 | -0.04 | WRONG | Profitable | Loser |
| PR-974486 | SS6694 | Mass A | TPR | 993.0 | 778.8 | 21.6 | -0.04 | -0.23 | ok | Loser | Loser |
| PR-978885 | SS7016 | Grocery C | TPR | 183.5 | 193.0 | 5.2 | -0.56 | -1.01 | ok | Loser | Loser |
| PR-988613 | SS3337 | Grocery B | Feature | 1,485.9 | 1,626.0 | 9.4 | -0.20 | -0.06 | ok | Loser | Loser |
| PR-990035 | SS2348 | Grocery B | Feature | 721.1 | 759.7 | 5.3 | -0.55 | -0.56 | ok | Loser | Loser |
| PR-999155 | SS7732 | Mass A | Other | 200.4 | 196.8 | 1.8 | -0.56 | -0.26 | ok | Loser | Loser |
| PR-999176 | SS7732 | Grocery B | Feature | 1,048.5 | 1,058.7 | 1.0 | 0.35 | 0.19 | ok | Profitable | Profitable |

</details>

## 6. Failure analysis

**S3 (85.5% vs 90%).** 24 of 166 events have the wrong ROI sign; 9 of those have a true ROI within ±0.10 of zero, where a small error flips the sign. Gross lift is accurate (S2 0.77% total), so the rest of the error is in the other terms of net margin: baseline level and the noisy dip and cannibalization estimates (phantom cannibalization, section 2). The reviewer's oracle runs suggest a better baseline plus better dip/cannibalization estimates could reach about 89-93%. Not tried: a baseline that models ACV, and a cannibalization band that separates real shortfalls from noise.

**S5 (recall 64.8%, precision 73.2%).** Recall is below 80% at every confidence cut-off tried, and no cut-off passes both limits (lower cut-offs raise recall but break precision). Weak planted pairs are probably hard to tell from weekly noise at this series length (not tested), while the 0.5σ band that finds them also produces phantom pairs. The target may be unreachable with this signal; it was not loosened to pass.

**S2 passes** with 86.1% of events within 20% on test; 9 of the 10 worst events are smaller than the median event (true gross below 1,067 units), so large percentage errors are small in absolute units; PR-186518 (an `Other` tactic) is +101%.

**Rule overlap.** In the demo, R2 "Run more" and R6 "Re-time" both fire on the same SKU × retailer. They are separate cards with separate rule ids, but a revenue manager may read them as contradictory. Not changed, because rules are fixed by the spec.

**Cannibal-pair confidence** is shown on screen without a fact_id / show-the-math view (needs a backend fact and an API change). Known gap against rule 13.

## 7. Defaults to confirm

These fill gaps in the spec. All are in `config/default.yaml` and overridable per tenant. They need confirmation at Checkpoint 1.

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

## 8. What changes with real data

- S1-S6 must be re-run; none of these numbers transfer. Real data will have a different holiday mix, ACV effects, real promo-calendar misalignment and stockouts.
- The fallback baseline will probably run (real series are shorter), and has only been validated by a fixture.
- Tactic names, column names and week-ending day come from config; real files will need new aliases.
- Ground truth does not exist for real data. Accuracy can only be spot-checked (hand-check style) or judged by an expert (S8).
- The live LLM path must be run with a real key and model, and S6 re-scored on actual model output.

## 9. Open items and blockers

- **S8** — not computed; needs a revenue manager to rate >= 8 of 10 cards.
- **Live LLM** — OpenAI key set and one live run checked (S6, S7). Run-to-run variation not measured; the model name and pricing are placeholders.
- **`poc/source/scope.pdf`** is absent, so spec coverage was built from `CLAUDE.md` (see `poc/spec_coverage.md`).
- **Checkpoints 1-3** need the project owner.
- Full list: `poc/blockers.md`.

## 10. Three fresh seeds (not tuned, not part of `make eval`)

`scripts/generate_extra.py` made `data/extra/seed11-13` (same generator and priors, new seeds). Scored once with the same pipeline in template mode, with no tuning. Counts as extra SYNTHETIC evidence about variance, not as the official score.

| Set | Events | S2 total error | S2 events ±20% | S3 sign | S4 | S5 recall | S5 precision |
|---|---|---|---|---|---|---|---|
| seed11 | 174 | 0.14% | 80.5% | 86.8% | 0.937 | 64.8% | 78.8% |
| seed12 | 156 | 1.68% | 76.3% (below 80%) | 87.2% | 0.965 | 66.3% | 81.6% |
| seed13 | 173 | 0.68% | 82.7% | 87.3% | 0.923 | 77.0% | 79.6% |

S3 stays at about 87% on every seed, so the miss on `data/test` (85.5%) is not a one-off. S5 recall is 65-77%, still below 80%. S2's per-event criterion (80%) is borderline: 1 of 3 fresh seeds misses it, so the test-split pass (86.1%) has little margin. S4 is stable above 0.9.

## 11. Test status

- `make lint` clean. `make test` passes on SQLite and on Postgres (`TEST_DATABASE_URL`). Playwright `make e2e` covers the 5-step demo path against the real backend.
- Reproduce: `make data && make test && make eval`.
