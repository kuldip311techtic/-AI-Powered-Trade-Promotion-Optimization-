// Section 6: the AI readout (headline, takeaways, try next, caveats). Cited facts are buttons that open the math.
import { useMath } from "../../components/MathPanel";
import { EmptyState } from "../../components/States";
import { ReadoutBadges } from "../ReadoutScreen";
import type { ReadoutItem, ScorecardResults } from "../../types";

/** "cut:tactic:TPR:avg_lift_pct" -> "avg lift pct" (the last part of the id, readable) */
const shortFact = (id: string): string => (id.split(":").pop() ?? id).replace(/_/g, " ");

function Cites({ ids }: { ids: string[] }) {
  const { open } = useMath();
  if (!ids.length) return null;
  return (
    <details className="cites">
      <summary title="Show which numbers this sentence is based on">show math ({ids.length})</summary>
      <span className="cites-list">
        {ids.map((id) => (
          <button key={id} type="button" className="fact-chip" onClick={() => open(id)} aria-haspopup="dialog" aria-label={`Show the math for ${shortFact(id)} (${id})`} title={`Show the math: ${id}`} data-fact-id={id}>
            <span aria-hidden="true">&#8721;</span> {shortFact(id)}
          </button>
        ))}
      </span>
    </details>
  );
}

const Item = ({ t }: { t: ReadoutItem }) => (
  <li>
    <span>{t.text}</span> <Cites ids={t.fact_ids} />
  </li>
);

export function ReadoutCard({ r }: { r: ScorecardResults }) {
  const ro = r.readout;
  if (!ro) {
    return (
      <section className="screen-only" data-testid="readout">
        <EmptyState title="No readout for this run">The readout step produced no text. The tables above still show the results.</EmptyState>
      </section>
    );
  }
  const caveats = ro.caveats.length > 0 ? ro.caveats : r.caveats.map((c) => ({ caveat_id: c.id, text: c.text, fact_ids: c.fact_ids }));
  return (
    <section className="card readout screen-only" aria-labelledby="ro-h" data-testid="readout">
      <div className="card-head">
        <h2 id="ro-h">The readout</h2>
        <ReadoutBadges readout={ro} />
      </div>
      <p className="lead" data-testid="readout-headline">{ro.headline.text} <Cites ids={ro.headline.fact_ids} /></p>
      <div className="readout-cols">
        {ro.takeaways.length > 0 && (
          <div data-testid="readout-takeaways">
            <h3>What stood out</h3>
            <ul className="readout-list">{ro.takeaways.map((t, i) => <Item key={i} t={t} />)}</ul>
          </div>
        )}
        {ro.try_next.length > 0 && (
          <div data-testid="readout-try-next">
            <h3>Try next</h3>
            <ol className="readout-list">{ro.try_next.map((t, i) => <Item key={i} t={t} />)}</ol>
          </div>
        )}
      </div>
      {caveats.length > 0 && (
        <div data-testid="readout-caveats">
          <h3>Caveats</h3>
          {caveats.map((c, i) => (
            <div key={i} className="caveat caveat-low" role="note" data-testid="readout-caveat">{c.text} <Cites ids={c.fact_ids} /></div>
          ))}
        </div>
      )}
    </section>
  );
}
