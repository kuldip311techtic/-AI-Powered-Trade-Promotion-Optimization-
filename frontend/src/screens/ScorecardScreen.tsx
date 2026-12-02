import { useMemo, useState } from "react";
import { api } from "../api";
import { VerdictChip } from "../components/Badges";
import { Num } from "../components/MathPanel";
import { AsyncBoundary, EmptyState, Skeleton } from "../components/States";
import { fmtShortDate } from "../lib/format";
import { Link, navigate, paths, setQuery, useLocation } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import type { ScorecardRow, Verdict } from "../types";

const VERDICTS: Verdict[] = ["Strong", "Profitable", "Loser"];
const VERDICT_ORDER: Record<string, number> = { Strong: 0, Profitable: 1, Loser: 2 };

type SortKey = "event_code" | "product" | "retailer" | "tactic" | "depth" | "start_date" | "lift" | "gross" | "net" | "spend" | "margin" | "roi" | "verdict";
const ACCESSORS: Record<SortKey, (r: ScorecardRow) => number | string> = {
  event_code: (r) => r.event_code,
  product: (r) => r.sku,
  retailer: (r) => r.retailer,
  tactic: (r) => r.tactic,
  depth: (r) => r.depth.value,
  start_date: (r) => r.start_date,
  lift: (r) => r.lift_pct.value,
  gross: (r) => r.gross_incremental_units.value,
  net: (r) => r.net_units.value,
  spend: (r) => r.trade_spend.value,
  margin: (r) => r.incremental_margin.value,
  roi: (r) => r.roi.value,
  verdict: (r) => VERDICT_ORDER[r.verdict] ?? 9,
};

const COLUMNS: { key: SortKey; label: string; num?: boolean }[] = [
  { key: "event_code", label: "Event" },
  { key: "product", label: "Product" },
  { key: "retailer", label: "Retailer" },
  { key: "tactic", label: "Tactic" },
  { key: "depth", label: "Depth", num: true },
  { key: "start_date", label: "Dates" },
  { key: "lift", label: "Lift", num: true },
  { key: "gross", label: "Gross units", num: true },
  { key: "net", label: "Net units", num: true },
  { key: "spend", label: "Trade spend", num: true },
  { key: "margin", label: "Incr. margin", num: true },
  { key: "roi", label: "ROI", num: true },
  { key: "verdict", label: "Verdict" },
];

function Select({ label, value, options, onChange }: { label: string; value: string; options: string[]; onChange: (v: string) => void }) {
  return (
    <label className="field compact">
      <span>{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">All</option>
        {options.map((o) => (
          <option key={o} value={o}>{o}</option>
        ))}
      </select>
    </label>
  );
}

export function ScorecardScreen({ runId }: { runId: string }) {
  const state = useAsync(() => api.getScorecard(runId), [runId]);
  const { query } = useLocation();
  const [sort, setSort] = useState<{ key: SortKey; dir: "asc" | "desc" }>({ key: "roi", dir: "desc" });

  const f = {
    retailer: query.get("retailer") ?? "",
    sku: query.get("sku") ?? "",
    tactic: query.get("tactic") ?? "",
    verdicts: (query.get("verdict") ?? "").split(",").filter(Boolean),
  };

  const toggleVerdict = (v: Verdict) => {
    const next = f.verdicts.includes(v) ? f.verdicts.filter((x) => x !== v) : [...f.verdicts, v];
    setQuery({ verdict: next.join(",") });
  };

  const rows = state.data?.rows ?? [];
  const opts = useMemo(
    () => ({
      retailer: [...new Set(rows.map((r) => r.retailer))].sort(),
      sku: [...new Set(rows.map((r) => r.sku))].sort(),
      tactic: [...new Set(rows.map((r) => r.tactic))].sort(),
    }),
    [rows],
  );
  const filtered = useMemo(() => {
    const out = rows.filter(
      (r) =>
        (!f.retailer || r.retailer === f.retailer) &&
        (!f.sku || r.sku === f.sku) &&
        (!f.tactic || r.tactic === f.tactic) &&
        (f.verdicts.length === 0 || f.verdicts.includes(r.verdict)),
    );
    const acc = ACCESSORS[sort.key];
    return out.sort((a, b) => {
      const x = acc(a);
      const y = acc(b);
      const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
      return sort.dir === "asc" ? c : -c;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, f.retailer, f.sku, f.tactic, f.verdicts.join(","), sort]);

  const hasFilter = !!(f.retailer || f.sku || f.tactic || f.verdicts.length);
  const clear = () => setQuery({ retailer: null, sku: null, tactic: null, verdict: null });

  return (
    <div className="stack">
      <h1>Event scorecard</h1>
      <AsyncBoundary
        state={state}
        errorTitle="Could not load the scorecard"
        skeleton={<Skeleton rows={10} height={22} label="Loading the scorecard" />}
        isEmpty={(d) => d.rows.length === 0}
        empty={
          <EmptyState title="No events in this run" action={<Link to={paths.upload()} className="btn">Upload data</Link>}>
            The engine produced no promotion events for this run. Check the validation report for excluded rows, then run the analysis again.
          </EmptyState>
        }
      >
        {() => (
          <section className="card">
            <div className="filters" role="group" aria-label="Filters">
              <Select label="Retailer" value={f.retailer} options={opts.retailer} onChange={(v) => setQuery({ retailer: v })} />
              <Select label="SKU" value={f.sku} options={opts.sku} onChange={(v) => setQuery({ sku: v })} />
              <Select label="Tactic" value={f.tactic} options={opts.tactic} onChange={(v) => setQuery({ tactic: v })} />
              <div className="field compact">
                <span>Verdict</span>
                <div className="chips">
                  {VERDICTS.map((v) => {
                    const on = f.verdicts.includes(v);
                    return (
                      <button key={v} type="button" className={`chip-btn ${on ? "on" : ""}`} aria-pressed={on} onClick={() => toggleVerdict(v)}>
                        <VerdictChip verdict={v} />
                      </button>
                    );
                  })}
                </div>
              </div>
              {hasFilter && (
                <button type="button" className="btn btn-small" onClick={clear}>Clear filters</button>
              )}
            </div>
            <p className="muted small" role="status" data-testid="row-count">
              Showing {filtered.length} of {rows.length} events. Click a column heading to sort, a number for the math, a row to open the event.
            </p>
            {filtered.length === 0 ? (
              <EmptyState title="No events match these filters" action={<button type="button" className="btn" onClick={clear}>Clear filters</button>}>
                Try removing a filter, or pick a different retailer, SKU, tactic or verdict.
              </EmptyState>
            ) : (
              <div className="table-wrap">
                <table className="table table-dense" data-testid="scorecard-table">
                  <thead>
                    <tr>
                      {COLUMNS.map((c) => (
                        <th key={c.key} scope="col" className={c.num ? "r" : ""} aria-sort={sort.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>
                          <button
                            type="button"
                            className="sort-btn"
                            onClick={() => setSort((s) => ({ key: c.key, dir: s.key === c.key && s.dir === "desc" ? "asc" : "desc" }))}
                          >
                            {c.label}
                            <span aria-hidden="true" className="sort-ind">{sort.key === c.key ? (sort.dir === "asc" ? " ▲" : " ▼") : ""}</span>
                          </button>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((r) => (
                      <tr key={r.event_id} className="clickable" onClick={() => navigate(paths.event(runId, r.event_id))}>
                        <th scope="row" className="nowrap">
                          <Link to={paths.event(runId, r.event_id)} className="strong-link" onClick={(e) => e.stopPropagation()}>
                            {r.event_code}
                          </Link>
                          {r.flags.length > 0 && <span className="flag-dot" title={r.flags.join("; ")} aria-label={`${r.flags.length} data flag${r.flags.length > 1 ? "s" : ""}: ${r.flags.join("; ")}`}> &#9873;</span>}
                        </th>
                        <td>
                          <div>{r.product_name}</div>
                          <div className="muted small">{r.sku} &middot; {r.subcategory}</div>
                        </td>
                        <td>{r.retailer}</td>
                        <td>{r.tactic}</td>
                        <td className="r"><Num metric={r.depth} /></td>
                        <td className="nowrap">{fmtShortDate(r.start_date)} to {fmtShortDate(r.end_date)} <span className="muted small">({r.n_weeks}w)</span></td>
                        <td className="r"><Num metric={r.lift_pct} /></td>
                        <td className="r"><Num metric={r.gross_incremental_units} /></td>
                        <td className="r"><Num metric={r.net_units} /></td>
                        <td className="r"><Num metric={r.trade_spend} /></td>
                        <td className="r"><Num metric={r.incremental_margin} /></td>
                        <td className="r"><Num metric={r.roi} /></td>
                        <td><VerdictChip verdict={r.verdict} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}
      </AsyncBoundary>
    </div>
  );
}
