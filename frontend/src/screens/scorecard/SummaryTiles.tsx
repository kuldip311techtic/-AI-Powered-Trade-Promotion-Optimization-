// The headline row: promotions analysed, extra units, average lift, ROI (or "needs margin data"), trade spend + the verdict mix.
import { VerdictChip } from "../../components/Badges";
import { MathNumber } from "../../components/MathNumber";
import { fmtInt, fmtPct, fmtRoi, fmtUsd } from "../../lib/format";
import { factOf, runRoiReason, verdictLabels, verdictText } from "../../lib/scorecardModel";
import type { ScorecardResults } from "../../types";

export function SummaryTiles({ r }: { r: ScorecardResults }) {
  const S = r.summary;
  const ids = S.fact_ids;
  const roiReason = runRoiReason(r);
  const labels = verdictLabels(r);
  const counts = S.verdict_counts ?? {};
  return (
    <section className="stack-s" aria-label="Summary" data-testid="summary">
      <div className="tiles sc-tiles">
        <div className="tile" data-testid="tile-events">
          <div className="tile-label">Promotions analysed</div>
          <div className="tile-value">
            <MathNumber factId={factOf(ids, "n_events")} value={S.n_events} text={fmtInt(S.n_events)} label="promotions analysed" />
          </div>
          <p className="tile-note">
            across{" "}
            <MathNumber factId={factOf(ids, "n_skus")} value={S.n_skus} text={fmtInt(S.n_skus ?? 0)} label="SKUs" />{" "}
            SKU{S.n_skus === 1 ? "" : "s"}
          </p>
        </div>
        <div className="tile" data-testid="tile-units">
          <div className="tile-label"><abbr title="Units sold above what normal sales would have been without the promotion">Extra units</abbr></div>
          <div className="tile-value">
            <MathNumber factId={factOf(ids, "total_incremental_units")} value={S.total_incremental_units} text={fmtInt(S.total_incremental_units)} label="extra units" />
          </div>
          <p className="tile-note">sold above normal sales</p>
        </div>
        <div className="tile" data-testid="tile-lift">
          <div className="tile-label"><abbr title="Lift: extra units as a percentage of normal sales (what the item would have sold without the promotion)">Average lift</abbr></div>
          <div className="tile-value">
            <MathNumber factId={factOf(ids, "avg_lift_pct")} value={S.avg_lift_pct} text={S.avg_lift_pct == null ? "" : fmtPct(S.avg_lift_pct)} label="average lift" naReason="no baseline sales to compare with" />
          </div>
          <p className="tile-note">
            overall{" "}
            <MathNumber factId={factOf(ids, "overall_lift_pct")} value={S.overall_lift_pct} text={S.overall_lift_pct == null ? "" : fmtPct(S.overall_lift_pct)} label="overall lift" />
          </p>
        </div>
        <div className="tile" data-testid="tile-roi">
          <div className="tile-label"><abbr title="Return on trade spend: profit earned per dollar of promotion cost">ROI</abbr></div>
          <div className={`tile-value ${S.roi == null ? "sm" : ""}`}>
            <MathNumber factId={factOf(ids, "roi")} value={S.roi} text={fmtRoi(S.roi)} label="ROI" na={roiReason} naReason={roiReason} />
          </div>
          <p className="tile-note">{S.roi == null ? /margin/i.test(roiReason) ? "Your files have no unit margin. Add a Margins sheet (sku, unit_margin) to the workbook to see ROI." : "ROI needs spend and margin for each promotion" : `${S.roi >= 0 ? "profit" : "loss"} of ${fmtUsd(Math.abs(S.roi))} for every $1 of trade spend`}</p>
        </div>
        <div className="tile" data-testid="tile-spend">
          <div className="tile-label">Trade spend</div>
          <div className={`tile-value ${S.total_spend == null ? "sm" : ""}`}>
            <MathNumber factId={factOf(ids, "total_spend")} value={S.total_spend} text={S.total_spend == null ? "" : fmtUsd(S.total_spend)} label="trade spend" na="needs spend data" naReason="needs spend data" />
          </div>
          <p className="tile-note">promotion cost on record</p>
        </div>
      </div>
      <ul className="verdict-mix" aria-label="Results by verdict" data-testid="verdict-mix">
        {Object.entries(labels).map(([key, label]) => {
          const n = counts[label] ?? 0;
          return (
            <li key={key}>
              <VerdictChip verdict={label} label={verdictText(label)} />{" "}
              <MathNumber factId={`sum:verdict:${key}`} value={n} text={fmtInt(n)} label={`promotions rated ${verdictText(label)}`} />
            </li>
          );
        })}
      </ul>
    </section>
  );
}
