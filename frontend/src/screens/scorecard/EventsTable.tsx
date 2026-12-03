// Section 3: the ranked event table. Row click (or the SKU button) selects the event for the chart below.
import { useMemo, useState } from "react";
import { VerdictChip } from "../../components/Badges";
import { MathNumber } from "../../components/MathNumber";
import { fmtInt, fmtPct, fmtUsd, fmtRoi } from "../../lib/format";
import { dateRange, factOf, roiReasonText, verdictText } from "../../lib/scorecardModel";
import type { ResultsEvent, ScorecardResults } from "../../types";

type SortKey = "rank" | "sku" | "tactic" | "start" | "depth" | "verdict" | "lift" | "units" | "spend" | "roi";
const VERDICT_ORDER: Record<string, number> = { Worked: 0, "Broke even": 1, "Lost money": 2 };

const COLS: { key: SortKey; label: string; num?: boolean; hint?: string }[] = [
  { key: "rank", label: "Rank", num: true, hint: "Position in the ranking (best first)" },
  { key: "sku", label: "SKU" },
  { key: "tactic", label: "Promo type" },
  { key: "start", label: "Dates" },
  { key: "depth", label: "Depth", num: true, hint: "How deep the discount was" },
  { key: "verdict", label: "Verdict" },
  { key: "lift", label: "Lift", num: true, hint: "Extra units as a percentage of normal sales" },
  { key: "units", label: "Extra units", num: true, hint: "Units sold above what normal sales would have been" },
  { key: "spend", label: "Trade spend", num: true },
  { key: "roi", label: "ROI", num: true, hint: "Return on trade spend: profit earned per dollar of promotion cost" },
];

interface Row { e: ResultsEvent; rank: number }

const val = (row: Row, k: SortKey): number | string | null => {
  const e = row.e;
  switch (k) {
    case "rank": return row.rank;
    case "sku": return e.sku;
    case "tactic": return e.tactic;
    case "start": return e.start ?? null;
    case "depth": return e.depth_pct;
    case "verdict": return VERDICT_ORDER[e.verdict] ?? 3;
    case "lift": return e.lift_pct;
    case "units": return e.incremental_units;
    case "spend": return e.trade_spend;
    case "roi": return e.roi;
  }
};

/** A verdict chip; a button that opens the ROI math when the event has an ROI (the verdict is a function of it). */
export function VerdictCell({ e, open }: { e: ResultsEvent; open?: (id: string) => void }) {
  const text = verdictText(e.verdict);
  const chip = <VerdictChip verdict={e.verdict} label={text} />;
  const roiFact = factOf(e.fact_ids, "roi");
  if (e.roi == null || !roiFact || !open) {
    const why = e.roi == null ? `Not rated: ROI is missing (${roiReasonText(e.roi_reason)})` : undefined;
    return <span title={why}>{chip}</span>;
  }
  return (
    <button
      type="button" className="chip-btn-plain" onClick={(ev) => { ev.stopPropagation(); open(roiFact); }}
      aria-haspopup="dialog" aria-label={`Show the math for verdict ${text} (ROI ${fmtRoi(e.roi)})`} title="Verdict comes from ROI: show the math" data-fact-id={roiFact}
    >
      {chip}
    </button>
  );
}

export function EventsTable({ r, ranked, selected, onSelect, open, initialRows = 25 }: {
  r: ScorecardResults; ranked: ResultsEvent[]; selected: string | null; onSelect: (code: string) => void; open: (id: string) => void; initialRows?: number;
}) {
  const [sort, setSort] = useState<{ key: SortKey; dir: "asc" | "desc" }>({ key: "rank", dir: "asc" });
  const [all, setAll] = useState(false);
  const rows = useMemo<Row[]>(() => {
    const base = ranked.map((e, i) => ({ e, rank: i + 1 }));
    const dir = sort.dir === "asc" ? 1 : -1;
    return base.sort((a, b) => {
      const x = val(a, sort.key);
      const y = val(b, sort.key);
      if (x == null && y == null) return a.rank - b.rank;
      if (x == null) return 1; // missing values always last
      if (y == null) return -1;
      const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
      return c * dir || a.rank - b.rank;
    });
  }, [ranked, sort]);
  const shown = all ? rows : rows.slice(0, initialRows);
  const byRoi = r.summary.ranking_basis === "roi";
  const toggle = (key: SortKey) => setSort((s) => (s.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: key === "lift" || key === "units" || key === "roi" || key === "spend" || key === "depth" ? "desc" : "asc" }));

  return (
    <section className="card flush screen-only" aria-labelledby="ev-h" data-testid="events-section">
      <div className="sc-sec-head">
        <h2 id="ev-h">Promotions, best first</h2>
        <p className="muted small">
          Ranked by {byRoi ? "ROI (return on trade spend)" : "extra units, then lift: ROI needs margin data"}. Click a row to see its weekly sales below. Click any blue number to see the math.
        </p>
      </div>
      <div className="table-wrap">
        <table className="table table-dense sc-events" data-testid="events-table">
          <caption className="sr-only">Promotions ranked best first. Column headings are buttons that sort the table.</caption>
          <thead>
            <tr>
              {COLS.map((c) => {
                const active = sort.key === c.key;
                return (
                  <th key={c.key} scope="col" className={c.num ? "r" : ""} aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : "none"} title={c.hint}>
                    <button type="button" className="sort-btn" onClick={() => toggle(c.key)}>
                      {c.label}<span aria-hidden="true">{active ? (sort.dir === "asc" ? " ▲" : " ▼") : ""}</span>
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {shown.map(({ e, rank }) => {
              const on = e.event_code === selected;
              const ids = e.fact_ids;
              const roiNa = roiReasonText(e.roi_reason);
              return (
                <tr key={e.event_code} className={`clickable ${on ? "selected" : ""}`} aria-current={on ? "true" : undefined} onClick={() => onSelect(e.event_code)} data-testid="event-row" data-event-code={e.event_code}>
                  <td className="r"><strong>{rank}</strong></td>
                  <th scope="row" className="cell-sku">
                    <button type="button" className="link-btn" aria-pressed={on} onClick={(ev) => { ev.stopPropagation(); onSelect(e.event_code); }} title={`Show ${e.sku} in the chart (${e.event_code})`}>
                      {e.sku}
                    </button>
                    {e.sku_name && <span className="muted small d2" data-testid="sku-name">{e.sku_name}</span>}
                    <span className="muted small d2">{e.retailer}</span>
                    {e.limited_baseline && (
                      <span className="chip limited-base" title={`Limited baseline: fewer clean weeks than the minimum${r.baseline.min_clean_weeks ? ` (${r.baseline.min_clean_weeks})` : ""}, so the normal-sales estimate is less certain`}>
                        <span aria-hidden="true">&#9888;</span> limited baseline
                      </span>
                    )}
                  </th>
                  <td>{e.tactic}</td>
                  <td className="nowrap small">{dateRange(e.start, e.end)}</td>
                  <td className="r"><MathNumber factId={factOf(ids, "depth_pct")} value={e.depth_pct} text={e.depth_pct == null ? "" : fmtPct(e.depth_pct)} label="depth" naReason="no discount depth in the promotion data" /></td>
                  <td><VerdictCell e={e} open={open} /></td>
                  <td className={`r ${e.lift_pct == null ? "" : e.lift_pct >= 0 ? "pos" : "neg"}`}><MathNumber factId={factOf(ids, "lift_pct")} value={e.lift_pct} text={e.lift_pct == null ? "" : fmtPct(e.lift_pct)} label="lift" naReason="no normal sales to compare with" /></td>
                  <td className="r"><MathNumber factId={factOf(ids, "incremental_units")} value={e.incremental_units} text={fmtInt(e.incremental_units)} label="extra units" /></td>
                  <td className="r"><MathNumber factId={factOf(ids, "trade_spend")} value={e.trade_spend} text={e.trade_spend == null ? "" : fmtUsd(e.trade_spend)} label="trade spend" na="needs spend data" naReason="needs spend data" /></td>
                  <td className={`r ${e.roi == null ? "" : e.roi >= 0 ? "pos" : "neg"}`}><MathNumber factId={factOf(ids, "roi")} value={e.roi} text={fmtRoi(e.roi)} label="ROI" na={roiNa} naReason={roiNa} className="roi-na" /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {rows.length > initialRows && (
        <div className="sc-more">
          <button type="button" className="btn btn-small" onClick={() => setAll((v) => !v)} aria-expanded={all}>
            {all ? `Show only the top ${initialRows}` : `Show all ${rows.length} promotions`}
          </button>
        </div>
      )}
    </section>
  );
}
