import { Bar, BarChart, CartesianGrid, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmtInt } from "../../lib/format";
import type { EventMetrics } from "../../types";
import { useMath } from "./../MathPanel";

type Kind = "total" | "up" | "down" | "final";
interface Step {
  name: string;
  kind: Kind;
  base: number;
  delta: number;
  label: string;
  factId: string;
  tip: string;
}

/** Scorecard mode leaves cannibalization out entirely: baseline + extra units - post-promo dip. */
function buildSteps(m: EventMetrics, scorecard: boolean): Step[] {
  const baseline = m.baseline_units.value ?? 0;
  const gross = m.gross_incremental_units.value ?? 0;
  const cann = scorecard ? 0 : m.cannibalized_units.value ?? 0;
  const dip = m.post_promo_dip_units.value ?? 0;
  const net = scorecard ? gross - dip : m.net_units.value ?? 0;
  let run = baseline;
  const steps: Step[] = [];
  steps.push({ name: "Baseline", kind: "total", base: 0, delta: baseline, label: fmtInt(baseline), factId: m.baseline_units.fact_id, tip: "Units expected without the promotion" });
  steps.push({ name: "Gross incremental", kind: "up", base: run, delta: gross, label: `+${fmtInt(gross)}`, factId: m.gross_incremental_units.fact_id, tip: "Extra units sold in promo weeks" });
  run += gross;
  if (!scorecard) {
    run -= cann;
    steps.push({ name: "Cannibalized", kind: "down", base: Math.max(run, 0), delta: cann, label: `-${fmtInt(cann)}`, factId: m.cannibalized_units.fact_id, tip: "Units taken from sister SKUs" });
  }
  run -= dip;
  steps.push({ name: "Post-promo dip", kind: "down", base: Math.max(run, 0), delta: dip, label: `-${fmtInt(dip)}`, factId: m.post_promo_dip_units.fact_id, tip: "Units lost after the promo ends" });
  // scorecard mode: the result has no fact of its own (the net-units fact includes cannibalization), so the bar is not clickable
  steps.push({ name: scorecard ? "Baseline + extra - dip" : "Baseline + net", kind: "final", base: 0, delta: Math.max(baseline + net, 0), label: fmtInt(baseline + net), factId: scorecard ? "" : m.net_units.fact_id, tip: `${scorecard ? "Extra units after the dip" : "Net incremental"} ${net >= 0 ? "+" : ""}${fmtInt(net)} units` });
  return steps;
}

const COLOR: Record<Kind, string> = { total: "var(--wf-total)", up: "var(--wf-up)", down: "var(--wf-down)", final: "var(--wf-final)" };

function Tip({ active, payload }: { active?: boolean; payload?: { payload: Step }[] }) {
  if (!active || !payload?.length) return null;
  const s = payload[0].payload;
  return (
    <div className="chart-tip">
      <strong>{s.name}</strong>
      <div>{s.label} units</div>
      <div className="muted small">{s.tip}</div>
      {s.factId && <div className="muted small">Click for the math</div>}
    </div>
  );
}

/** Waterfall built from stacked bars: an invisible base + a coloured delta. */
export function WaterfallChart({ metrics, scorecard = false }: { metrics: EventMetrics; scorecard?: boolean }) {
  const { open } = useMath();
  const steps = buildSteps(metrics, scorecard);
  return (
    <div>
      <ul className="legend" aria-label="Chart legend">
        <li><span className="swatch" style={{ background: "var(--wf-total)" }} aria-hidden="true" /> Baseline</li>
        <li><span className="swatch" style={{ background: "var(--wf-up)" }} aria-hidden="true" /> Added units (+)</li>
        <li><span className="swatch" style={{ background: "var(--wf-down)" }} aria-hidden="true" /> Lost units (-)</li>
        <li><span className="swatch" style={{ background: "var(--wf-final)" }} aria-hidden="true" /> {scorecard ? "Baseline + extra units - dip" : "Baseline + net result"}</li>
      </ul>
      <div className="chart-box" style={{ height: 300 }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={steps} margin={{ top: 22, right: 12, bottom: 4, left: 0 }} barCategoryGap="18%">
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis dataKey="name" tick={{ fill: "var(--text-2)", fontSize: 11 }} tickLine={false} axisLine={{ stroke: "var(--axis)" }} interval={0} />
            <YAxis tick={{ fill: "var(--text-2)", fontSize: 11 }} tickLine={false} axisLine={false} width={48} tickFormatter={fmtInt} />
            <Tooltip content={<Tip />} cursor={{ fill: "var(--hover)" }} />
            <Bar dataKey="base" stackId="wf" fill="transparent" isAnimationActive={false} />
            <Bar
              dataKey="delta"
              stackId="wf"
              radius={[3, 3, 0, 0]}
              cursor="pointer"
              isAnimationActive={false}
              onClick={(d: { payload?: Step }) => d.payload?.factId && open(d.payload.factId)}
            >
              {steps.map((s) => (
                <Cell key={s.name} fill={COLOR[s.kind]} stroke="var(--surface)" strokeWidth={2} />
              ))}
              <LabelList
                dataKey="label"
                content={(p: { x?: number | string; y?: number | string; width?: number | string; value?: number | string }) => (
                  <text x={Number(p.x) + Number(p.width) / 2} y={Number(p.y) - 6} textAnchor="middle" fontSize={12} fontWeight={600} fill="var(--text-1)" stroke="none">
                    {String(p.value)}
                  </text>
                )}
              />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
