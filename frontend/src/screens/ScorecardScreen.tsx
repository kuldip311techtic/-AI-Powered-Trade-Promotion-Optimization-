import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { VerdictChip } from "../components/Badges";
import { Num } from "../components/MathPanel";
import { AsyncBoundary, EmptyState, PageHead, Skeleton } from "../components/States";
import { fmtInt, fmtShortDate } from "../lib/format";
import { useIsScorecard } from "../lib/mode";
import { Link, navigate, paths, setQuery, useLocation } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import { useResults } from "../lib/useResults";
import type { ScorecardRow, Verdict } from "../types";

const CLASSIC_VERDICTS: Verdict[] = ["Strong", "Profitable", "Loser"];
const SCORECARD_VERDICTS: Verdict[] = ["Worked", "Broke even", "Lost money"];
// best to worst; labels not listed here (unknown) sort last
const VERDICT_ORDER: Record<string, number> = { Strong: 0, Worked: 0, Profitable: 1, "Broke even": 1, Loser: 2, "Lost money": 2, "n/a": 3 };
const PAGE_SIZES = [25, 50, 100];

type SortKey = "event_code" | "product" | "retailer" | "tactic" | "depth" | "start_date" | "lift" | "gross" | "net" | "spend" | "margin" | "roi" | "verdict";
// null (e.g. ROI without margin data) always sorts last, in either direction
const ACCESSORS: Record<SortKey, (r: ScorecardRow) => number | string | null> = {
  event_code: (r) => r.event_code,
  product: (r) => r.product_name || r.sku,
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

// width in px; the product column takes whatever is left
type Column = { key: SortKey; label: string; num?: boolean; w?: number };
const COLUMNS: Column[] = [
  { key: "event_code", label: "Event", w: 112 },
  { key: "product", label: "Product" },
  { key: "retailer", label: "Retailer", w: 84 },
  { key: "tactic", label: "Tactic", w: 114 },
  { key: "depth", label: "Depth", num: true, w: 56 },
  { key: "start_date", label: "Dates", w: 112 },
  { key: "lift", label: "Lift", num: true, w: 62 },
  { key: "gross", label: "Gross units", num: true, w: 78 },
  { key: "net", label: "Net units", num: true, w: 70 },
  { key: "spend", label: "Trade spend", num: true, w: 88 },
  { key: "margin", label: "Incr. margin", num: true, w: 90 },
  { key: "roi", label: "ROI", num: true, w: 66 },
  { key: "verdict", label: "Verdict", w: 106 },
];

/** Scorecard mode: "Gross units" becomes "Extra units" and the net-units column (it includes cannibalization) goes away. */
const SCORECARD_COLUMNS: Column[] = COLUMNS.filter((c) => c.key !== "net").map((c) => (c.key === "gross" ? { ...c, label: "Extra units" } : c));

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

function ActiveChip({ label, onRemove }: { label: string; onRemove: () => void }) {
  return (
    <span className="filter-chip">
      {label}
      <button type="button" onClick={onRemove} aria-label={`Remove filter ${label}`}>&times;</button>
    </span>
  );
}

export function ScorecardScreen({ runId }: { runId: string }) {
  const sc = useIsScorecard();
  const columns = sc ? SCORECARD_COLUMNS : COLUMNS;
  const state = useAsync(() => api.getScorecard(runId), [runId]);
  const results = useResults(runId);
  // per-event extras from results.json (joined on event code); missing if that request fails, which is not fatal
  const extra = useMemo(() => new Map((results.data?.events ?? []).map((e) => [e.event_code, e])), [results.data]);
  const { query } = useLocation();
  const [sort, setSort] = useState<{ key: SortKey; dir: "asc" | "desc" }>({ key: "roi", dir: "desc" });
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(25);

  const f = {
    retailer: query.get("retailer") ?? "",
    sku: query.get("sku") ?? "",
    tactic: query.get("tactic") ?? "",
    q: query.get("q") ?? "",
    verdicts: (query.get("verdict") ?? "").split(",").filter(Boolean),
  };
  const [search, setSearch] = useState(f.q);
  useEffect(() => setSearch(f.q), [f.q]);

  const toggleVerdict = (v: string) => {
    const next = f.verdicts.includes(v) ? f.verdicts.filter((x) => x !== v) : [...f.verdicts, v];
    setQuery({ verdict: next.join(",") });
  };

  const rows = state.data?.rows ?? [];
  // the mode's usual labels plus any other label present in the data (never drop an unknown one)
  const verdictOptions = useMemo(() => {
    const base = sc ? SCORECARD_VERDICTS : CLASSIC_VERDICTS;
    const extraLabels = [...new Set(rows.map((r) => r.verdict))].filter((v) => !base.includes(v));
    return [...base, ...extraLabels];
  }, [rows, sc]);
  const opts = useMemo(
    () => ({
      retailer: [...new Set(rows.map((r) => r.retailer))].sort(),
      sku: [...new Set(rows.map((r) => r.sku))].sort(),
      tactic: [...new Set(rows.map((r) => r.tactic))].sort(),
    }),
    [rows],
  );
  const filtered = useMemo(() => {
    const needle = f.q.trim().toLowerCase();
    const out = rows.filter(
      (r) =>
        (!f.retailer || r.retailer === f.retailer) &&
        (!f.sku || r.sku === f.sku) &&
        (!f.tactic || r.tactic === f.tactic) &&
        (f.verdicts.length === 0 || f.verdicts.includes(r.verdict)) &&
        (!needle || `${r.event_code} ${r.sku} ${r.product_name}`.toLowerCase().includes(needle)),
    );
    const acc = ACCESSORS[sort.key];
    return out.sort((a, b) => {
      const x = acc(a);
      const y = acc(b);
      if (x == null || y == null) return x == null && y == null ? 0 : x == null ? 1 : -1;
      const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
      return sort.dir === "asc" ? c : -c;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, f.retailer, f.sku, f.tactic, f.q, f.verdicts.join(","), sort]);

  const filterKey = `${f.retailer}|${f.sku}|${f.tactic}|${f.q}|${f.verdicts.join(",")}`;
  useEffect(() => setPage(0), [filterKey, sort, pageSize]);

  const hasFilter = !!(f.retailer || f.sku || f.tactic || f.q || f.verdicts.length);
  const clear = () => setQuery({ retailer: null, sku: null, tactic: null, verdict: null, q: null });

  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  const cur = Math.min(page, pageCount - 1);
  const from = filtered.length === 0 ? 0 : cur * pageSize + 1;
  const to = Math.min(filtered.length, (cur + 1) * pageSize);
  const visible = filtered.slice(cur * pageSize, (cur + 1) * pageSize);

  return (
    <div className="stack">
      <PageHead title="Event scorecard" sub={`One row per promotion event: lift, ${sc ? "extra units, " : ""}trade spend, incremental margin and ROI. Click a number for the math, a row to open the event.`} />
      <AsyncBoundary
        state={state}
        errorTitle="Could not load the scorecard"
        skeleton={<Skeleton rows={12} height={26} label="Loading the scorecard" />}
        isEmpty={(d) => d.rows.length === 0}
        empty={
          <EmptyState title="No events in this run" action={<Link to={paths.upload()} className="btn">Upload data</Link>}>
            The engine produced no promotion events for this run. Check the validation report for excluded rows, then run the analysis again.
          </EmptyState>
        }
      >
        {() => (
          <section className="card flush" aria-label="Events">
            <div className="sc-toolbar" role="group" aria-label="Filters">
              <label className="field search">
                <span>Search</span>
                <input
                  type="search"
                  value={search}
                  placeholder="SKU, product or event code"
                  onChange={(e) => {
                    setSearch(e.target.value);
                    setQuery({ q: e.target.value });
                  }}
                />
              </label>
              <Select label="Retailer" value={f.retailer} options={opts.retailer} onChange={(v) => setQuery({ retailer: v })} />
              <Select label="SKU" value={f.sku} options={opts.sku} onChange={(v) => setQuery({ sku: v })} />
              <Select label="Tactic" value={f.tactic} options={opts.tactic} onChange={(v) => setQuery({ tactic: v })} />
              <div className="field compact">
                <span>Verdict</span>
                <div className="chips">
                  {verdictOptions.map((v) => {
                    const on = f.verdicts.includes(v);
                    return (
                      <button key={v} type="button" className={`chip-btn ${on ? "on" : ""}`} aria-pressed={on} onClick={() => toggleVerdict(v)}>
                        <VerdictChip verdict={v} />
                      </button>
                    );
                  })}
                </div>
              </div>
              <span className="spacer" />
              <p className="muted sc-count" role="status" data-testid="row-count">
                Showing {fmtInt(from)}-{fmtInt(to)} of {fmtInt(filtered.length)} events
                {filtered.length !== rows.length && ` (${fmtInt(rows.length)} in this run)`}
              </p>
            </div>
            {hasFilter && (
              <div className="sc-active" aria-label="Active filters">
                <span className="muted small">Filtered by</span>
                {f.q && <ActiveChip label={`Search: ${f.q}`} onRemove={() => setQuery({ q: null })} />}
                {f.retailer && <ActiveChip label={`Retailer: ${f.retailer}`} onRemove={() => setQuery({ retailer: null })} />}
                {f.sku && <ActiveChip label={`SKU: ${f.sku}`} onRemove={() => setQuery({ sku: null })} />}
                {f.tactic && <ActiveChip label={`Tactic: ${f.tactic}`} onRemove={() => setQuery({ tactic: null })} />}
                {f.verdicts.map((v) => (
                  <ActiveChip key={v} label={`Verdict: ${v}`} onRemove={() => toggleVerdict(v)} />
                ))}
                <button type="button" className="link-btn" onClick={clear}>Clear all</button>
              </div>
            )}
            {filtered.length === 0 ? (
              <div style={{ padding: 20 }}>
                <EmptyState title="No events match these filters" action={<button type="button" className="btn" onClick={clear}>Clear all filters</button>}>
                  Try removing a filter, or pick a different retailer, SKU, tactic or verdict.
                </EmptyState>
              </div>
            ) : (
              <>
                {sc && rows.some((r) => r.roi.value == null) && (
                  <p className="muted small" style={{ margin: "0 20px 10px" }} data-testid="roi-na-note">
                    ROI shows n/a where there is no margin or spend data for the event (hover for the reason).
                  </p>
                )}
                <div className="sc-scroll">
                  <table className="table table-zebra sc-table" data-testid="scorecard-table">
                    <colgroup>
                      {columns.map((c) => (
                        <col key={c.key} style={c.w ? { width: c.w } : undefined} />
                      ))}
                    </colgroup>
                    <thead>
                      <tr>
                        {columns.map((c) => (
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
                      {visible.map((r) => (
                        <tr key={r.event_id} className="clickable" onClick={() => navigate(paths.event(runId, r.event_id))}>
                          <th scope="row" className="nowrap" title={r.flags.length ? `Data flags: ${r.flags.join("; ")}` : undefined}>
                            <Link to={paths.event(runId, r.event_id)} className="strong-link" onClick={(e) => e.stopPropagation()}>
                              {r.event_code}
                            </Link>
                            {r.flags.length > 0 && <span className="flag-dot" aria-label={`${r.flags.length} data flag${r.flags.length > 1 ? "s" : ""}: ${r.flags.join("; ")}`}> &#9873;</span>}
                          </th>
                          <td className="cell-prod" title={`${r.product_name} (${r.sku}, ${r.subcategory})`}>
                            <div className="pn">{r.product_name}</div>
                            <div className="ps">{r.sku} &middot; {r.subcategory}</div>
                            {extra.get(r.event_code)?.limited_baseline && (
                              <span className="chip low-ev" style={{ marginTop: 3, fontSize: 11, whiteSpace: "normal" }} title="Fewer clean weeks than the baseline needs, so the extra-units figure is less certain" data-testid="limited-baseline">Not enough baseline data</span>
                            )}
                          </td>
                          <td title={r.retailer}>{r.retailer}</td>
                          <td title={r.tactic}>{r.tactic}</td>
                          <td className="r"><Num metric={r.depth} /></td>
                          <td className="cell-dates">
                            <div>{fmtShortDate(r.start_date)} &ndash; {fmtShortDate(r.end_date)}</div>
                            <div className="d2">{r.n_weeks} week{r.n_weeks === 1 ? "" : "s"}</div>
                          </td>
                          <td className="r"><Num metric={r.lift_pct} /></td>
                          <td className="r"><Num metric={r.gross_incremental_units} /></td>
                          {!sc && <td className="r"><Num metric={r.net_units} /></td>}
                          <td className="r"><Num metric={r.trade_spend} /></td>
                          <td className="r"><Num metric={r.incremental_margin} naReason={extra.get(r.event_code)?.roi_reason ?? "needs margin data"} /></td>
                          <td className="r roi-cell"><Num metric={r.roi} naReason={extra.get(r.event_code)?.roi_reason ?? "needs margin data"} /></td>
                          <td><VerdictChip verdict={r.verdict} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="pager">
                  <label className="pg-ctrl small muted">
                    Rows per page
                    <select value={pageSize} onChange={(e) => setPageSize(Number(e.target.value))} aria-label="Rows per page">
                      {PAGE_SIZES.map((s) => (
                        <option key={s} value={s}>{s}</option>
                      ))}
                    </select>
                  </label>
                  <div className="pg-ctrl">
                    <span className="small muted">Page {cur + 1} of {pageCount}</span>
                    <button type="button" className="btn btn-small" disabled={cur === 0} onClick={() => setPage(cur - 1)}>&larr; Previous</button>
                    <button type="button" className="btn btn-small" disabled={cur >= pageCount - 1} onClick={() => setPage(cur + 1)}>Next &rarr;</button>
                  </div>
                </div>
              </>
            )}
          </section>
        )}
      </AsyncBoundary>
    </div>
  );
}
