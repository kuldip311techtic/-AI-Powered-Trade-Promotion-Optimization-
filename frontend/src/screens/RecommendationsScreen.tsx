import { api } from "../api";
import { ActionChip, ConfidenceBadge, GroundingBadge, RuleChip, SourceBadge } from "../components/Badges";
import { FactChip, FactNum, Num } from "../components/MathPanel";
import { shortlistEventsFact } from "../lib/factIds";
import { AsyncBoundary, EmptyState, Skeleton } from "../components/States";
import { Link, paths } from "../lib/router";
import { useAsync } from "../lib/useAsync";
import type { RecommendationCard, ShortlistRow } from "../types";
import { ExecSummaryCard } from "./OverviewScreen";

function Card({ c }: { c: RecommendationCard }) {
  const low = c.confidence === "Low";
  return (
    <article className={`rec-card ${low ? "rec-low" : ""}`} aria-labelledby={`rec-${c.rank}`} data-testid="rec-card" data-rule={c.rule_id} data-confidence={c.confidence}>
      <header>
        <div className="row between wrap">
          <div className="row gap-s wrap">
            <span className="rank">#{c.rank}</span>
            <RuleChip rule={c.rule_id} />
            <ActionChip rule={c.rule_id} />
          </div>
          <div className="row gap-s wrap">
            <ConfidenceBadge confidence={c.confidence} />
            <SourceBadge source={c.source} />
            <GroundingBadge ok={c.grounding_ok} />
          </div>
        </div>
        <h3 id={`rec-${c.rank}`}>{c.title}</h3>
        <p className="action-line"><span className="muted">Action:</span> <strong>{c.action}</strong></p>
      </header>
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
      <footer>
        <span className="muted small">Evidence (click for the math): </span>
        <span className="chips">
          {c.fact_ids.map((f) => (
            <FactChip key={f} factId={f} />
          ))}
        </span>
      </footer>
    </article>
  );
}

function Shortlist({ rows }: { rows: ShortlistRow[] }) {
  return (
    <div className="table-wrap">
      <table className="table" data-testid="shortlist">
        <thead>
          <tr>
            <th scope="col" className="r">#</th>
            <th scope="col">SKU</th>
            <th scope="col">Retailer</th>
            <th scope="col">Tactic</th>
            <th scope="col">Depth band</th>
            <th scope="col" className="r">Events</th>
            <th scope="col" className="r">Average ROI</th>
            <th scope="col" className="r">ROI range (min to max)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.rank}>
              <td className="r">{r.rank}</td>
              <th scope="row">{r.sku}</th>
              <td>{r.retailer}</td>
              <td>{r.tactic}</td>
              <td>{r.depth_band}</td>
              <td className="r"><FactNum factId={shortlistEventsFact(r.rank)} label="Events in combination" value={r.n_events} unit="count" /></td>
              <td className="r"><Num metric={r.avg_roi} /></td>
              <td className="r">
                <Num metric={r.roi_min} /> <span className="muted">to</span> <Num metric={r.roi_max} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function RecommendationsScreen({ runId }: { runId: string }) {
  const state = useAsync(() => api.getRecommendations(runId), [runId]);
  return (
    <div className="stack">
      <h1>Recommendations</h1>
      <AsyncBoundary
        state={state}
        errorTitle="Could not load recommendations"
        skeleton={<><Skeleton rows={3} /><Skeleton rows={6} height={20} /></>}
        isEmpty={(d) => d.cards.length === 0 && d.shortlist.length === 0 && !d.executive_summary}
        empty={
          <EmptyState title="No recommendations for this run" action={<Link to={paths.runs()} className="btn">Back to past runs</Link>}>
            No rule fired, or the run produced no events. Rules decide the actions (stop, scale, change tactic, reduce depth, cannibalization, re-time); the language model only explains them.
          </EmptyState>
        }
      >
        {(r) => (
          <>
            <p className="muted run-line" data-testid="mode-line">
              Narrative mode: <strong>{r.mode === "template" ? "template (no language model)" : "AI-written, checked against the facts"}</strong> &middot; <GroundingBadge ok={r.grounding_ok} />
            </p>
            {r.executive_summary && <ExecSummaryCard summary={r.executive_summary} />}
            <section aria-labelledby="cards-h" className="stack">
              <h2 id="cards-h">Actions, ranked by priority ({r.cards.length})</h2>
              {r.cards.length === 0 ? (
                <EmptyState title="No rule fired">None of the rules R1 to R6 found a candidate in this run.</EmptyState>
              ) : (
                <div className="rec-grid">
                  {r.cards.map((c) => (
                    <Card key={`${c.rank}-${c.rule_id}`} c={c} />
                  ))}
                </div>
              )}
            </section>
            <section className="card" aria-labelledby="short-h">
              <h2 id="short-h">Next-quarter shortlist</h2>
              <p className="muted">Top SKU x retailer x tactic x depth combinations by average ROI, with at least 2 events behind each.</p>
              {r.shortlist.length === 0 ? (
                <EmptyState title="No shortlist yet">No combination has at least 2 events with a positive track record.</EmptyState>
              ) : (
                <Shortlist rows={r.shortlist} />
              )}
            </section>
          </>
        )}
      </AsyncBoundary>
    </div>
  );
}
