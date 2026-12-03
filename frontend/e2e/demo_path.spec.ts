import fs from "node:fs";
// The spec's 5-step demo path in SCORECARD mode (the backend default), run against the REAL backend (fresh SQLite,
// template-mode readout) and the real frontend.
// Step 1 Upload + validation report -> 2 Run analysis -> 3 Overview -> 4 Scorecard + event detail -> 5 Readout.
// Throughout: no "Past runs", no cannibalization, no NaN anywhere on screen.
import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

test.skip(process.env.E2E_MODE === "classic", "scorecard-mode demo path");

const ROOT = path.resolve(process.cwd(), "..");
const MESSY = path.join(ROOT, "data/demo/messy_workbook.xlsx");

/** The scorecard UI never shows Past runs, cannibalization or a NaN. */
async function expectCleanScreen(page: Page) {
  const text = await page.locator("body").innerText();
  expect(text, "cannibalization must not appear in scorecard mode").not.toMatch(/annibal/i);
  expect(text, "NaN must never be rendered").not.toMatch(/\bNaN\b/);
  await expect(page.getByRole("navigation", { name: "Main" })).not.toContainText("Past runs");
  expect(text, "no sentence may point at Past runs").not.toMatch(/past runs/i);
}

test("5-step demo path on the messy workbook (scorecard mode)", async ({ page }) => {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error") problems.push(`console: ${m.text()}`); });
  page.on("response", (r) => { if (r.url().includes("/api/") && r.status() >= 400) problems.push(`${r.status()} ${r.url()}`); });

  await test.step("0. mode, nav, empty and error states", async () => {
    await page.goto("/#/upload");
    const nav = page.getByRole("navigation", { name: "Main" });
    // the nav is just Scorecard (home) and Upload; Overview / Readout stay reachable by URL
    await expect(nav).toContainText("Scorecard");
    await expect(nav).toContainText("Upload");
    await expect(nav).not.toContainText("Readout");
    await expect(nav).not.toContainText("Recommendations");
    await expect(nav).not.toContainText("Past runs");
    await expectCleanScreen(page);
    // the Past runs route is gone: it is "not found" with a way back to Upload
    await page.goto("/#/runs");
    await expect(page.getByText("Page not found")).toBeVisible();
    await expect(page.getByRole("link", { name: "Go to Upload" })).toBeVisible();
    await expect(page.getByTestId("runs-table")).toHaveCount(0);
    // the home page is the Scorecard: on a fresh database it is the upload box plus an empty state
    await page.goto("/#/");
    await expect(page.getByTestId("upload-panel")).toHaveCount(0); // upload is its own page now
    await expect(page.getByText("No results yet")).toBeVisible();
    await expect(page.getByTestId("print-btn")).toHaveCount(0);
    // fresh database: no run to show yet
    await page.goto("/#/runs/latest");
    await expect(page.getByTestId("empty")).toBeVisible();
    problems.length = 0;
    await page.goto("/#/runs/does-not-exist");
    await expect(page.getByTestId("error").first()).toBeVisible();
    problems.length = 0; // the 404 above is expected
  });

  let runHref = "";

  await test.step("1. upload: messy workbook and validation report", async () => {
    // the simple Upload page uploads and analyses in one go; the validation report (reconciliation, mapping) is the
    // dataset page, reached by its id. Upload through the API, then open that page.
    const api = `http://localhost:${process.env.E2E_API_PORT ?? "8001"}`;
    const up = await page.request.post(`${api}/api/datasets`, { multipart: { files: fs.createReadStream(MESSY) } });
    expect(up.ok()).toBeTruthy();
    const ds = await up.json();
    await page.goto(`/#/upload/${ds.id}`);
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
    await expectCleanScreen(page);
  });

  await test.step("2. run analysis opens the Overview", async () => {
    // nothing is computed until Run analysis
    await page.getByRole("button", { name: /run analysis/i }).click();
    // the UI shows a progress state, then opens the Overview by itself when the run completes
    await expect(page.getByTestId("kpis")).toBeVisible({ timeout: 90_000 });
    runHref = new URL(page.url()).hash; // #/runs/<id>
    expect(runHref).toMatch(/^#\/runs\/[^/]+$/);
  });

  await test.step("3. Overview: verdicts, readout headline, data-quality notes", async () => {
    await expect(page.getByTestId("kpis")).toContainText("Portfolio ROI");
    await expect(page.getByTestId("kpis")).toContainText("27");
    // scorecard verdict labels, as returned by the backend (counts add up to the 27 events)
    const verdicts = ["Worked", "Broke even", "Lost money"];
    let total = 0;
    for (const v of verdicts) {
      const tile = page.getByTestId(`verdict-${v}`);
      await expect(tile).toBeVisible();
      total += Number((await tile.locator(".vc-n").innerText()).replace(/,/g, ""));
    }
    expect(total).toBe(27);
    await expect(page.getByText("Strong", { exact: true })).toHaveCount(0); // classic labels are not used
    await expect(page.getByText("Loser", { exact: true })).toHaveCount(0);
    // the readout headline stands in for the executive summary and says where the text came from
    const head = page.getByTestId("exec-summary");
    await expect(head).toContainText("27 promotions");
    await expect(head).toContainText("Template wording"); // no API key in e2e: template mode
    await expect(head).toContainText("Checked against the results");
    // data-quality warnings: a compact collapsible list
    const dq = page.getByTestId("data-quality");
    await expect(dq).toBeVisible();
    await dq.locator("summary").click();
    await expect(dq).toContainText("V1");
    await expect(page.getByTestId("winners")).toBeVisible();
    await expect(page.getByTestId("losers")).toBeVisible();
    // no cannibalization chart, no R1-R6 recommendations, no tactic chart
    await expect(page.getByText("Top recommendations")).toHaveCount(0);
    await expect(page.getByText("ROI by tactic and depth band")).toHaveCount(0);
    // every ROI number still opens the math
    await page.getByTestId("kpis").locator("[data-fact-id='portfolio:roi']").click();
    await expect(page.getByTestId("math-panel")).toBeVisible();
    await expect(page.getByTestId("math-body")).toContainText("Formula");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("math-panel")).toBeHidden();
    await page.getByTestId("winners").locator("[data-fact-id$=':depth']").first().click();
    await expect(page.getByTestId("math-panel")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("math-panel")).toBeHidden();
    await expectCleanScreen(page);
  });

  await test.step("4. Scorecard and event detail (no cannibalization)", async () => {
    await page.goto(`/${runHref}/scorecard?verdict=Lost%20money`);
    const table = page.getByTestId("scorecard-table");
    await expect(table).toBeVisible();
    await expect(table.locator("thead")).toContainText("Extra units");
    await expect(table.locator("thead")).not.toContainText("Net units");
    const rows = table.locator("tbody tr");
    expect(await rows.count()).toBeGreaterThan(0);
    await expect(rows.first()).toContainText("Lost money");
    // all verdict filters use the scorecard labels
    for (const v of ["Worked", "Broke even", "Lost money"]) await expect(page.getByRole("button", { name: v, exact: true })).toBeVisible();
    await expectCleanScreen(page);
    await rows.first().locator("a").first().click();
    await expect(page.getByTestId("event-metrics")).toBeVisible();
    await expect(page.getByText("From baseline to net result (units)")).toBeVisible();
    await expect(page.locator(".recharts-wrapper").first()).toBeVisible();
    await expect(page.getByText("Actual vs baseline by week")).toBeVisible();
    await expect(page.locator("main")).toContainText("Lost money");
    await expect(page.getByText("Net units")).toHaveCount(0);
    await expectCleanScreen(page);
    // show the math: ROI -> formula, inputs, drill into an input
    await page.getByRole("button", { name: /^ROI:.*Show the math/ }).first().click();
    await expect(page.getByTestId("math-panel")).toBeVisible();
    const math = page.getByTestId("math-body");
    await expect(math).toContainText("ROI = (incremental margin - trade spend) / trade spend");
    await expect(math).toContainText("Lost money");
    await math.getByRole("button", { name: /Trade spend/ }).first().click();
    await expect(math).toContainText(/discount/i);
    await page.keyboard.press("Escape");
  });

  await test.step("5. Readout: headline, takeaways, caveats, three cut tables", async () => {
    await page.goto(`/${runHref}/recommendations`);
    await expect(page.getByRole("heading", { name: "Readout", level: 1 })).toBeVisible();
    const head = page.getByTestId("readout-headline");
    await expect(head).toBeVisible();
    await expect(head).toContainText("27 promotions");
    await expect(head).toContainText("Template wording");
    await expect(head).toContainText("Checked against the results");
    expect(await page.getByTestId("readout-takeaways").locator("li").count()).toBeGreaterThanOrEqual(3);
    expect(await page.getByTestId("readout-try-next").locator("li").count()).toBeGreaterThanOrEqual(2);
    const caveats = page.getByTestId("readout-caveat");
    expect(await caveats.count()).toBeGreaterThan(0);
    await expect(caveats.first()).toBeVisible();
    for (const id of ["cut-tactic", "cut-depth", "cut-sku"]) {
      const t = page.getByTestId(id);
      await expect(t).toBeVisible();
      expect(await t.locator("tbody tr").count()).toBeGreaterThan(0);
      for (const col of ["Events", "Average lift", "Extra units (total)", "Extra units per event", "Average ROI", "Rank"]) await expect(t.locator("thead")).toContainText(col);
    }
    // depth bands are the three scorecard bands, low to high
    await expect(page.getByTestId("cut-depth").locator("tbody th").first()).toHaveText("<15%");
    await expect(page.getByTestId("cut-depth")).toContainText("15-25%");
    await expect(page.getByTestId("cut-depth")).toContainText(">25%");
    await expect(page.getByTestId("cut-tactic")).toContainText("Low evidence"); // 2 groupings have fewer than 2 events
    await expect(page.getByTestId("roi-info")).toHaveCount(0); // this data has margin, so ROI is shown
    await expect(page.getByTestId("cut-tactic").locator("tbody")).toContainText("%");
    await expectCleanScreen(page);
    // the Overview is still reachable by URL, and "Past runs" is gone for good
    await page.goto(`/${runHref}`);
    await expect(page.getByTestId("kpis")).toBeVisible();
    await expectCleanScreen(page);
  });

  expect(problems, problems.join("\n")).toEqual([]);
});
