// Scorecard mode: the Recommendations route becomes the "Readout" - the AI readout from results.json (headline, takeaways,
// "Try next", caveats) with the three cuts (promo type, depth band, SKU) as tables. No R1-R6 cards, no shortlist, no forecasts.
import { api } from "../api";
import { AsyncBoundary, EmptyState, PageHead, Skeleton } from "../components/States";
import { fmtInt, fmtPctOrNA, fmtRoi } from "../lib/format";
import { Link, paths } from "../lib/router";
import { roiMissingReason } from "../lib/useResults";
import { useAsync } from "../lib/useAsync";
import type { CutRow, Readout, ScorecardResults } from "../types";

/** Where the text came from, and whether it was checked against the results. Shared with the Overview. */
export function ReadoutBadges({ readout }: { readout: Readout }) {
  const template = readout.source === "template";
  return (
    <div className="row gap-s wrap" data-testid="readout-badges">
      {template ? (
        <span className="chip src-template" title="Text produced from a fixed template, not by the language model">Template wording</span>
      ) : (
        <span className="chip src-llm" title="Written by the language model from the calculated results">Written by the language model</span>
      )}
      {readout.grounding_ok ? (
        <span className="chip ground-ok" title="Every number and name in this text matches the calculated results">
          <span aria-hidden="true">&#10003;</span> Checked against the results
        </span>
      ) : (
        <span className="chip ground-bad" title="The checker found text that does not match the calculated results">
          <span aria-hidden="true">&#9888;</span> Check against the results failed
        </span>
      )}
    </div>
  );
}

function RoiInfo({ results }: { results: ScorecardResults }) {
  if (results.summary.ranking_basis === "roi") return null;
  return (
    <p className="status-line status-plain" role="note" data-testid="roi-info">
      <span className="sl-icon" aria-hidden="true">i</span>
      <span>ROI is not shown: this data has no margin per unit (needs margin data), so groups are ranked by extra units and lift.</span>
    </p>
  );
}

const KEY_LABEL = { tactic: "Promo type", depth_band: "Depth band", sku: "SKU" } as const;
type CutKey = keyof typeof KEY_LABEL;

function CutTable({ title, sub, keyField, rows, naReason, testId }: {
  title: string; sub: string; keyField: CutKey; rows: CutRow[]; naReason: string; testId: string;
}) {
  return (
    <section className="card flush" aria-label={title} data-testid={testId}>
      <div style={{ padding: "20px 22px 4px" }}>
        <h2>{title}</h2>
        <p className="muted">{sub}</p>
      </div>
      {rows.length === 0 ? (
        <div style={{ padding: 20 }}>
          <EmptyState title="Nothing to compare">No events fell into this grouping.</EmptyState>
        </div>
      ) : (
        <div className="table-wrap">
          <table className="table table-zebra">
            <thead>
              <tr>
                <th scope="col" className="r" style={{ width: 56 }}>Rank</th>
                <th scope="col">{KEY_LABEL[keyField]}</th>
                <th scope="col" className="r">Events</th>
                <th scope="col" className="r" title="Lift = extra units sold compared with normal sales">Average lift</th>
                <th scope="col" className="r" title="Units sold above what normal sales would have been">Extra units (total)</th>
                <th scope="col" className="r">Extra units per event</th>
                <th scope="col" className="r" title="Return on trade spend: profit earned per dollar of promotion cost">Average ROI</th>
                <th scope="col">Evidence</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const key = String(r[keyField] ?? "");
                return (
                  <tr key={key} className={r.low_evidence ? "row-muted" : ""}>
                    <td className="r"><strong>{r.rank}</strong></td>
                    <th scope="row">{key}</th>
                    <td className="r">{fmtInt(r.n_events)}</td>
                    <td className="r">{fmtPctOrNA(r.avg_lift_pct)}</td>
                    <td className="r">{fmtInt(r.total_incremental_units)}</td>
                    <td className="r">{fmtInt(r.avg_incremental_units)}</td>
                    <td className="r">
                      {r.avg_roi == null ? <span className="na" title={naReason}>n/a</span> : fmtRoi(r.avg_roi)}
                    </td>
                    <td>
                      {r.low_evidence ? (
                        <span className="chip low-ev" title="Fewer than 2 events: treat as a hint, not a result">Low evidence</span>
                      ) : "OK"}
                      {!!r.limited_baseline_events && (
                        <span className="muted small" title="Events in this group with fewer clean weeks than the baseline needs"> {r.limited_baseline_events} with limited baseline</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Body({ r }: { r: ScorecardResults }) {
  const ro = r.readout;
  const naReason = roiMissingReason(r);
  const caveats = ro && ro.caveats.length > 0 ? ro.caveats.map((c) => c.text) : r.caveats.map((c) => c.text);
  return (
    <>
      {ro ? (
        <section className="card hero-card" aria-labelledby="ro-h" data-testid="readout-headline">
          <div className="card-head">
            <p className="section-title" id="ro-h">Headline</p>
            <ReadoutBadges readout={ro} />
          </div>
          <p className="lead">{ro.headline.text}</p>
        </section>
      ) : (
        <EmptyState title="No readout for this run">The readout step produced no text. The tables below still show the results.</EmptyState>
      )}

      {ro && ro.takeaways.length > 0 && (
        <section className="card" aria-labelledby="take-h" data-testid="readout-takeaways">
          <h2 id="take-h">Key takeaways</h2>
          <ul className="readout-list">
            {ro.takeaways.map((t, i) => <li key={i}>{t.text}</li>)}
          </ul>
        </section>
      )}

      {ro && ro.try_next.length > 0 && (
        <section className="card" aria-labelledby="try-h" data-testid="readout-try-next">
          <h2 id="try-h">Try next</h2>
          <ol className="readout-list">
            {ro.try_next.map((t, i) => <li key={i}>{t.text}</li>)}
          </ol>
        </section>
      )}

      {caveats.length > 0 && (
        <section aria-labelledby="cav-h" className="stack" data-testid="readout-caveats">
          <h2 id="cav-h" style={{ margin: 0 }}>Caveats</h2>
          {caveats.map((c, i) => (
            <div key={i} className="caveat caveat-low" role="note" data-testid="readout-caveat">{c}</div>
          ))}
        </section>
      )}

      <section className="stack" aria-labelledby="cuts-h">
        <div>
          <h2 id="cuts-h" style={{ margin: 0 }}>How the groups compare</h2>
          <p className="muted" style={{ margin: "4px 0 0" }}>
            Lift means extra units sold compared with normal sales (what the item would have sold without the promotion). Extra units are those additional sales.
            Groups with fewer than 2 events are marked Low evidence.
          </p>
        </div>
        <RoiInfo results={r} />
        <CutTable title="By promo type" sub="Each promotion type, best first." keyField="tactic" rows={r.cuts.by_tactic} naReason={naReason} testId="cut-tactic" />
        <CutTable title="By depth band" sub="How deep the discount was, from shallow to deep." keyField="depth_band" rows={r.cuts.by_depth_band} naReason={naReason} testId="cut-depth" />
        <CutTable title="By SKU" sub="Each product, best first." keyField="sku" rows={r.cuts.by_sku} naReason={naReason} testId="cut-sku" />
      </section>
    </>
  );
}

export function ReadoutScreen({ runId }: { runId: string }) {
  const state = useAsync(() => api.results(runId), [runId]);
  return (
    <div className="stack">
      <PageHead title="Readout" sub="What worked and what to try next, in plain English. The numbers come from the analysis; the text only explains them." />
      <AsyncBoundary
        state={state}
        errorTitle="Could not load the readout"
        skeleton={<><Skeleton rows={3} height={20} /><Skeleton rows={6} height={22} /></>}
        isEmpty={(d) => d.events.length === 0}
        empty={
          <EmptyState title="No readout for this run" action={<Link to={paths.upload()} className="btn">Go to Upload</Link>}>
            The run produced no promotion events, so there is nothing to summarise. Check the validation report, then run the analysis again.
          </EmptyState>
        }
      >
        {(r) => <Body r={r} />}
      </AsyncBoundary>
    </div>
  );
}
