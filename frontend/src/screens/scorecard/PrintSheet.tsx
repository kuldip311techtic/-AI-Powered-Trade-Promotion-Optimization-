// The one-page print / PDF layout. It is hidden on screen and is the ONLY thing shown by @media print (see styles.css), so the
// printed page is compact and fixed: headline, summary, top events, the chart, the three cuts, the readout, a footer.
// Everything here is plain text (no buttons); rows are capped and the sheet says how many more events are in the app.
import { WeeklyChart } from "../../components/charts/WeeklyChart";
import { fmtDateTime, fmtInt, fmtPct, fmtRoi, fmtUsd } from "../../lib/format";
import {
  CUT_LABEL, PRINT_CUT_ROWS, PRINT_EVENT_ROWS, cutKeyValue, dateRange, lowEvidenceThreshold, runRoiReason, verdictLabels, verdictText, type CutKey,
} from "../../lib/scorecardModel";
import type { CutRow, EventDetail, ResultsEvent, RunOut, ScorecardResults } from "../../types";

const CHART_W = 372;
const CHART_H = 205;
const na = (v: number | null | undefined, f: (n: number) => string, alt = "n/a") => (v == null || Number.isNaN(v) ? alt : f(v));

function PrintCut({ title, keyField, rows, threshold }: { title: string; keyField: CutKey; rows: CutRow[]; threshold: number }) {
  const shown = rows.slice(0, PRINT_CUT_ROWS);
  return (
    <div className="ps-cut">
      <h3>{title}</h3>
      <table>
        <thead><tr><th>{CUT_LABEL[keyField]}</th><th className="r">Events</th><th className="r">Avg lift</th><th className="r">Extra units</th><th className="r">ROI</th></tr></thead>
        <tbody>
          {shown.map((r) => (
            <tr key={cutKeyValue(r, keyField)}>
              <td>{cutKeyValue(r, keyField)}{r.low_evidence && <span className="ps-low" title="low evidence"> *</span>}</td>
              <td className="r">{fmtInt(r.n_events)}</td>
              <td className="r">{na(r.avg_lift_pct, fmtPct)}</td>
              <td className="r">{fmtInt(r.total_incremental_units)}</td>
              <td className="r">{na(r.avg_roi, fmtRoi)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > shown.length && <p className="ps-note">+{rows.length - shown.length} more in the app</p>}
      {rows.some((r) => r.low_evidence && shown.includes(r)) && <p className="ps-note">* low evidence (&lt;{threshold} events)</p>}
    </div>
  );
}

export function PrintSheet({ r, ranked, run, chartEvent, chartDetail }: {
  r: ScorecardResults; ranked: ResultsEvent[]; run: RunOut | undefined; chartEvent: ResultsEvent | null; chartDetail: EventDetail | null;
}) {
  const S = r.summary;
  const ro = r.readout;
  const top = ranked.slice(0, PRINT_EVENT_ROWS);
  const more = ranked.length - top.length;
  const threshold = lowEvidenceThreshold(r);
  const roiReason = runRoiReason(r);
  const someRoiMissing = top.some((e) => e.roi == null);
  const caveats = (ro && ro.caveats.length > 0 ? ro.caveats.map((c) => c.text) : r.caveats.map((c) => c.text)).slice(0, 3);
  const weekly = chartDetail?.weekly ?? [];
  return (
    <div className="print-sheet" data-testid="print-sheet">
      <header className="ps-head">
        <h1>Promotion scorecard</h1>
        <p>{run ? `${run.dataset_name} · ` : ""}{S.n_events} promotions{S.n_skus != null ? `, ${S.n_skus} SKUs` : ""}</p>
      </header>
      {ro && <p className="ps-headline">{ro.headline.text}</p>}
      <div className="ps-tiles">
        <div><span>Promotions analysed</span><strong>{fmtInt(S.n_events)}</strong></div>
        <div><span>Extra units</span><strong>{fmtInt(S.total_incremental_units)}</strong></div>
        <div><span>Average lift</span><strong>{na(S.avg_lift_pct, fmtPct)}</strong></div>
        <div><span>ROI</span><strong>{S.roi == null ? roiReason : fmtRoi(S.roi)}</strong></div>
        <div><span>Trade spend</span><strong>{na(S.total_spend, fmtUsd, "n/a")}</strong></div>
      </div>
      <p className="ps-note ps-meta" data-testid="print-meta">
        {Object.entries(verdictLabels(r)).map(([key, label]) => `${verdictText(label)}: ${fmtInt(S.verdict_counts?.[label] ?? 0)}`).join("   ·   ")}
        {"   |   "}
        {r.data_quality.warnings.length === 0
          ? "Data quality: no warnings"
          : `Data quality: ${r.data_quality.warnings.length} warning${r.data_quality.warnings.length === 1 ? "" : "s"} (${r.data_quality.warnings.slice(0, 3).map((w) => w.code).join(", ")}${r.data_quality.warnings.length > 3 ? ", ..." : ""}), see the app`}
      </p>
      <div className="ps-main">
        <div>
          <h3>Top promotions, best first</h3>
          <table className="ps-events">
            <thead>
              <tr><th className="r">#</th><th>SKU</th><th>Promo type</th><th>Dates</th><th className="r">Depth</th><th>Verdict</th><th className="r">Lift</th><th className="r">Extra units</th><th className="r">Spend</th><th className="r">ROI</th></tr>
            </thead>
            <tbody>
              {top.map((e, i) => (
                <tr key={e.event_code}>
                  <td className="r">{i + 1}</td>
                  <td>{e.sku}{e.sku_name ? ` ${e.sku_name}` : ""}{e.limited_baseline ? " ⚠" : ""}</td>
                  <td>{e.tactic}</td>
                  <td className="nowrap">{dateRange(e.start, e.end)}</td>
                  <td className="r">{na(e.depth_pct, fmtPct)}</td>
                  <td>{verdictText(e.verdict)}</td>
                  <td className="r">{na(e.lift_pct, fmtPct)}</td>
                  <td className="r">{fmtInt(e.incremental_units)}</td>
                  <td className="r">{na(e.trade_spend, fmtUsd)}</td>
                  <td className="r">{na(e.roi, fmtRoi)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="ps-note">
            {more > 0 ? `+${more} more promotion${more === 1 ? "" : "s"} in the app. ` : ""}
            {someRoiMissing ? `ROI n/a: ${roiReason}. ` : ""}
            {top.some((e) => e.limited_baseline) ? "⚠ limited baseline (few clean weeks)." : ""}
          </p>
        </div>
        <div className="ps-chart" data-testid="print-chart">
          <h3>{chartEvent ? `Weekly sales: ${chartEvent.sku}, ${chartEvent.tactic}` : "Weekly sales"}</h3>
          {chartEvent && <p className="ps-note">{dateRange(chartEvent.start, chartEvent.end)}, {chartEvent.retailer}</p>}
          {weekly.length > 0 ? <WeeklyChart weekly={weekly} width={CHART_W} height={CHART_H} compact /> : <p className="ps-note">Weekly chart not loaded.</p>}
        </div>
      </div>
      <div className="ps-cuts">
        <PrintCut title="By promo type" keyField="tactic" rows={r.cuts.by_tactic} threshold={threshold} />
        <PrintCut title="By depth band" keyField="depth_band" rows={r.cuts.by_depth_band} threshold={threshold} />
        <PrintCut title="By SKU" keyField="sku" rows={r.cuts.by_sku} threshold={threshold} />
      </div>
      {ro && (
        <div className="ps-readout">
          <div>
            <h3>What stood out</h3>
            <ul>{ro.takeaways.slice(0, 3).map((t, i) => <li key={i}>{t.text}</li>)}</ul>
          </div>
          {ro.try_next.length > 0 && (
            <div>
              <h3>Try next</h3>
              <ul>{ro.try_next.slice(0, 3).map((t, i) => <li key={i}>{t.text}</li>)}</ul>
            </div>
          )}
          <div>
            <h3>Caveats</h3>
            <ul>{caveats.map((c, i) => <li key={i}>{c}</li>)}</ul>
          </div>
        </div>
      )}
      <footer className="ps-foot">
        <span>Run {r.run_id ?? run?.id ?? "n/a"}{run ? ` · ${fmtDateTime(run.created_at)}` : ""}{ro ? ` · readout: ${ro.source === "template" ? "template wording" : "AI-written, checked against the results"}` : ""}</span>
        <span>Every number has its math in the app.</span>
      </footer>
    </div>
  );
}
