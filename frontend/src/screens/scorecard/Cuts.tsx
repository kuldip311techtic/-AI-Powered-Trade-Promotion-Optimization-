// Section 5: the three cuts (promo type, depth band, SKU) as small tables.
import { MathNumber } from "../../components/MathNumber";
import { EmptyState } from "../../components/States";
import { fmtInt, fmtPct, fmtRoi, fmtUsd } from "../../lib/format";
import { CUT_LABEL, cutKeyValue, factOf, lowEvidenceThreshold, runRoiReason, type CutKey } from "../../lib/scorecardModel";
import type { CutRow, ScorecardResults } from "../../types";

function CutTable({ title, keyField, rows, threshold, naReason, testId }: {
  title: string; keyField: CutKey; rows: CutRow[]; threshold: number; naReason: string; testId: string;
}) {
  return (
    <section className={`card flush cut cut-${keyField}`} aria-label={title} data-testid={testId}>
      <h3 className="cut-title">{title}</h3>
      {rows.length === 0 ? (
        <div style={{ padding: "0 16px 16px" }}><EmptyState title="Nothing to compare">No events fell into this grouping.</EmptyState></div>
      ) : (
        <div className="table-wrap">
          <table className="table table-dense table-zebra cut-table">
            <caption className="sr-only">{title}</caption>
            <thead>
              <tr>
                <th scope="col">{CUT_LABEL[keyField]}</th>
                <th scope="col" className="r">Events</th>
                <th scope="col" className="r" title="Lift: extra units as a percentage of normal sales">Avg lift</th>
                <th scope="col" className="r" title="Units sold above normal sales">Extra units</th>
                <th scope="col" className="r" title="Return on trade spend">ROI</th>
                <th scope="col" className="r">Spend</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const key = cutKeyValue(r, keyField);
                const ids = r.fact_ids;
                const nm = `${key}`;
                return (
                  <tr key={key} className={r.low_evidence ? "row-muted" : ""}>
                    <th scope="row">
                      <span className="cut-rank muted" aria-label={`Rank ${r.rank}`}>{r.rank}.</span> {key}
                      {r.low_evidence && (
                        <span className="chip low-ev" title={`Fewer than ${threshold} events: treat as a hint, not a result`}>low evidence (&lt;{threshold} events)</span>
                      )}
                    </th>
                    <td className="r"><MathNumber factId={factOf(ids, "n_events")} value={r.n_events} text={fmtInt(r.n_events)} label={`events for ${nm}`} /></td>
                    <td className="r"><MathNumber factId={factOf(ids, "avg_lift_pct")} value={r.avg_lift_pct} text={r.avg_lift_pct == null ? "" : fmtPct(r.avg_lift_pct)} label={`average lift for ${nm}`} naReason="no normal sales to compare with" /></td>
                    <td className="r"><MathNumber factId={factOf(ids, "total_incremental_units")} value={r.total_incremental_units} text={fmtInt(r.total_incremental_units)} label={`extra units for ${nm}`} /></td>
                    <td className={`r ${r.avg_roi == null ? "" : r.avg_roi >= 0 ? "pos" : "neg"}`}><MathNumber factId={factOf(ids, "avg_roi")} value={r.avg_roi} text={fmtRoi(r.avg_roi)} label={`ROI for ${nm}`} na={naReason} naReason={naReason} /></td>
                    <td className="r"><MathNumber factId={factOf(ids, "total_spend")} value={r.total_spend} text={r.total_spend == null ? "" : fmtUsd(r.total_spend)} label={`trade spend for ${nm}`} na="n/a" naReason="needs spend data" /></td>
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

export function Cuts({ r }: { r: ScorecardResults }) {
  const threshold = lowEvidenceThreshold(r);
  const naReason = runRoiReason(r);
  return (
    <section className="stack-s screen-only" aria-labelledby="cuts-h" data-testid="cuts">
      <div>
        <h2 id="cuts-h" style={{ margin: 0 }}>How the groups compare</h2>
        <p className="muted small" style={{ margin: "4px 0 0" }}>
          The same promotions grouped three ways, best first. Lift is extra sales compared with normal sales. Groups with fewer than {threshold} events are marked low evidence.
        </p>
      </div>
      <div className="cuts-grid">
        <CutTable title="By promo type" keyField="tactic" rows={r.cuts.by_tactic} threshold={threshold} naReason={naReason} testId="cut-tactic" />
        <CutTable title="By depth band" keyField="depth_band" rows={r.cuts.by_depth_band} threshold={threshold} naReason={naReason} testId="cut-depth" />
        <CutTable title="By SKU" keyField="sku" rows={r.cuts.by_sku} threshold={threshold} naReason={naReason} testId="cut-sku" />
      </div>
    </section>
  );
}
