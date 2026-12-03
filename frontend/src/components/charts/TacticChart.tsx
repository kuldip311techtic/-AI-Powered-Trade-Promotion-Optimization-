import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatValue } from "../../lib/format";
import type { TacticCell } from "../../types";
import { useMath } from "../MathPanel";

const BAND_ORDER = ["<=15%", "16-25%", ">25%"];
const TACTIC_ORDER = ["TPR", "Feature", "Display", "Feature+Display", "BOGO", "Other"];
const SHORT: Record<string, string> = { "Feature+Display": "Feat+Disp" };
const bandVar = (i: number) => `var(--band-${Math.min(i, 2) + 1})`;

interface Row {
  tactic: string;
  short: string;
  [band: string]: unknown;
}

function Tip({ active, payload, label }: { active?: boolean; payload?: { dataKey?: string; payload?: Row }[]; label?: string }) {
  if (!active || !payload?.length) return null;
  const row = payload[0].payload as Row;
  const cells = (row.cells as Record<string, TacticCell | undefined>) ?? {};
  return (
    <div className="chart-tip">
      <strong>{label}</strong>
      {BAND_ORDER.map((b) => {
        const c = cells[b];
        if (!c) return null;
        return (
          <div key={b}>
            {b}: {formatValue(c.avg_roi.value, "ratio")} ROI, {c.n_events} event{c.n_events === 1 ? "" : "s"}
            {c.low_evidence ? " (low evidence)" : ""}
          </div>
        );
      })}
      <div className="muted small">Click a bar for the ROI math. Event counts: open the table view below.</div>
    </div>
  );
}

function Panel({ sub, cells, domain, ticks, idx }: { sub: string; cells: TacticCell[]; domain: [number, number]; ticks: number[]; idx: number }) {
  const { open } = useMath();
  const tactics = TACTIC_ORDER.filter((t) => cells.some((c) => c.tactic === t));
  const bands = [...new Set([...BAND_ORDER, ...cells.map((c) => c.depth_band)])].filter((b) => cells.some((c) => c.depth_band === b));
  const rows: Row[] = tactics.map((t) => {
    const row: Row = { tactic: t, short: SHORT[t] ?? t };
    const byBand: Record<string, TacticCell> = {};
    cells.filter((c) => c.tactic === t).forEach((c) => {
      row[c.depth_band] = c.avg_roi.value ?? 0;
      byBand[c.depth_band] = c;
    });
    row.cells = byBand;
    return row;
  });
  return (
    <figure className="chart-card" aria-label={`ROI by tactic and depth band for ${sub}`}>
      <figcaption>{sub}</figcaption>
      <div className="chart-box" style={{ height: 250 }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} margin={{ top: 8, right: 8, bottom: 4, left: 0 }} barCategoryGap="22%" barGap={2}>
            <defs>
              {bands.map((b, bi) => (
                <pattern key={b} id={`hatch-${idx}-${bi}`} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                  <rect width="6" height="6" fill="var(--surface)" />
                  <line x1="0" y1="0" x2="0" y2="6" stroke={bandVar(bi)} strokeWidth="2.5" />
                </pattern>
              ))}
            </defs>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis dataKey="short" tick={{ fill: "var(--text-2)", fontSize: 11 }} tickLine={false} axisLine={{ stroke: "var(--axis)" }} interval={0} />
            <YAxis domain={domain} ticks={ticks} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} tick={{ fill: "var(--text-2)", fontSize: 11 }} tickLine={false} axisLine={false} width={44} />
            <Tooltip content={<Tip />} cursor={{ fill: "var(--hover)" }} />
            <ReferenceLine y={0} stroke="var(--axis)" />
            <ReferenceLine y={0.5} stroke="var(--text-2)" strokeDasharray="4 3" />
            {bands.map((b, bi) => (
              <Bar
                key={b}
                dataKey={b}
                name={b}
                radius={[3, 3, 0, 0]}
                cursor="pointer"
                onClick={(d: { payload?: Row }) => {
                  const c = (d.payload?.cells as Record<string, TacticCell> | undefined)?.[b];
                  if (c) open(c.avg_roi.fact_id);
                }}
                isAnimationActive={false}
              >
                {rows.map((r) => {
                  const c = (r.cells as Record<string, TacticCell | undefined>)[b];
                  return (
                    <Cell
                      key={r.tactic}
                      fill={c?.low_evidence ? `url(#hatch-${idx}-${bi})` : bandVar(bi)}
                      stroke={bandVar(bi)}
                      strokeWidth={c?.low_evidence ? 1.5 : 0}
                      strokeDasharray={c?.low_evidence ? "3 2" : undefined}
                    />
                  );
                })}
              </Bar>
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}

/** ROI by tactic x depth band, one small chart per subcategory (shared y-axis). Low-evidence cells are hatched. */
export function TacticChart({ cells }: { cells: TacticCell[] }) {
  const subs = [...new Set(cells.map((c) => c.subcategory))].sort();
  const vals = cells.map((c) => c.avg_roi.value ?? 0);
  const STEP = 0.25;
  const lo = Math.floor(Math.min(-0.01, ...vals) / STEP) * STEP;
  const hi = Math.ceil(Math.max(0.51, ...vals) / STEP) * STEP;
  const domain: [number, number] = [lo, hi];
  const ticks: number[] = [];
  for (let t = lo; t <= hi + 1e-9; t += STEP) ticks.push(Math.round(t * 100) / 100);
  const bands = BAND_ORDER.filter((b) => cells.some((c) => c.depth_band === b));
  return (
    <div>
      <ul className="legend" aria-label="Chart legend">
        {bands.map((b, i) => (
          <li key={b}>
            <span className="swatch" style={{ background: bandVar(i) }} aria-hidden="true" /> Depth {b}
          </li>
        ))}
        <li>
          <span className="swatch-line swatch-dashed" aria-hidden="true" /> 50% = "Strong" threshold
        </li>
        <li>
          <span className="swatch swatch-hatch" aria-hidden="true" /> Hatched = low evidence (fewer than 2 events)
        </li>
      </ul>
      <div className="chart-grid">
        {subs.map((s, i) => (
          <Panel key={s} sub={s} cells={cells.filter((c) => c.subcategory === s)} domain={domain} ticks={ticks} idx={i} />
        ))}
      </div>
      <p className="muted small">Average ROI per cell. Bars above the dashed line clear the 50% "Strong" bar; the solid line is break-even (0%).</p>
    </div>
  );
}
