// A plain-English banner at the top of the Scorecard: what happened, the best promotion, the one that needs attention.
import { VerdictChip } from "../../components/Badges";
import { fmtPct, fmtRoi } from "../../lib/format";
import type { ResultsEvent, ScorecardResults } from "../../types";

function Pick({ tone, label, e }: { tone: "good" | "bad"; label: string; e: ResultsEvent }) {
  return (
    <div className={`kf-pick kf-${tone}`}>
      <span className="kf-label">{label}</span>
      <strong>{e.sku_name ?? e.sku} &middot; {e.tactic}</strong>
      <span className="muted small">
        lift {e.lift_pct == null ? "n/a" : fmtPct(e.lift_pct)} &middot; ROI {fmtRoi(e.roi)} <VerdictChip verdict={e.verdict} />
      </span>
    </div>
  );
}

export function KeyFinding({ r, ranked }: { r: ScorecardResults; ranked: ResultsEvent[] }) {
  const rated = ranked.filter((e) => e.roi != null);
  const best = rated[0];
  const worst = rated.length > 1 ? rated[rated.length - 1] : undefined;
  const n = r.summary.n_events;
  return (
    <section className="card key-finding screen-only" data-testid="key-finding" aria-label="Key finding">
      <p className="kf-head">
        {r.readout?.headline?.text ?? `${n} promotions analysed.`}
      </p>
      <div className="kf-picks">
        {best && <Pick tone="good" label="Best promotion" e={best} />}
        {worst && worst.roi != null && worst.roi < 0 && <Pick tone="bad" label="Needs attention" e={worst} />}
      </div>
    </section>
  );
}
