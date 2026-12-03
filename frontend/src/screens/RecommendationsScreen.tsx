import { useMemo, useState } from "react";
import { api } from "../api";
import { RULE_NAMES } from "../components/Badges";
import { FactChip, FactNum, Num, useMath } from "../components/MathPanel";
import { AsyncBoundary, EmptyState, PageHead, Skeleton, SkeletonCards } from "../components/States";
import { shortlistEventsFact } from "../lib/factIds";
import { Link, paths } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import type { Confidence, RecommendationCard, RecommendationsOut, ShortlistRow } from "../types";

// ---------- small shared pieces ----------
/** Collapsed list of the fact chips behind a text; every chip still opens its "show the math" view. */
export function Evidence({ factIds, label = "Show evidence" }: { factIds: string[]; label?: string }) {
  if (factIds.length === 0) return null;
  return (
    <details className="evidence">
      <summary>
        {label} ({factIds.length} fact{factIds.length === 1 ? "" : "s"})
      </summary>
      <p className="muted small" style={{ margin: "8px 0 0" }}>Click a fact to see how it was calculated.</p>
      <span className="chips">
        {factIds.map((f) => (
          <FactChip key={f} factId={f} />
        ))}
      </span>
    </details>
  );
}

const RULE_ICON: Record<string, string> = { R1: "■", R2: "▲", R3: "⇄", R4: "↓", R5: "◐", R6: "◷" };

export function ActionPill({ rule }: { rule: string }) {
  return (
    <span className={`action-pill pill-${rule}`} title={`Rule ${rule}`}>
      <span aria-hidden="true">{RULE_ICON[rule] ?? "•"}</span> {RULE_NAMES[rule] ?? "Action"}
    </span>
  );
}

const DOTS: Record<Confidence, number> = { High: 3, Medium: 2, Low: 1 };
export function ConfidenceDots({ confidence }: { confidence: Confidence }) {
  return (
    <span className={`conf-dots conf-${confidence.toLowerCase()}`} title={confidence === "Low" ? "Low evidence: fewer than 2 events" : `${confidence} confidence`}>
      <span className="dots" aria-hidden="true">
        {[1, 2, 3].map((i) => (
          <i key={i} className={i <= DOTS[confidence] ? "on" : ""} />
        ))}
      </span>
      {confidence} confidence
    </span>
  );
}

const MONEY = /\$[\d,]+(?:\.\d+)?/;
/** The dollar figure quoted in the card's own expected-impact text (shown verbatim), and the fact behind it. */
function keyFigure(c: RecommendationCard): { text: string; value: number; factId: string } | null {
  const factId = c.fact_ids.find((f) => f.endsWith(":annual_spend"));
  const m = MONEY.exec(c.expected_impact);
  if (!factId || !m) return null;
  return { text: m[0], value: Number(m[0].replace(/[$,]/g, "")), factId };
}

function KeyFigure({ fig }: { fig: { text: string; factId: string } }) {
  const { open } = useMath();
  return (
    <button
      type="button"
      className="num key-num"
      onClick={() => open(fig.factId)}
      aria-haspopup="dialog"
      aria-label={`Annual trade spend at stake: ${fig.text}. Show the math`}
      title="Annual trade spend at stake: show the math"
      data-fact-id={fig.factId}
    >
      {fig.text}
    </button>
  );
}

// ---------- cards ----------
function Card({ c }: { c: RecommendationCard }) {
  const low = c.confidence === "Low";
  const fig = keyFigure(c);
  return (
    <article className={`rec-card ${low ? "rec-low" : ""}`} aria-labelledby={`rec-${c.rank}`} data-testid="rec-card" data-rule={c.rule_id} data-confidence={c.confidence}>
      <div className="rec-top">
        <div className="rec-rank" aria-label={`Rank ${c.rank}`}>{c.rank}</div>
        <div className="rec-main">
          <div className="rec-pills">
            <ActionPill rule={c.rule_id} />
            {low && <span className="chip low-ev">Low evidence</span>}
            {c.source === "template" && (
              <span className="chip src-template" title="Text produced from a fixed template, not by the language model">Standard wording</span>
            )}
            {!c.grounding_ok && (
              <span className="chip ground-bad" title="The grounding checker found a mismatch">&#9888; Grounding check failed</span>
            )}
          </div>
          <h3 id={`rec-${c.rank}`} className="rec-headline">{c.title}</h3>
          <p className="rec-action"><span className="rec-action-label">Action</span>{c.action}</p>
        </div>
        <div className="rec-key">
          {fig && (
            <>
              <KeyFigure fig={fig} />
              <span className="rec-key-cap">annual trade spend at stake</span>
            </>
          )}
          <ConfidenceDots confidence={c.confidence} />
        </div>
      </div>
      <dl className="rec-body">
        <div><dt>Why</dt><dd>{c.why}</dd></div>
        <div><dt>Expected impact</dt><dd>{c.expected_impact}</dd></div>
      </dl>
      {(low || c.caveats.length > 0) && (
        <div className={`caveat ${low ? "caveat-low" : ""}`} role="note">
          {low && <strong>Low evidence. </strong>}
          {c.caveats.length > 0 ? (
            <ul>
              {c.caveats.map((cv) => (
                <li key={cv}>{cv}</li>
              ))}
            </ul>
          ) : (
            "Based on very few events; treat as a prompt to investigate."
          )}
        </div>
      )}
      <div className="rec-foot">
        <Evidence factIds={c.fact_ids} />
      </div>
    </article>
  );
}

// ---------- status line ----------
function NarrativeStatus({ r }: { r: RecommendationsOut }) {
  const total = r.cards.length;
  const nTemplate = r.cards.filter((c) => c.source === "template").length;
  const summaryAi = r.executive_summary?.source === "llm";
  let kind: "ok" | "warn" | "plain";
  let text: string;
  if (total === 0) {
    kind = r.mode === "template" ? "plain" : "ok";
    text = r.mode === "template" ? "Standard wording (no AI key set or AI step skipped)" : "AI-written and checked against the facts";
  } else if (nTemplate === 0 && r.executive_summary && !summaryAi) {
    kind = "warn";
    text = "All cards are AI-written and checked against the facts. The summary uses standard wording because the model's summary did not pass the fact-check";
  } else if (nTemplate === 0) {
    kind = "ok";
    text = "AI-written and checked against the facts";
  } else if (nTemplate < total) {
    kind = "warn";
    text = `${nTemplate} of ${total} cards use standard wording because the model's text did not pass the fact-check; the actions are unchanged`;
  } else if (summaryAi) {
    // the model clearly ran (its summary is AI-written) but none of its card text passed
    kind = "warn";
    text = `All ${total} cards use standard wording because the model's text did not pass the fact-check; the actions are unchanged`;
  } else {
    kind = "plain";
    text = "Standard wording (no AI key set or AI step skipped)";
  }
  return (
    <p className={`status-line status-${kind}`} data-testid="mode-line">
      <span className="sl-icon" aria-hidden="true">{kind === "ok" ? "✓" : kind === "warn" ? "!" : "i"}</span>
      <span>{text}</span>
      {!r.grounding_ok && <span className="chip ground-bad">&#9888; Grounding check failed</span>}
    </p>
  );
}

function HeroSummary({ r }: { r: RecommendationsOut }) {
  const s = r.executive_summary;
  return (
    <section className="card hero-card" aria-labelledby="exec-h" data-testid="exec-summary">
      <p className="section-title" id="exec-h">Executive summary</p>
      {s ? <p className="lead">{s.text}</p> : <p className="lead muted">No executive summary was produced for this run.</p>}
      <NarrativeStatus r={r} />
      {s && <Evidence factIds={s.fact_ids} />}
    </section>
  );
}

// ---------- filter + sort ----------
type SortMode = "priority" | "spend";
const RULE_ORDER = ["R1", "R2", "R3", "R4", "R6", "R5"];

function ActionBar({ cards, filter, setFilter, sort, setSort, shown }: {
  cards: RecommendationCard[]; filter: string; setFilter: (f: string) => void; sort: SortMode; setSort: (s: SortMode) => void; shown: number;
}) {
  const counts = new Map<string, number>();
  cards.forEach((c) => counts.set(c.rule_id, (counts.get(c.rule_id) ?? 0) + 1));
  const types = RULE_ORDER.filter((r) => counts.has(r));
  return (
    <div className="action-bar">
      <div className="chips" role="group" aria-label="Filter by action type">
        <button type="button" className={`filter-pill ${filter === "" ? "on" : ""}`} aria-pressed={filter === ""} onClick={() => setFilter("")}>
          All <span className="fp-n">{cards.length}</span>
        </button>
        {types.map((rule) => (
          <button key={rule} type="button" className={`filter-pill pill-${rule} ${filter === rule ? "on" : ""}`} aria-pressed={filter === rule} onClick={() => setFilter(filter === rule ? "" : rule)}>
            <span aria-hidden="true">{RULE_ICON[rule]}</span> {RULE_NAMES[rule]} <span className="fp-n">{counts.get(rule)}</span>
          </button>
        ))}
      </div>
      <div className="ab-right">
        <span className="muted small" role="status">{filter ? `Showing ${shown} of ${cards.length}` : ""}</span>
        <label className="field inline">
          <span>Sort by</span>
          <select value={sort} onChange={(e) => setSort(e.target.value as SortMode)}>
            <option value="priority">Priority</option>
            <option value="spend">Annual spend at stake</option>
          </select>
        </label>
      </div>
    </div>
  );
}

// ---------- shortlist ----------
function RoiRange({ r, lo, hi }: { r: ShortlistRow; lo: number; hi: number }) {
  const span = hi - lo || 1;
  const pos = (v: number) => `${Math.max(0, Math.min(100, ((v - lo) / span) * 100))}%`;
  const left = pos(r.roi_min.value ?? 0);
  const width = `${Math.max(1.5, (((r.roi_max.value ?? 0) - (r.roi_min.value ?? 0)) / span) * 100)}%`;
  return (
    <div className="roi-range">
      <span className="rr-min"><Num metric={r.roi_min} /></span>
      <span className="roi-track" aria-hidden="true">
        <span className="roi-zero" style={{ left: pos(0) }} />
        <span className="roi-fill" style={{ left, width }} />
        <span className="roi-avg" style={{ left: pos(r.avg_roi.value ?? 0) }} />
      </span>
      <span><Num metric={r.roi_max} /></span>
    </div>
  );
}

function Shortlist({ rows, names }: { rows: ShortlistRow[]; names: Map<string, string> }) {
  const lo = Math.min(0, ...rows.map((r) => r.roi_min.value ?? 0));
  const hi = Math.max(0, ...rows.map((r) => r.roi_max.value ?? 0));
  return (
    <div className="table-wrap">
      <table className="table table-zebra short-table" data-testid="shortlist">
        <thead>
          <tr>
            <th scope="col" className="r" style={{ width: 48 }}>#</th>
            <th scope="col">SKU and product</th>
            <th scope="col">Retailer</th>
            <th scope="col">Tactic</th>
            <th scope="col">Depth band</th>
            <th scope="col" className="r">Events</th>
            <th scope="col" className="r">Average ROI</th>
            <th scope="col">ROI range (min to max)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.rank}>
              <td className="r"><strong>{r.rank}</strong></td>
              <th scope="row">
                {r.sku}
                {names.get(r.sku) && <div className="muted small" style={{ fontWeight: 400 }}>{names.get(r.sku)}</div>}
              </th>
              <td>{r.retailer}</td>
              <td>{r.tactic}</td>
              <td>{r.depth_band}</td>
              <td className="r"><FactNum factId={shortlistEventsFact(r.rank)} label="Events in combination" value={r.n_events} unit="count" /></td>
              <td className={`r avg-roi ${(r.avg_roi.value ?? 0) < 0 ? "roi-neg" : "roi-pos"}`}><Num metric={r.avg_roi} /></td>
              <td className="cell-bar"><RoiRange r={r} lo={lo} hi={hi} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function CardsSection({ r }: { r: RecommendationsOut }) {
  const [filter, setFilter] = useState("");
  const [sort, setSort] = useState<SortMode>("priority");
  const shown = useMemo(() => {
    const list = r.cards.filter((c) => !filter || c.rule_id === filter);
    if (sort === "priority") return [...list].sort((a, b) => a.rank - b.rank);
    return [...list].sort((a, b) => (keyFigure(b)?.value ?? -1) - (keyFigure(a)?.value ?? -1));
  }, [r.cards, filter, sort]);
  return (
    <section aria-labelledby="cards-h" className="stack">
      <div className="card-head" style={{ marginBottom: 0 }}>
        <h2 id="cards-h" style={{ margin: 0 }}>Actions, ranked by priority</h2>
      </div>
      {r.cards.length === 0 ? (
        <EmptyState title="No rule fired">None of the rules R1 to R6 found a candidate in this run.</EmptyState>
      ) : (
        <>
          <ActionBar cards={r.cards} filter={filter} setFilter={setFilter} sort={sort} setSort={setSort} shown={shown.length} />
          <div className="rec-grid">
            {shown.map((c) => (
              <Card key={`${c.rank}-${c.rule_id}`} c={c} />
            ))}
          </div>
        </>
      )}
    </section>
  );
}

export function RecommendationsScreen({ runId }: { runId: string }) {
  const state = useAsync(() => api.getRecommendations(runId), [runId]);
  // product names for the shortlist come from the scorecard; if that call fails the table simply shows SKUs
  const scorecard = useAsync(() => api.getScorecard(runId), [runId]);
  const names = useMemo(() => new Map((scorecard.data?.rows ?? []).map((row) => [row.sku, row.product_name])), [scorecard.data]);
  return (
    <div className="stack">
      <PageHead title="Recommendations" sub="What to do next, in priority order. The rules choose each action; the language model only explains it." />
      <AsyncBoundary
        state={state}
        errorTitle="Could not load recommendations"
        skeleton={<><Skeleton rows={3} height={20} /><SkeletonCards n={4} /></>}
        isEmpty={(d) => d.cards.length === 0 && d.shortlist.length === 0 && !d.executive_summary}
        empty={
          <EmptyState title="No recommendations for this run" action={<Link to={paths.runs()} className="btn">Back to past runs</Link>}>
            No rule fired, or the run produced no events. Rules decide the actions (stop, scale, change tactic, reduce depth, cannibalization, re-time); the language model only explains them.
          </EmptyState>
        }
      >
        {(r) => (
          <>
            <HeroSummary r={r} />
            <CardsSection r={r} />
            <section className="card flush" aria-labelledby="short-h">
              <div style={{ padding: "20px 22px 4px" }}>
                <h2 id="short-h">Next-quarter shortlist</h2>
                <p className="muted">Top SKU x retailer x tactic x depth combinations by average ROI, with at least 2 events behind each. The dark tick marks the average; the dashed line is break-even (0%).</p>
              </div>
              {r.shortlist.length === 0 ? (
                <div style={{ padding: 20 }}>
                  <EmptyState title="No shortlist yet">No combination has at least 2 events with a positive track record.</EmptyState>
                </div>
              ) : (
                <Shortlist rows={r.shortlist} names={names} />
              )}
            </section>
          </>
        )}
      </AsyncBoundary>
    </div>
  );
}
