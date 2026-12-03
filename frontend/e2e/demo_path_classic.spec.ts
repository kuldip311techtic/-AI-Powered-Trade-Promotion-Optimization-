// CLASSIC MODE. The spec's 5-step demo path, run against the REAL backend (fresh SQLite, template-mode narrative) and the real frontend.
// Step 1 messy workbook upload + validation report -> 2 Overview -> 3 Loser BOGO event (waterfall + show the math)
// -> 4 Recommendations (Stop + Change tactic cards, shortlist) -> 5 Past runs.
import { expect, test } from "@playwright/test";
import path from "node:path";

// Classic mode only: run with  E2E_MODE=classic npx playwright test demo_path_classic  (the backend then starts with TPO_MODE=classic).
test.skip(process.env.E2E_MODE !== "classic", "classic-mode demo path: set E2E_MODE=classic");

const ROOT = path.resolve(process.cwd(), "..");
const MESSY = path.join(ROOT, "data/demo/messy_workbook.xlsx");

test("5-step demo path on the messy workbook", async ({ page }) => {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error") problems.push(`console: ${m.text()}`); });
  page.on("response", (r) => { if (r.url().includes("/api/") && r.status() >= 400) problems.push(`${r.status()} ${r.url()}`); });

  await test.step("0. empty and error states", async () => {
    await page.goto("/#/runs");
    await expect(page.getByTestId("empty")).toBeVisible(); // fresh database: no past runs yet
    problems.length = 0;
    await page.goto("/#/runs/does-not-exist");
    await expect(page.getByTestId("error").first()).toBeVisible();
    problems.length = 0; // the 404 above is expected
  });

  let runHref = "";

  await test.step("1. messy workbook upload and validation report", async () => {
    await page.goto("/#/upload");
    await page.getByTestId("file-input").setInputFiles(MESSY);
    await page.getByRole("button", { name: /upload and validate/i }).click();
    await expect(page.getByTestId("recon-table")).toBeVisible();
    // Input rows = loaded + excluded, per file (no silent drops)
    for (const [file, input, loaded, excluded] of [["sales", 1251, 1248, 3], ["promotions", 28, 27, 1], ["products", 6, 6, 0]] as const) {
      const row = page.getByTestId(`recon-${file}`);
      expect(input).toBe(loaded + excluded);
      await expect(row).toContainText(`${input.toLocaleString("en-US")} = ${loaded.toLocaleString("en-US")} + ${excluded}`);
    }
    await expect(page.getByTestId("dataset-summary")).toContainText("27"); // events
    // planted problems are reported, not hidden
    const main = page.locator("main");
    await expect(main).toContainText("V1");
    await expect(main).toContainText("V2");
    await expect(main).toContainText("V3");
    await expect(main).toContainText("duplicate");
    // the renamed columns were mapped automatically (a mapping dropdown holds the source column)
    await expect(page.locator("select").first()).not.toHaveValue("");
    // nothing is computed until Run analysis
    await page.getByRole("button", { name: /run analysis/i }).click();
    // the UI shows a progress state, then opens the Overview by itself when the run completes
    await expect(page.getByTestId("kpis")).toBeVisible({ timeout: 90_000 });
    runHref = new URL(page.url()).hash; // #/runs/<id>
  });

  await test.step("2. Overview", async () => {
    await expect(page.getByTestId("kpis")).toContainText("Portfolio ROI");
    await expect(page.getByTestId("kpis")).toContainText("27");
    await expect(page.getByTestId("exec-summary")).toContainText("Grounded");
    await expect(page.getByTestId("exec-summary")).toContainText("trade spend was $");
    await expect(page.getByText("ROI by tactic and depth band")).toBeVisible();
    await expect(page.getByTestId("winners")).toBeVisible();
    await expect(page.getByTestId("losers")).toBeVisible();
    // every number has a fact: open an evidence chip and see the math
    await page.getByTestId("exec-summary").locator("[data-fact-id]").first().click();
    await expect(page.getByTestId("math-panel")).toBeVisible();
    await expect(page.getByTestId("math-body")).toContainText("Formula");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("math-panel")).toBeHidden();
    // verdict counts, tactic-cell event counts and winner/loser depth are clickable numbers too
    await page.getByTestId("verdict-Loser").locator("[data-fact-id='portfolio:n_loser']").click();
    await expect(page.getByTestId("math-panel")).toBeVisible();
    await expect(page.getByTestId("math-body")).toContainText("Fact id: portfolio:n_loser");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("math-panel")).toBeHidden();
    await page.getByText("Table view of the chart").click();
    await page.locator("details.table-view [data-fact-id$=':n_events']").first().click();
    await expect(page.getByTestId("math-panel")).toBeVisible();
    await expect(page.getByTestId("math-body")).toContainText("Formula");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("math-panel")).toBeHidden();
    await page.getByTestId("winners").locator("[data-fact-id$=':depth']").first().click();
    await expect(page.getByTestId("math-panel")).toBeVisible();
    await expect(page.getByTestId("math-body")).toContainText("Formula");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("math-panel")).toBeHidden();
  });

  await test.step("3. Loser BOGO event: waterfall and show-the-math", async () => {
    await page.goto(`/${runHref}/scorecard?tactic=BOGO&verdict=Loser`);
    const table = page.getByTestId("scorecard-table");
    await expect(table).toBeVisible();
    const rows = table.locator("tbody tr");
    expect(await rows.count()).toBeGreaterThan(0);
    await expect(rows.first()).toContainText("BOGO");
    await expect(rows.first()).toContainText("Loser");
    await rows.first().locator("a").first().click();
    await expect(page.getByTestId("event-metrics")).toBeVisible();
    await expect(page.getByText("From baseline to net result (units)")).toBeVisible();
    await expect(page.locator(".recharts-wrapper").first()).toBeVisible();
    await expect(page.getByText("Actual vs baseline by week")).toBeVisible();
    await expect(page.locator("main")).toContainText("BOGO");
    await expect(page.locator("main")).toContainText("Loser");
    // show the math: ROI -> formula, inputs, drill into an input
    await page.getByRole("button", { name: /^ROI:.*Show the math/ }).first().click();
    await expect(page.getByTestId("math-panel")).toBeVisible();
    const math = page.getByTestId("math-body");
    await expect(math).toContainText("ROI = (incremental margin - trade spend) / trade spend");
    await expect(math).toContainText("Loser");
    await math.getByRole("button", { name: /Trade spend/ }).first().click();
    await expect(math).toContainText(/discount/i);
    await page.keyboard.press("Escape");
  });

  await test.step("4. Recommendations: Stop and Change tactic cards, shortlist", async () => {
    await page.goto(`/${runHref}/recommendations`);
    const cards = page.getByTestId("rec-card");
    await expect(cards.first()).toBeVisible();
    await expect(page.getByTestId("mode-line")).toContainText("Standard wording"); // no API key in e2e: template mode
    await expect(page.locator(`[data-testid=rec-card][data-rule=R1]`).first()).toContainText("Stop");
    await expect(page.locator(`[data-testid=rec-card][data-rule=R3]`).first()).toContainText("Switch");
    expect(await cards.count()).toBeLessThanOrEqual(10);
    for (const c of await cards.all()) await expect(c).toContainText(/confidence/i);
    await expect(page.getByTestId("shortlist")).toBeVisible();
    expect(await page.getByTestId("shortlist").locator("tbody tr").count()).toBeLessThanOrEqual(5);
    expect(await page.getByTestId("shortlist").locator("tbody tr").count()).toBeGreaterThan(0);
    await expect(page.getByTestId("shortlist")).toContainText("%");
    // the shortlist event count opens its math
    await page.getByTestId("shortlist").locator("[data-fact-id^='short:'][data-fact-id$=':n_events']").first().click();
    await expect(page.getByTestId("math-panel")).toBeVisible();
    await expect(page.getByTestId("math-body")).toContainText("Formula");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("math-panel")).toBeHidden();
  });

  await test.step("5. Past runs", async () => {
    await page.getByRole("link", { name: "Past runs" }).click();
    const table = page.getByTestId("runs-table");
    await expect(table).toBeVisible();
    await expect(table).toContainText("messy_workbook.xlsx");
    await expect(table).toContainText("completed");
    await expect(table).toContainText("$0.0000"); // LLM cost per run is shown
    await table.getByRole("link", { name: /open/i }).first().click();
    await expect(page.getByTestId("kpis")).toBeVisible();
  });

  expect(problems, problems.join("\n")).toEqual([]);
});
