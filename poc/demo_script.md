# Demo script: promotion scorecard (about 5 minutes)

The scorecard answers one question for a brand manager: **which of our promotions worked, which lost money, and what should we try next?** All data in this script is **fictional** (`poc/samples/plan_sample.csv`: one retailer, 5 snack SKUs, 52 weeks, 10 promotions with lifts planted at +60%, +40%, +25%, +15% and -5%), so the answers can be checked. The numbers quoted are from that file; wording of the AI readout varies a little from run to run.

**Before the demo:** `make setup`, set `DATABASE_URL` in `.env` (or leave it empty for SQLite), `make db-create`, `make dev`, open http://localhost:5173. Add `OPENAI_API_KEY` (or the Anthropic key) for the AI-written readout; without a key the readout uses the fixed template and says so. For the hosted demo set `TPO_BASIC_AUTH_PASSWORD` and share the password separately. The scorecard is the home page. Check the whole path once before the call: the e2e test `frontend/e2e/demo_path.spec.ts` runs the same clicks.

**Open with one sentence:** "You give us a sales file with your promotion weeks flagged. In under a minute you get every promotion rated Worked, Broke even or Lost money, with the math behind every number."

---

## 1. Upload (30 sec)
1. On the home page drop `poc/samples/plan_sample.csv` (or `poc/promo_template.xlsx`, which is in your own consumption + TPM layout).
2. Say what it is: one row per SKU per week, promo weeks flagged, the event's trade spend on its first week, profit per unit.
3. The page shows the scorecard within seconds (the file is 260 rows; 5 SKUs x 52 weeks finishes well inside the 60-second target).
4. **Data-quality warnings** sit under the upload. Open them: with this file there are none, and the readout's caveat says one grouping has too little evidence. "If your file has a gap or a bad row, we tell you here and never fail silently." (To show it: remove the `units` column or break a date and re-upload: the message names the column or the rows.)

## 2. The ranked table (1 min)
1. Read the headline tiles: **10 promotions**, about **2,800 extra units**, average lift **25%**, overall ROI about **1%** (the portfolio roughly breaks even).
2. The table is ranked by ROI. Top: **P11, Crunch Bar, TPR 20% off: lift 41%, ROI 1.13, Worked**. Bottom: **P31, Oat Cups, TPR 10% off: lift -7%, ROI -1.54, Lost money** (the promotion sold *less* than normal).
3. Say the verdict rule: Worked above 0.2, Broke even between -0.2 and 0.2, Lost money below -0.2 (set in the config file).
4. Point at ROI **"needs margin data"** if you upload the file without `unit_margin_usd`: "We never invent a margin; without one we rank by extra units and lift."

## 3. Show the math, then the chart (1.5 min)
1. Click the **ROI** of P11. The panel shows: ROI = (extra margin - trade spend) / trade spend, with extra margin and spend as clickable inputs. Click **extra margin**: extra units x $1.40 profit per unit. Click **extra units**: sold in the promo weeks - baseline - the dip after. "Every number on this page works like this."
2. Select **P12** (Crunch Bar, Feature): the **actual vs baseline chart** shows normal sales as a line and the two promo weeks shaded. "The gap above the line inside the shaded weeks is the extra units. Sales after the shading sit at or just under the line: that is the dip we subtract."
3. Select **P21** (Trail Mix, TPR 15% off): lift 7% against a planted 15%, ROI -0.57, Lost money. "The planted truth was 15%; we recovered it within the plan's 10-point tolerance. The first-principles reason it lost money: we paid a 15% discount on every unit, including the ones that would have sold anyway."
4. Mention the small **limited baseline** flag: appears when a SKU has under 26 ordinary weeks ("not enough baseline data").

## 4. The cuts and the AI readout (1 min)
1. **By promo type:** TPR averages 9% lift and loses money (ROI -0.42); Feature + Display lifts 42% and earns (ROI 0.14); BOGO and Display have one event each and are marked **low evidence**.
2. **By discount depth:** deeper than 25% off returned the most (ROI 0.43); under 15% off lost the most.
3. **By SKU:** Crunch Bar (SKU-A) and Fruit Chews (SKU-E) worked; Oat Cups did not.
4. Read the **AI readout**: headline, 3-4 takeaways, 2-3 things to try next, caveats. "The model only writes sentences from these numbers; a checker verifies every figure and unexplained term. If it fails twice we fall back to a fixed template, and the badge tells you which one you are looking at. It never forecasts." Click a number inside it: same show-the-math panel.

## 5. One page to take away (30 sec)
Click **Print / save as PDF**: the whole scorecard on one page (headline, top events, chart, cuts, readout, caveats). "This is what goes into the follow-up email."

---

## Hand-offs and honest limits
- `poc/calculation_note.md`: one page in plain English on how every number is made. Give it to the brand manager.
- `poc/promo_template.xlsx`: the input template in your consumption + TPM layout (works as a sample too). `poc/samples/plan_sample.csv`: the one-file layout.
- `poc/scorecard_coverage.md`: every item in the Developer Plan marked Done / Missing / Deferred.
- We ran the planted-lift, hold-out, sanity, guardrail and speed tests from the plan (`backend/tests/test_plan_scorecard.py`). On fictional data a test says how the method behaves, not how it will behave on your data: that is the next step.

## The ask
"Send us one extract: weekly units and revenue by SKU for 1 year or more, which weeks were promotions, each promotion's type, depth and total trade spend, and profit per unit. We will return this page for your data and walk through the three promotions you are most unsure about."

---

# Appendix: classic-mode demo (`mode: classic`, the original R1-R6 pipeline)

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
