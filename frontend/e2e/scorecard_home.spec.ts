// The one-page Scorecard (scorecard mode home), against the REAL backend (fresh SQLite, template-mode readout):
// upload on the page -> run -> summary, data-quality, ranked table, chart, cuts, readout; every number opens the math;
// selecting another event changes the chart; the print layout is exactly ONE page (Letter and A4, landscape).
import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

test.skip(process.env.E2E_MODE === "classic", "scorecard-mode home page");

const ROOT = path.resolve(process.cwd(), "..");
const MESSY = path.join(ROOT, "data/demo/messy_workbook.xlsx");
// PDFs are written OUTSIDE the repo (E2E_ARTIFACT_DIR, else the OS temp dir) and never committed
const OUT = process.env.E2E_ARTIFACT_DIR ?? fs.mkdtempSync(path.join(os.tmpdir(), "tpo-e2e-"));

/** Number of pages in a PDF: count "/Type /Page" objects (not "/Pages"). */
function pdfPages(file: string): number {
  const txt = fs.readFileSync(file).toString("latin1");
  return (txt.match(/\/Type\s*\/Page(?![s\w])/g) ?? []).length;
}
function pdfText(file: string): string | null {
  try {
    return execFileSync("pdftotext", ["-layout", file, "-"], { encoding: "utf8" });
  } catch {
    return null; // poppler not installed
  }
}
const parsePct = (s: string): number => parseFloat(s.replace(/[%,$]/g, ""));

async function noHorizontalScroll(page: Page) {
  const [sw, cw] = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
  expect(sw, `page scrolls horizontally (${sw} > ${cw})`).toBeLessThanOrEqual(cw);
}

test("Scorecard home: upload, ranked table, chart, cuts, readout, math, print", async ({ page }) => {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error") problems.push(`console: ${m.text()}`); });
  page.on("response", (r) => { if (r.url().includes("/api/") && r.status() >= 400) problems.push(`${r.status()} ${r.url()}`); });
  await page.setViewportSize({ width: 1280, height: 900 });

  await test.step("nav and upload box", async () => {
    await page.goto("/#/");
    const nav = page.getByRole("navigation", { name: "Main" });
    await expect(nav.getByRole("link")).toHaveText(["Scorecard", "Upload"]);
    await expect(nav.getByRole("link", { name: "Scorecard" })).toHaveAttribute("aria-current", "page");
    await expect(page.getByTestId("upload-panel")).toHaveCount(0); // upload is its own page
    await nav.getByRole("link", { name: "Upload" }).click();
    await expect(page.getByTestId("upload-panel")).toBeVisible();
    // several files can be chosen, listed and removed again
    const input = page.getByTestId("scorecard-file-input");
    await input.setInputFiles([
      { name: "sales.csv", mimeType: "text/csv", buffer: Buffer.from("a,b\n1,2\n") },
      { name: "promotions.csv", mimeType: "text/csv", buffer: Buffer.from("a,b\n1,2\n") },
      { name: "products.csv", mimeType: "text/csv", buffer: Buffer.from("a,b\n1,2\n") },
    ]);
    await expect(page.getByRole("list", { name: "Selected files" }).getByRole("listitem")).toHaveCount(3);
    await page.getByRole("button", { name: "Remove products.csv" }).click();
    await expect(page.getByRole("list", { name: "Selected files" }).getByRole("listitem")).toHaveCount(2);
  });

  await test.step("a bad file shows the API's plain message", async () => {
    // two CSVs whose columns do not match anything: the backend answers with a readable message, the page shows it
    await page.getByTestId("upload-run").click();
    const err = page.getByTestId("upload-error");
    await expect(err).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("upload-error-message")).not.toHaveText("");
    const msg = await err.innerText();
    expect(msg).not.toMatch(/\bNaN\b|undefined|\[object/);
    problems.length = 0; // a 4xx from the bad upload is expected
  });

  await test.step("upload the messy workbook: progress, then the results", async () => {
    await page.goto("/#/upload");
    await page.reload(); // same URL: goto would not reload, and the file list from the step above must go
    await expect(page.getByRole("list", { name: "Selected files" })).toHaveCount(0);
    await page.getByTestId("scorecard-file-input").setInputFiles(MESSY);
    await page.getByTestId("upload-run").click();
    await expect(page.getByTestId("run-progress")).toBeVisible();
    // the page opens the new run by itself (a run from an earlier test may already be on screen, so wait for the URL)
    await page.waitForURL(/#\/scorecard\/[^/]+$/, { timeout: 90_000 });
    await expect(page.getByTestId("summary")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("run-progress")).toHaveCount(0);
    await expect(page.getByTestId("print-btn")).toBeVisible();
  });

  await test.step("1-6. every section is on the page", async () => {
    // summary tiles
    const summary = page.getByTestId("summary");
    for (const t of ["Promotions analysed", "Extra units", "Average lift", "ROI", "Trade spend"]) await expect(summary).toContainText(t);
    await expect(page.getByTestId("tile-events")).toContainText("27");
    // data quality: collapsed, one summary line, expands
    const dq = page.getByTestId("data-quality");
    await expect(dq).toContainText(/\d+ warnings?/);
    await expect(dq.locator(".dq-list").first()).toBeHidden();
    await dq.locator("summary").click();
    await expect(dq.locator(".dq-list").first()).toBeVisible();
    await expect(dq).toContainText("V1");
    await dq.locator("summary").click();
    // ranked table: 27 events, columns, ranked best first by ROI (this data has margin)
    const table = page.getByTestId("events-table");
    for (const col of ["Rank", "SKU", "Promo type", "Dates", "Depth", "Verdict", "Lift", "Extra units", "Trade spend", "ROI"]) {
      await expect(table.locator("thead")).toContainText(col);
    }
    await page.getByRole("button", { name: /Show all 27 promotions/ }).click();
    const rows = table.locator("tbody tr");
    await expect(rows).toHaveCount(27);
    const roi = async (i: number) => parsePct(await rows.nth(i).locator("td").last().innerText());
    expect(await roi(0)).toBeGreaterThanOrEqual(await roi(1));
    expect(await roi(1)).toBeGreaterThanOrEqual(await roi(5));
    for (const v of ["Worked", "Broke even", "Lost money"]) await expect(table).toContainText(v);
    // chart for the selected event (the top-ranked one by default), promo weeks shaded, legend, table view
    const chart = page.getByTestId("event-chart");
    await expect(chart).toBeVisible();
    await expect(chart.locator(".recharts-wrapper")).toBeVisible();
    await expect(chart.getByRole("list", { name: "Chart legend" })).toContainText("Promo weeks");
    await expect(chart.locator(".recharts-reference-area").first()).toBeVisible();
    await expect(page.getByTestId("chart-section")).toContainText("Week ending");
    // three cuts
    for (const id of ["cut-tactic", "cut-depth", "cut-sku"]) {
      const t = page.getByTestId(id);
      await expect(t).toBeVisible();
      expect(await t.locator("tbody tr").count()).toBeGreaterThan(0);
      for (const col of ["Events", "Avg lift", "Extra units", "ROI", "Spend"]) await expect(t.locator("thead")).toContainText(col);
    }
    await expect(page.getByTestId("cut-tactic")).toContainText("low evidence (<2 events)");
    // readout
    await expect(page.getByTestId("readout-headline")).toContainText("27 promotions");
    await expect(page.getByTestId("readout")).toContainText("Template wording");
    await expect(page.getByTestId("readout")).toContainText("Checked against the results");
    expect(await page.getByTestId("readout-takeaways").locator("li").count()).toBeGreaterThanOrEqual(3);
    expect(await page.getByTestId("readout-try-next").locator("li").count()).toBeGreaterThanOrEqual(2);
    expect(await page.getByTestId("readout-caveat").count()).toBeGreaterThan(0);
    // plain page, no horizontal scroll at 1280
    await noHorizontalScroll(page);
    const text = await page.locator("main").innerText();
    expect(text).not.toMatch(/\bNaN\b/);
    expect(text).not.toMatch(/annibal/i);
  });

  await test.step("show the math on every number", async () => {
    const panel = page.getByTestId("math-panel");
    // a summary tile
    await page.getByTestId("tile-units").locator("[data-fact-id]").click();
    await expect(panel).toBeVisible();
    await expect(page.getByTestId("math-body")).toContainText("Formula");
    await expect(page.getByTestId("math-body")).toContainText(/incremental/i);
    // drill into an input (the inputs that have a fact id are buttons)
    const drill = page.getByTestId("math-body").getByRole("button", { name: /Drill into/ }).first();
    await expect(drill).toBeVisible();
    await drill.click();
    await expect(panel.getByLabel("Drill-down path")).toBeVisible();
    await panel.getByRole("button", { name: /Back/ }).click();
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
    // a table cell: aria-label "Show the math for lift 25.3%"
    const firstRow = page.getByTestId("events-table").locator("tbody tr").first();
    const lift = firstRow.getByRole("button", { name: /^Show the math for lift / });
    await lift.focus();
    await expect(lift).toBeFocused();
    await page.keyboard.press("Enter"); // keyboard accessible
    await expect(panel).toBeVisible();
    await expect(page.getByTestId("math-body")).toContainText("Lift");
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
    // every number cell in the first row is a math button (or an explained n/a)
    for (const name of [/^Show the math for depth /, /^Show the math for extra units /, /^Show the math for trade spend /, /^Show the math for ROI /]) {
      await expect(firstRow.getByRole("button", { name })).toBeVisible();
    }
    // the verdict chip opens the ROI math
    await firstRow.getByRole("button", { name: /^Show the math for verdict / }).click();
    await expect(page.getByTestId("math-body")).toContainText("ROI");
    await page.keyboard.press("Escape");
    // a cut cell and a cited fact in the readout
    await page.getByTestId("cut-tactic").locator("tbody tr").first().getByRole("button", { name: /^Show the math for average lift / }).click();
    await expect(panel).toBeVisible();
    await page.keyboard.press("Escape");
    await page.getByTestId("readout").locator("details.cites > summary").first().click(); // chips are collapsed behind "show math"
    await page.getByTestId("readout").locator("button[data-fact-id]").first().click();
    await expect(panel).toBeVisible();
    await expect(page.getByTestId("math-body")).toContainText("Formula");
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
  });

  await test.step("sorting and selecting another event changes the chart", async () => {
    const table = page.getByTestId("events-table");
    const chart = page.getByTestId("event-chart");
    const first = await chart.getAttribute("data-event-code");
    const second = table.locator("tbody tr").nth(1);
    const secondCode = await second.getAttribute("data-event-code");
    expect(secondCode).not.toBe(first);
    const subtitleBefore = await page.getByTestId("chart-subtitle").innerText();
    await second.locator("td").nth(2).click(); // row click selects (not on a number)
    await expect(page.getByTestId("event-chart")).toHaveAttribute("data-event-code", secondCode!);
    await expect(page.getByTestId("chart-subtitle")).not.toHaveText(subtitleBefore);
    await expect(second).toHaveAttribute("aria-current", "true");
    expect(page.url()).toContain(`event=${encodeURIComponent(secondCode!)}`);
    // sortable columns: Lift, biggest first
    await table.getByRole("button", { name: /^Lift/ }).click();
    await expect(table.getByRole("columnheader", { name: /Lift/ })).toHaveAttribute("aria-sort", "descending");
    // cells: rank, [SKU is a th], promo type, dates, depth, verdict, lift -> lift is the 6th td
    const liftAt = async (i: number) => parsePct(await table.locator("tbody tr").nth(i).locator("td").nth(5).innerText());
    expect(await liftAt(0)).toBeGreaterThanOrEqual(await liftAt(1));
    expect(await liftAt(1)).toBeGreaterThanOrEqual(await liftAt(4));
    // back to rank order
    await table.getByRole("button", { name: /^Rank/ }).click();
    await expect(table.getByRole("columnheader", { name: /Rank/ })).toHaveAttribute("aria-sort", "ascending");
    // a shared link keeps the selection
    await page.reload();
    await expect(page.getByTestId("event-chart")).toHaveAttribute("data-event-code", secondCode!, { timeout: 30_000 });
    // a limited-baseline marker has a tooltip (when this data has such an event)
    const limited = page.locator(".limited-base").first();
    if (await limited.count()) await expect(limited).toHaveAttribute("title", /fewer clean weeks/i);
  });

  await test.step("print / save as PDF is exactly ONE page (Letter and A4, landscape)", async () => {
    await expect(page.getByTestId("event-chart")).toBeVisible();
    await expect(page.getByTestId("print-btn")).toBeVisible();
    const stats: string[] = [];
    for (const format of ["Letter", "A4"] as const) {
      const file = path.join(OUT, `scorecard-${format.toLowerCase()}.pdf`);
      await page.pdf({ path: file, format, landscape: true, printBackground: true });
      const pages = pdfPages(file);
      stats.push(`${format}: ${pages} page(s) -> ${file}`);
      expect(pages, `${format} PDF must be exactly one page`).toBe(1);
      const txt = pdfText(file);
      if (txt) {
        expect(txt).toContain("Every number has its math in the app");
        expect(txt).toMatch(/Run [0-9a-f-]{8,}/);
        expect(txt).toContain("27 promotions");
        expect(txt).toMatch(/\+17 more promotions in the app/); // top 10 of 27
        expect(txt).not.toContain("Upload and analyse"); // upload box, nav and buttons are not printed
        expect(txt).not.toContain("Print / save as PDF");
        expect(txt).toMatch(/weekly sales/i); // the chart for the selected event
      }
    }
    console.log(stats.join("\n"));
    // the screen is untouched after printing
    await expect(page.getByTestId("summary")).toBeVisible();
  });

  await test.step("a run that does not exist shows an error, not a blank page", async () => {
    await page.goto("/#/scorecard/does-not-exist");
    await expect(page.getByTestId("error").first()).toBeVisible();
    problems.length = 0; // the 404 is expected
  });

  expect(problems, problems.join("\n")).toEqual([]);
});
