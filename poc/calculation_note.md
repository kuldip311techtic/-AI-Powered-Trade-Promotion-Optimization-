# How the promotion scorecard is calculated (one page, plain English)

For every promotion the scorecard answers: **how many extra units did it sell, what did it cost, did it make money?** Every number on the page opens a "show the math" panel with the formula and the figures behind it.

**1. What would have sold anyway (the baseline).** We estimate each SKU's normal weekly sales as if no promotion had run, using **only ordinary weeks**. Promotion weeks are left out, and so are the 2 weeks after each one, because shoppers who stocked up buy less right afterwards and would drag "normal" down. The estimate follows the SKU's own level, trend and time of year; with too little history we use the typical level of its nearest ordinary weeks and say so. **A SKU with fewer than 26 ordinary weeks is flagged "not enough baseline data"**, and the flag is repeated in the caveats. Everything else depends on this step.

**2. Extra units and lift.** *Extra (incremental) units* = units sold in the promotion weeks − baseline units − the **dip**, how far sales fell below baseline in the 2 weeks after (only drops clearly beyond normal week-to-week variation count). *Lift %* = extra units ÷ baseline units: a lift of 40% means 40% more than normal.

**3. ROI.** *Trade spend* is the event's total cost as recorded in your file (TPM layout: actual spend, else latest estimate, else forecast). We never guess: no spend shows "needs spend data". *Extra margin* = extra units × profit per unit. **ROI = (extra margin − trade spend) ÷ trade spend**: 0.5 means 50 cents earned per dollar spent.
- Stricter option (config `roi_formula: plan`): also charge the margin given away on the units that would have sold anyway at the discount (baseline units × discount per unit). If your trade spend already includes the discount funding, set `spend_includes_discount_funding: true` so it is not counted twice. **Please confirm with us which applies.**
- **No profit per unit? ROI shows "needs margin data"** and events are ranked by extra units and lift instead. We never invent a margin.

**4. Verdicts.** **Worked** = ROI above 0.2 · **Broke even** = −0.2 to 0.2 · **Lost money** = below −0.2. Thresholds and labels are in the config file.

**5. Cuts.** Average lift, extra units and ROI by **promo type**, **discount depth** (under 15%, 15–25%, over 25%) and **SKU**, each with its event count. Fewer than 2 events is marked **"low evidence"**: a hint, not a finding.

**6. The written summary.** A language model writes the headline, 3–4 takeaways, 2–3 things to try next and the caveats from these numbers and **may only quote numbers that exist on the page**. A checker verifies every number and unexplained term; if the text fails twice, a fixed template is used instead. It never forecasts.

**What we check on upload.** Required columns present; dates parse; no duplicate (week, SKU) rows; no negative units or prices; prices above 3× the SKU's median flagged; missing weeks flagged (not silently filled with zero); unknown promo types reported. Unusable rows are listed with the reason and counted, never dropped silently.

**How we tested it.** On a fictional dataset (1 retailer, 5 SKUs, 52 weeks) with lifts planted at +60%, +40%, +25%, +15% and −5%, every planted lift is recovered within ±10 points (over 10 differently seeded datasets at least 95 of 100 events are, and the average miss is under 5 points). With 4 ordinary weeks per SKU hidden from the fit, the baseline's error on them is about 3% (target: under 15%). The baseline is never negative and extra units never exceed actual units.

**Limits.** We explain past promotions, we do not forecast. A baseline cannot see what changed at the same time as a promotion (a competitor's price cut, a stock-out). One year of data gives a rougher seasonal estimate than two.
