# Demo script: AI-Powered Trade Promotion Optimization (POC, about 5 minutes)

All data is **synthetic** (the "Synthetic demo data" banner is on every screen). Before the demo: `make setup`, set `DATABASE_URL` in `.env` (or leave it empty to use SQLite), `make db-create`, then `make dev` and open http://localhost:5173. Spend about 1 minute on each of steps 1 to 4 and 30 seconds on step 5; skip the optional bullets if you are short of time. The click path below is the same one `frontend/e2e/demo_path.spec.ts` runs against the real backend, so what you see is what is tested.

Use `data/demo/messy_workbook.xlsx` (6 SKUs x 2 retailers x 104 weeks, one workbook with three sheets, renamed columns, planted problems). The numbers quoted below are from that file.

**One sentence to open with:** "Can our engine turn raw sales and promo data into lift, ROI and cannibalization numbers that match a known answer, and plain-English recommendations a revenue manager trusts? Rules decide, the language model only explains."

---

## 1. Messy workbook in, validation report out (1 min)
1. **Upload** screen. Drop `messy_workbook.xlsx`, click **Upload and validate**.
2. Point at the **column mapping**: the file says "UPC/Item", "Customer", "Promo Start", "Unit Discount". We mapped them to the canonical columns on our own, with a match score and how it was suggested. Any dropdown can be changed and re-validated.
3. Point at the **row reconciliation**: sales 1,251 = 1,248 loaded + 3 excluded; promotions 28 = 27 + 1; products 6 = 6 + 0. "Nothing is silently dropped. Every row is either loaded or excluded with a reason."
4. Point at the **issues**: a duplicate sales row (V1, excluded), an impossible date 2023-02-31 (V2, excluded), unknown SKUs in sales and promotions (V3, excluded). Each shows severity, the fix applied and how many rows.
5. Say: "Nothing has been computed yet." Click **Run analysis**. It finishes in about a second on this file (about 8 seconds for 10,000 rows).

## 2. Overview (1 min)
1. Four numbers: total trade spend **$48,615**, incremental margin **$47,937**, portfolio ROI **-1.4%**, **27** events, with the Strong / Profitable / Loser split (**3 / 8 / 16** by event count; click a count to filter the scorecard).
2. Read the **executive summary** aloud. Point at the "Template" and "Grounded" badges: every number in it is tied to a fact.
3. Click an **evidence chip** in the summary. The "Show the math" panel opens with the formula and its inputs. "Every number on screen has a fact id and a way to see where it came from."
4. Show the **ROI by tactic and depth band** chart. Hatched bars are "low evidence" (fewer than 2 events), so we do not over-claim.
5. Show the top 3 winners and top 3 losers.

## 3. One Loser BOGO event: waterfall and show the math (1 min)
1. **Scorecard**, filter **Tactic = BOGO**, **Verdict = Loser**. Open **PR-349167** (Granola Bars SS7804, Grocery B, BOGO).
2. Read the tiles: baseline 263 units in the promo weeks, **561 gross incremental units (lift 213%)**, **118 units of post-promo dip**, 0 cannibalized, **443 net units**. Trade spend **$2,434.72**, incremental margin **$1,037.31**, **ROI -57.4%: Loser**.
3. Show the **"Actual vs baseline by week"** chart: the promo lifts sales, then the weeks after sit below the baseline (the pantry-loading dip).
4. Show the **waterfall**: baseline + gross incremental - cannibalized - dip = baseline + net. "The promo sold a lot of units and still lost money: we paid the discount on every unit, including the ones that would have sold anyway."
5. Click **ROI** to open **Show the math**: ROI = (incremental margin - trade spend) / trade spend, with the inputs. Click **Trade spend**: discount per unit x all promo-week units + fixed fee. Press Escape.
6. If asked about method: the baseline is a log-linear regression fit on clean weeks only (not promo, not the 2 weeks after, not stock-outs). The badge on the event says which method was used for this series.

## 4. Recommendations: Stop, Change tactic, shortlist (1 min)
1. **Recommendations** screen. Say: "The rules choose the actions. The language model never adds or changes an action, it only explains in plain English and may only cite numbers that exist as facts. A checker verifies every sentence; if a card fails twice it falls back to a fixed template." (With `OPENAI_API_KEY` set, the cards are model-written; each card shows whether its text came from the model or the template. Without a key the same screen shows template text. Check the screen before the demo: if a card fell back to template it says so.)
2. Open the **Stop** card (R1): "Stop Feature on SS5061 at Grocery B" (High confidence, about $2,003 of annual trade spend at stake, last 3 events returned a combined ROI of -68.0%).
3. Open the **Change tactic** card (R3): "Switch Granola Bars at Mass A from Feature to TPR" (Medium confidence, about $1,355 of annual spend, Feature trails by 50.0%).
4. Point out the confidence badges and the "low evidence" caveat on Low-confidence cards.
5. Scroll to the **next-quarter shortlist**: top combinations by ROI with at least 2 events, each with a min to max ROI range, e.g. SS5642 at Grocery B, Feature+Display, 16-25% depth, 2 events, average ROI 71.0% (range 63.4% to 77.4%). "We show the range, not just the average."

## 5. Past runs (30 sec)
1. **Past runs**: every run with dataset, status, duration, events and **LLM cost per run** ($0.0000 in template mode). Click **Open** to reopen the Overview.

---

## What we measured on synthetic data (be upfront)
Show `poc/eval_report.md`. Headline: lift, ROI sign, tactic ranking and grounding meet their targets on synthetic data; two targets (ROI sign at 85.5% against 90%, cannibalization recall at 64.8% against 80%) are missed, and we say so and show what limits them. The score table is on synthetic data only; it says nothing about your data until we run it.

## The ask
"Everything you just saw ran on data we generated, which is why the answers can be checked. The next step is to run the same pipeline on **your real dataset**: 2 years of weekly sales by SKU and retailer, your promotion calendar with tactic, dates, discount per unit and fixed fees, and the product list with list price and unit cost. Can we get an extract (a few hundred MB at most), and one revenue manager for an hour to judge the recommendation cards, so we can score usefulness against a real expert?"
