import { CartesianGrid, Line, LineChart, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmtInt, fmtShortDate } from "../../lib/format";
import type { WeeklyPoint } from "../../types";

interface Pt extends WeeklyPoint {
  i: number;
}

function runs(points: Pt[], phase: string): { x1: number; x2: number }[] {
  const out: { x1: number; x2: number }[] = [];
  points.forEach((p) => {
    if (p.phase !== phase) return;
    const last = out[out.length - 1];
    if (last && last.x2 === p.i - 1) last.x2 = p.i;
    else out.push({ x1: p.i, x2: p.i });
  });
  return out;
}

const PHASE_LABEL: Record<string, string> = { promo: "promo week", post_promo: "post-promo week", clean: "clean week" };

function Tip({ active, payload }: { active?: boolean; payload?: { payload: Pt }[] }) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload;
  return (
    <div className="chart-tip">
      <strong>Week ending {fmtShortDate(p.week_ending)}</strong>
      <div>Actual: {fmtInt(p.actual_units)} units</div>
      <div>Baseline: {fmtInt(p.baseline_units)} units</div>
      <div className="muted small">{PHASE_LABEL[p.phase] ?? p.phase}</div>
    </div>
  );
}

/**
 * Actual vs baseline by week; promo weeks and post-promo weeks shaded with ReferenceArea.
 * `height` (default 300) sets the plot height. `width` fixes the plot width in px (used by the print sheet, where a
 * responsive container cannot measure itself); without it the chart fills its parent. `tableView` adds the same numbers
 * as a table under the chart (for screen readers and for anyone who wants the figures).
 */
export function WeeklyChart({ weekly, height = 300, width, tableView = false, compact = false }: {
  weekly: WeeklyPoint[]; height?: number; width?: number; tableView?: boolean; compact?: boolean;
}) {
  const pts: Pt[] = weekly.map((w, i) => ({ ...w, i }));
  const promo = runs(pts, "promo");
  const post = runs(pts, "post_promo");
  const tick = { fill: "var(--text-2)", fontSize: compact ? 9 : 11 };
  const plot = (
    <LineChart data={pts} width={width} height={width ? height : undefined} margin={{ top: 12, right: 16, bottom: 4, left: 0 }}>
      <CartesianGrid vertical={false} stroke="var(--grid)" />
      <XAxis
        type="number"
        dataKey="i"
        domain={[-0.5, pts.length - 0.5]}
        ticks={pts.map((p) => p.i)}
        tickFormatter={(i: number) => (pts[i] ? fmtShortDate(pts[i].week_ending) : "")}
        tick={tick}
        tickLine={false}
        axisLine={{ stroke: "var(--axis)" }}
        interval="preserveStartEnd"
        minTickGap={compact ? 22 : 14}
        label={{ value: "Week ending", position: "insideBottom", offset: compact ? -2 : -4, fill: "var(--text-2)", fontSize: compact ? 9 : 11 }}
        height={compact ? 30 : 38}
      />
      <YAxis
        tick={tick} tickLine={false} axisLine={false} width={compact ? 50 : 56} tickFormatter={fmtInt} domain={[0, "auto"]}
        label={{ value: "Units per week", angle: -90, position: "insideLeft", offset: compact ? 6 : 4, fill: "var(--text-2)", fontSize: compact ? 9 : 11, style: { textAnchor: "middle" } }}
      />
      {promo.map((r, k) => (
        <ReferenceArea key={`p${k}`} x1={r.x1 - 0.5} x2={r.x2 + 0.5} fill="var(--shade-promo)" fillOpacity={1} stroke="none" ifOverflow="visible" label={compact || r.x2 - r.x1 < 1 ? undefined : { value: "Promo", position: "insideTop", fill: "var(--text-2)", fontSize: 11 }} />
      ))}
      {post.map((r, k) => (
        <ReferenceArea key={`d${k}`} x1={r.x1 - 0.5} x2={r.x2 + 0.5} fill="var(--shade-post)" fillOpacity={1} stroke="none" ifOverflow="visible" label={compact || r.x2 - r.x1 < 1 ? undefined : { value: "Post-promo", position: "insideTop", fill: "var(--text-2)", fontSize: 11 }} />
      ))}
      <Tooltip content={<Tip />} />
      <Line type="linear" dataKey="baseline_units" name="Baseline" stroke="var(--text-2)" strokeWidth={2} strokeDasharray="6 4" dot={false} isAnimationActive={false} />
      <Line type="linear" dataKey="actual_units" name="Actual" stroke="var(--s1)" strokeWidth={2} dot={{ r: compact ? 3 : 4, fill: "var(--s1)", stroke: "var(--surface)", strokeWidth: 2 }} activeDot={{ r: 5 }} isAnimationActive={false} />
    </LineChart>
  );
  return (
    <div>
      <ul className="legend" aria-label="Chart legend">
        <li>
          <span className="swatch-line" style={{ background: "var(--s1)" }} aria-hidden="true" /> Actual units
        </li>
        <li>
          <span className="swatch-line swatch-dashed" aria-hidden="true" /> Baseline (what would have sold)
        </li>
        <li>
          <span className="swatch" style={{ background: "var(--shade-promo)" }} aria-hidden="true" /> Promo weeks
        </li>
        <li>
          <span className="swatch" style={{ background: "var(--shade-post)" }} aria-hidden="true" /> Post-promo weeks
        </li>
      </ul>
      {width ? (
        <div className="chart-box" style={{ height, width }}>{plot}</div>
      ) : (
        <div className="chart-box" style={{ height }}>
          <ResponsiveContainer width="100%" height="100%">{plot}</ResponsiveContainer>
        </div>
      )}
      {tableView && (
        <details className="table-view">
          <summary>View the weekly numbers as a table</summary>
          <div className="table-wrap">
            <table className="table table-dense">
              <caption className="sr-only">Actual and baseline units by week</caption>
              <thead>
                <tr><th scope="col">Week ending</th><th scope="col" className="r">Actual units</th><th scope="col" className="r">Baseline units</th><th scope="col">Period</th></tr>
              </thead>
              <tbody>
                {pts.map((p) => (
                  <tr key={p.week_ending}>
                    <th scope="row">{fmtShortDate(p.week_ending)}</th>
                    <td className="r">{fmtInt(p.actual_units)}</td>
                    <td className="r">{fmtInt(p.baseline_units)}</td>
                    <td>{PHASE_LABEL[p.phase] ?? p.phase}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </div>
  );
}
