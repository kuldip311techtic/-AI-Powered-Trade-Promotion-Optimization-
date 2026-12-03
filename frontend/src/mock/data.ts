// Deterministic synthetic mock data shaped EXACTLY like docs/api_contract.md.
// Every number is computed from the CLAUDE.md formulas so the "show the math" steps add up.
// All data is SYNTHETIC (generated at import time with a seeded PRNG; nothing is read from the backend).
import { fmtInt, fmtPct, fmtUsd } from "../lib/format";
import type {
  CannibalPair,
  Confidence,
  EventDetail,
  ExecutiveSummary,
  FactInput,
  FactMath,
  Metric,
  RecommendationCard,
  RecommendationsOut,
  RunOut,
  Scorecard,
  ScorecardRow,
  ShortlistRow,
  TacticCell,
  TacticResponseOut,
  Unit,
  Verdict,
  WeeklyPoint,
} from "../types";

// ---------- helpers ----------
function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const rnd = mulberry32(20261202);
const gauss = () => (rnd() + rnd() + rnd() - 1.5) * 2; // ~ N(0, 1)
const r1 = (v: number) => Math.round(v * 10) / 10;
const r2 = (v: number) => Math.round(v * 100) / 100;
const r3 = (v: number) => Math.round(v * 1000) / 1000;
const hex = (n: number) => Array.from({ length: n }, () => Math.floor(rnd() * 16).toString(16)).join("");
const uuid = () => `${hex(8)}-${hex(4)}-4${hex(3)}-b${hex(3)}-${hex(12)}`;
const usd = (v: number) => fmtUsd(v, 2);
const pctR = (ratio: number) => fmtPct(ratio * 100);
const sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0);
const mean = (xs: number[]) => (xs.length ? sum(xs) / xs.length : 0);

const SUNDAY0 = Date.UTC(2023, 0, 1); // 2023-01-01 is a Sunday; weeks end on Saturday
function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
function weekStart(idx: number): string {
  return new Date(SUNDAY0 + idx * 7 * 86400000).toISOString().slice(0, 10);
}

/** A Metric whose value is known (the mock's classic numbers); the API type allows null. */
export type NM = Metric & { value: number };
export const metric = (label: string, value: number, unit: Unit, fact_id: string): NM => ({ label, value, unit, fact_id });

// ---------- catalogue ----------
interface SkuDef { sku: string; name: string; sub: string; list: number; cogs: number; base: number }
export const SKUS: SkuDef[] = [
  { sku: "SS4821", name: "SproutSnacks Berry Bites", sub: "Fruit Snacks", list: 4.0, cogs: 2.15, base: 600 },
  { sku: "SS4822", name: "SproutSnacks Tropical Twists", sub: "Fruit Snacks", list: 3.9, cogs: 2.2, base: 520 },
  { sku: "SS4823", name: "SproutSnacks Apple Crisps", sub: "Fruit Snacks", list: 4.2, cogs: 2.3, base: 450 },
  { sku: "SS4830", name: "GoodGrain Oat Crunch Bars", sub: "Granola Bars", list: 5.0, cogs: 2.8, base: 700 },
  { sku: "SS4831", name: "GoodGrain Honey Almond Bars", sub: "Granola Bars", list: 5.2, cogs: 3.0, base: 650 },
  { sku: "SS4832", name: "GoodGrain Choc Chip Bars", sub: "Granola Bars", list: 4.8, cogs: 2.7, base: 500 },
  { sku: "SS4840", name: "Crunchly Beet Chips", sub: "Veggie Chips", list: 3.5, cogs: 1.9, base: 480 },
  { sku: "SS4841", name: "Crunchly Kale Chips", sub: "Veggie Chips", list: 3.8, cogs: 2.0, base: 420 },
  { sku: "SS4842", name: "Crunchly Sweet Potato Chips", sub: "Veggie Chips", list: 3.6, cogs: 1.95, base: 400 },
];
const skuOf = (s: string) => SKUS.find((x) => x.sku === s)!;
const marginOf = (s: string) => r2(skuOf(s).list - skuOf(s).cogs);
export const RETAILERS = ["Mass A", "Grocery B", "Drug C", "Club D"];
const RET_SCALE: Record<string, number> = { "Mass A": 1.0, "Grocery B": 0.8, "Drug C": 0.45, "Club D": 1.3 };
export const TACTICS = ["TPR", "Feature", "Display", "Feature+Display", "BOGO", "Other"];
const FEE: Record<string, number> = { TPR: 0, Feature: 300, Display: 250, "Feature+Display": 500, BOGO: 0, Other: 100 };
const RAW_TACTIC: Record<string, string> = {
  TPR: "Price Cut", Feature: "Ad Feature", Display: "End Cap Display", "Feature+Display": "Feat + Disp", BOGO: "Buy One Get One", Other: "Misc",
};
export const DEPTH_BANDS = ["<=15%", "16-25%", ">25%"];
const bandOf = (d: number) => (d <= 15 ? "<=15%" : d <= 25 ? "16-25%" : ">25%");
const verdictOf = (roi: number): Verdict => (roi >= 0.5 ? "Strong" : roi >= 0 ? "Profitable" : "Loser");

// ---------- event specification (planted patterns so every rule R1-R6 has candidates) ----------
interface GroupSpec {
  sku: string; ret: string; tactic: string; depth: number;
  at: number[]; lifts: number[];
  weeks?: number; cann?: number; dip?: number; victims?: number;
  flags?: string[]; method?: "regression" | "fallback_median"; exactFirst?: boolean;
}
const GROUPS: GroupSpec[] = [
  { sku: "SS4821", ret: "Mass A", tactic: "TPR", depth: 18, at: [10, 36, 61], lifts: [0.6, 0.55, 0.8], cann: 0.13, dip: 0.12 },
  { sku: "SS4821", ret: "Grocery B", tactic: "TPR", depth: 12, at: [14, 40, 70], lifts: [0.55, 0.62, 0.5], cann: 0.08, dip: 0.06 },
  { sku: "SS4822", ret: "Mass A", tactic: "TPR", depth: 22, at: [15, 45], lifts: [0.8, 0.7], cann: 0.1, dip: 0.1 },
  { sku: "SS4823", ret: "Drug C", tactic: "TPR", depth: 30, at: [22, 50], lifts: [1.1, 1.0], cann: 0.1, dip: 0.12, flags: ["V6: stock-out week excluded from baseline fit"] },
  { sku: "SS4822", ret: "Grocery B", tactic: "BOGO", depth: 50, at: [18, 52], lifts: [2.2, 2.0], weeks: 1, cann: 0.15, dip: 0.34 },
  { sku: "SS4823", ret: "Club D", tactic: "Feature+Display", depth: 15, at: [30], lifts: [1.3], cann: 0.35, dip: 0.32, method: "fallback_median", flags: ["Fewer than 26 clean weeks: median fallback baseline"] },
  { sku: "SS4823", ret: "Mass A", tactic: "Display", depth: 12, at: [8, 34, 60], lifts: [0.7, 0.75, 0.8], cann: 0.06, dip: 0.04 },
  { sku: "SS4830", ret: "Club D", tactic: "Display", depth: 10, at: [12, 38, 66], lifts: [0.95, 1.0, 0.9], cann: 0.05, dip: 0.03 },
  { sku: "SS4830", ret: "Mass A", tactic: "TPR", depth: 20, at: [16, 44], lifts: [0.7, 0.65], cann: 0.1, dip: 0.1 },
  { sku: "SS4830", ret: "Mass A", tactic: "Feature", depth: 15, at: [24, 52], lifts: [1.5, 1.65], cann: 0.07, dip: 0.04 },
  { sku: "SS4831", ret: "Mass A", tactic: "Feature", depth: 15, at: [26, 54], lifts: [0.9, 1.0], cann: 0.42, dip: 0.08 },
  { sku: "SS4832", ret: "Grocery B", tactic: "Feature", depth: 12, at: [28, 56], lifts: [1.5, 1.65], cann: 0.06, dip: 0.04 },
  { sku: "SS4831", ret: "Grocery B", tactic: "TPR", depth: 12, at: [20, 49], lifts: [0.6, 0.65], cann: 0.08, dip: 0.06 },
  { sku: "SS4841", ret: "Grocery B", tactic: "Display", depth: 15, at: [17, 47], lifts: [0.3, 0.26], cann: 0.1, dip: 0.1 },
  { sku: "SS4842", ret: "Club D", tactic: "Feature", depth: 10, at: [21, 50], lifts: [1.3, 1.2], cann: 0.05, dip: 0.03 },
  { sku: "SS4840", ret: "Mass A", tactic: "TPR", depth: 20, at: [13, 41], lifts: [0.5, 0.45], cann: 0.1, dip: 0.1, method: "fallback_median", flags: ["Fewer than 26 clean weeks: median fallback baseline"] },
  { sku: "SS4840", ret: "Mass A", tactic: "Feature", depth: 12, at: [23, 57], lifts: [0.95, 1.05], cann: 0.08, dip: 0.05 },
  { sku: "SS4840", ret: "Club D", tactic: "Feature+Display", depth: 15, at: [19, 48], lifts: [2.3, 2.1], cann: 0.05, dip: 0.04 },
  { sku: "SS4841", ret: "Club D", tactic: "Other", depth: 10, at: [32], lifts: [0.35], cann: 0.45, dip: 0.1, flags: ["Overlaps another promotion at the same retailer"] },
];

// ---------- event computation ----------
interface Victim { sku: string; name: string; units: number; margin: number; confidence: number }
export interface Evt {
  code: string; id: string; sku: string; name: string; sub: string; ret: string; tactic: string; tacticRaw: string;
  depth: number; band: string; start: string; end: string; nWeeks: number;
  weekly: WeeklyPoint[]; method: "regression" | "fallback_median"; sigma: number; flags: string[];
  list: number; margin: number; discount: number; fee: number;
  promoActual: number[]; promoBase: number[]; postRows: { week: string; base: number; actual: number; short: number; counted: boolean }[];
  baselineUnits: number; promoUnits: number; gross: number; lift: number; dip: number; cann: number; victims: Victim[]; net: number;
  spend: number; im: number; roi: number; verdict: Verdict; groupKey: string;
}

function buildEvents(): Evt[] {
  const out: Evt[] = [];
  let seq = 482900;
  GROUPS.forEach((g) => {
    g.at.forEach((wi, k) => {
      const sku = skuOf(g.sku);
      const isExample = g.sku === "SS4821" && g.ret === "Mass A" && g.tactic === "TPR" && k === 2;
      const code = isExample ? "PR-482913" : `PR-${++seq === 482913 ? ++seq : seq}`;
      const nWeeks = g.weeks ?? 2;
      const start = weekStart(wi);
      const b = isExample ? 600 : Math.round(sku.base * RET_SCALE[g.ret] * (1 + 0.05 * Math.sin(seq)));
      const sigma = isExample ? 31.4 : r1(b * (g.method === "fallback_median" ? 0.07 : 0.045));
      const season = (n: number) => (isExample ? 0 : Math.round(b * 0.03 * Math.sin((wi + n) / 5)));
      const weekly: WeeklyPoint[] = [];
      const promoActual: number[] = [];
      const promoBase: number[] = [];
      let n = 0;
      // 4 clean weeks before
      for (let p = 0; p < 4; p++, n++) {
        const base = b + season(n);
        const actual = isExample ? [598, 604, 590, 590][p] : Math.round(base + gauss() * sigma);
        weekly.push({ week_ending: addDays(start, -1 - 7 * (3 - p)), actual_units: actual, baseline_units: base, phase: "clean" });
      }
      for (let p = 0; p < nWeeks; p++, n++) {
        const base = b + season(n);
        const actual = isExample ? [1110, 1050][p] : Math.round(base * (1 + g.lifts[k]) + gauss() * sigma * 0.6);
        promoActual.push(actual);
        promoBase.push(base);
        weekly.push({ week_ending: addDays(start, 7 * p + 6), actual_units: actual, baseline_units: base, phase: "promo" });
      }
      const gross0 = sum(promoActual) - sum(promoBase);
      const dipTarget = (g.dip ?? 0.08) * gross0;
      const postRows: Evt["postRows"] = [];
      for (let p = 0; p < 3; p++, n++) {
        const base = b + season(n);
        const phase = p < 2 ? "post_promo" : "clean";
        let actual: number;
        if (isExample) actual = [450, 600, 598][p];
        else if (p === 0) actual = Math.round(base - dipTarget * 0.7 + gauss() * sigma * 0.3);
        else if (p === 1) actual = Math.round(base - dipTarget * 0.3 + gauss() * sigma * 0.3);
        else actual = Math.round(base + gauss() * sigma);
        const week = addDays(start, 7 * nWeeks - 1 + 7 * (p + 1));
        weekly.push({ week_ending: week, actual_units: actual, baseline_units: base, phase });
        if (phase === "post_promo") {
          const short = base - actual;
          postRows.push({ week, base, actual, short, counted: short > 1.5 * sigma });
        }
      }
      const gross = gross0;
      const baselineUnits = sum(promoBase);
      const dip = sum(postRows.filter((r) => r.counted).map((r) => r.short));
      // cannibalization
      const others = SKUS.filter((s) => s.sub === sku.sub && s.sku !== sku.sku);
      const nV = isExample ? 1 : Math.min(g.victims ?? (k % 2 === 0 ? 1 : 2), others.length);
      const cannTotal = isExample ? 130 : Math.round((g.cann ?? 0.1) * gross);
      const shares = nV === 1 ? [1] : [0.65, 0.35];
      const victims: Victim[] = others.slice(0, nV).map((v, i) => ({
        sku: v.sku, name: v.name,
        units: i === nV - 1 ? cannTotal - sum(shares.slice(0, i).map((sh) => Math.round(cannTotal * sh))) : Math.round(cannTotal * shares[i]),
        margin: marginOf(v.sku),
        confidence: isExample ? 0.72 : r2(0.55 + rnd() * 0.35),
      }));
      const cann = sum(victims.map((v) => v.units));
      const margin = marginOf(g.sku);
      const discount = r2((sku.list * g.depth) / 100);
      const fee = FEE[g.tactic];
      const promoUnits = sum(promoActual);
      const spend = r2(discount * promoUnits + fee);
      const im = r2(gross * margin - sum(victims.map((v) => v.units * v.margin)) - dip * margin);
      const roi = r3((im - spend) / spend);
      out.push({
        code, id: isExample ? "d41c7e90-5a2b-4b8d-b6f3-91e0a7c3d852" : uuid(), sku: g.sku, name: sku.name, sub: sku.sub, ret: g.ret,
        tactic: g.tactic, tacticRaw: RAW_TACTIC[g.tactic], depth: g.depth, band: bandOf(g.depth), start, end: addDays(start, 7 * nWeeks - 1), nWeeks,
        weekly, method: g.method ?? "regression", sigma, flags: g.flags ?? [], list: sku.list, margin, discount, fee,
        promoActual, promoBase, postRows, baselineUnits, promoUnits, gross, lift: r1((gross / baselineUnits) * 100), dip, cann, victims,
        net: gross - cann - dip, spend, im, roi, verdict: verdictOf(roi), groupKey: `${g.sku}|${g.ret}|${g.tactic}`,
      });
    });
  });
  return out.sort((a, b) => a.start.localeCompare(b.start) || a.code.localeCompare(b.code));
}

export const EVENTS: Evt[] = buildEvents();
const evByCode = new Map(EVENTS.map((e) => [e.code, e]));

// ---------- facts registry ----------
export const FACTS = new Map<string, FactMath>();
function reg(fact_id: string, label: string, value: number, unit: Unit, formula: string, inputs: FactInput[], steps: string[]): NM {
  FACTS.set(fact_id, { fact_id, label, value, unit, formula, inputs, steps });
  return { label, value, unit, fact_id };
}
const raw = (name: string, value: number, unit: Unit): FactInput => ({ name, value, unit, fact_id: null });
const fin = (name: string, m: Metric): FactInput => ({ name, value: m.value ?? 0, unit: m.unit, fact_id: m.fact_id });
const ids = (e: Evt, k: string) => `evt:${e.code}:${k}`;

interface EvtMetrics {
  depth: NM; baseline: NM; gross: NM; lift: NM; dip: NM; cann: NM; net: NM;
  spend: NM; im: NM; roi: NM; victims: NM[];
}
const EM = new Map<string, EvtMetrics>();

function buildEventFacts(e: Evt): EvtMetrics {
  const depth = reg(ids(e, "depth"), "Depth", e.depth, "pct", "Depth = discount per unit / regular price",
    [raw("Discount per unit", e.discount, "usd"), raw("Regular price", e.list, "usd")],
    [`Depth = ${usd(e.discount)} / ${usd(e.list)} = ${fmtPct(e.depth)}`]);

  const baseline = reg(ids(e, "baseline_units"), "Baseline units (promo weeks)", e.baselineUnits, "units",
    `Baseline units = sum of the predicted baseline over the promo weeks (${e.method === "regression" ? "log-linear regression at regular price" : "median of nearest 8 clean weeks x seasonal index"})`,
    e.promoBase.map((v, i) => raw(`Baseline, promo week ${i + 1}`, v, "units")),
    [...e.promoBase.map((v, i) => `Week ${i + 1}: baseline ${fmtInt(v)} units`), `Baseline = ${e.promoBase.map(fmtInt).join(" + ")} = ${fmtInt(e.baselineUnits)}`]);

  const gross = reg(ids(e, "gross"), "Gross incremental units", e.gross, "units", "Gross incremental = sum of (actual - baseline) over the promo weeks",
    [raw("Actual units (promo weeks)", e.promoUnits, "units"), fin("Baseline units (promo weeks)", baseline)],
    [...e.promoActual.map((a, i) => `Week ${i + 1}: ${fmtInt(a)} - ${fmtInt(e.promoBase[i])} = ${fmtInt(a - e.promoBase[i])}`),
      `Gross = ${e.promoActual.map((a, i) => fmtInt(a - e.promoBase[i])).join(" + ")} = ${fmtInt(e.gross)}`]);

  const lift = reg(ids(e, "lift_pct"), "Lift", e.lift, "pct", "Lift % = gross incremental units / baseline units",
    [fin("Gross incremental units", gross), fin("Baseline units (promo weeks)", baseline)],
    [`Lift = ${fmtInt(e.gross)} / ${fmtInt(e.baselineUnits)} = ${fmtPct(e.lift)}`]);

  const dip = reg(ids(e, "dip"), "Post-promo dip units", e.dip, "units",
    "Dip = sum of max(0, baseline - actual) over the 2 post-promo weeks, counting only shortfalls beyond 1.5 x residual std",
    [raw("Residual std", e.sigma, "units"), raw("Noise band (1.5 x std)", r1(1.5 * e.sigma), "units")],
    [...e.postRows.map((r) => `${r.week}: ${fmtInt(r.base)} - ${fmtInt(r.actual)} = ${fmtInt(r.short)} (${r.counted ? "counted, beyond" : "ignored, within"} ${r1(1.5 * e.sigma)})`),
      `Dip = ${fmtInt(e.dip)}`]);

  const victims = e.victims.map((v) =>
    reg(ids(e, `cannibal:${v.sku}`), `Cannibalized units from ${v.sku}`, v.units, "units",
      "Cannibalized = sum of max(0, baseline - actual) beyond the noise band for a same-subcategory, same-retailer SKU not on promo during the event",
      [raw("Victim SKU margin per unit", v.margin, "usd"), raw("Pair confidence", v.confidence, "ratio")],
      [`${v.sku} (${v.name}) lost ${fmtInt(v.units)} units versus its own baseline during ${e.start} to ${e.end}`, `Pair confidence ${v.confidence.toFixed(2)}`]));
  const cann = reg(ids(e, "cannibalized"), "Cannibalized units", e.cann, "units", "Cannibalized = sum over victim SKUs of units lost during the event",
    victims.map((m) => fin(m.label, m)),
    [e.victims.length ? `Cannibalized = ${e.victims.map((v) => fmtInt(v.units)).join(" + ")} = ${fmtInt(e.cann)}` : "No cannibalized SKUs detected: 0"]);

  const net = reg(ids(e, "net"), "Net units", e.net, "units", "Net = gross incremental - cannibalized - post-promo dip",
    [fin("Gross incremental units", gross), fin("Cannibalized units", cann), fin("Post-promo dip units", dip)],
    [`Net = ${fmtInt(e.gross)} - ${fmtInt(e.cann)} - ${fmtInt(e.dip)} = ${fmtInt(e.net)}`]);

  const spend = reg(ids(e, "trade_spend"), "Trade spend", e.spend, "usd", "Trade spend = discount per unit x ALL promo-week units + fixed fee",
    [raw("Discount per unit", e.discount, "usd"), raw("Promo-week units (all)", e.promoUnits, "units"), raw("Fixed fee", e.fee, "usd")],
    [`Trade spend = ${usd(e.discount)} x ${fmtInt(e.promoUnits)} + ${usd(e.fee)} = ${usd(e.spend)}`]);

  const marginTerms = e.victims.map((v) => `${fmtInt(v.units)} x ${usd(v.margin)}`);
  const im = reg(ids(e, "incremental_margin"), "Incremental margin", e.im, "usd",
    "Incremental margin = gross x own margin - cannibalized x victim margin - dip x own margin",
    [fin("Gross incremental units", gross), fin("Cannibalized units", cann), fin("Post-promo dip units", dip), raw("Own margin per unit (list price - unit cost)", e.margin, "usd")],
    [`Own margin = ${usd(e.list)} - ${usd(skuOf(e.sku).cogs)} = ${usd(e.margin)}`,
      `Incremental margin = ${fmtInt(e.gross)} x ${usd(e.margin)}${marginTerms.map((t) => ` - ${t}`).join("")} - ${fmtInt(e.dip)} x ${usd(e.margin)} = ${usd(e.im)}`]);

  const roi = reg(ids(e, "roi"), "ROI", e.roi, "ratio", "ROI = (incremental margin - trade spend) / trade spend",
    [fin("Incremental margin", im), fin("Trade spend", spend)],
    [`Incremental margin = ${fmtInt(e.gross)} x ${usd(e.margin)}${marginTerms.map((t) => ` - ${t}`).join("")} - ${fmtInt(e.dip)} x ${usd(e.margin)} = ${usd(e.im)}`,
      `Trade spend = ${usd(e.discount)} x ${fmtInt(e.promoUnits)} + ${usd(e.fee)} = ${usd(e.spend)}`,
      `ROI = (${usd(e.im)} - ${usd(e.spend)}) / ${usd(e.spend)} = ${pctR(e.roi)}`]);

  return { depth, baseline, gross, lift, dip, cann, net, spend, im, roi, victims };
}
EVENTS.forEach((e) => EM.set(e.code, buildEventFacts(e)));
const em = (e: Evt) => EM.get(e.code)!;

// ---------- portfolio ----------
const totalSpend = r2(sum(EVENTS.map((e) => e.spend)));
const totalIm = r2(sum(EVENTS.map((e) => e.im)));
const portfolioRoi = r3((totalIm - totalSpend) / totalSpend);
const losers = EVENTS.filter((e) => e.verdict === "Loser").length;
const loserShare = r1((losers / EVENTS.length) * 100);
const P_SPEND = reg("portfolio:trade_spend", "Total trade spend", totalSpend, "usd", "Total trade spend = sum of event trade spend",
  EVENTS.map((e) => fin(`${e.code} trade spend`, em(e).spend)),
  [`Sum over ${EVENTS.length} events = ${usd(totalSpend)}`]);
const P_IM = reg("portfolio:incremental_margin", "Total incremental margin", totalIm, "usd", "Total incremental margin = sum of event incremental margin",
  EVENTS.map((e) => fin(`${e.code} incremental margin`, em(e).im)),
  [`Sum over ${EVENTS.length} events = ${usd(totalIm)}`]);
const P_ROI = reg("portfolio:roi", "Portfolio ROI", portfolioRoi, "ratio", "Portfolio ROI = (total incremental margin - total trade spend) / total trade spend",
  [fin("Total incremental margin", P_IM), fin("Total trade spend", P_SPEND)],
  [`ROI = (${usd(totalIm)} - ${usd(totalSpend)}) / ${usd(totalSpend)} = ${pctR(portfolioRoi)}`]);
const P_N = reg("portfolio:n_events", "Events analysed", EVENTS.length, "count", "Events analysed = promotions loaded from the dataset with a baseline",
  [], [`${EVENTS.length} events passed validation and have a baseline`]);
const P_LOSER = reg("portfolio:loser_share", "Share of events that lost money", loserShare, "pct", "Loser share = events with ROI < 0 / events analysed",
  [raw("Events with ROI < 0", losers, "count"), fin("Events analysed", P_N)],
  [`Loser share = ${losers} / ${EVENTS.length} = ${fmtPct(loserShare)}`]);

const verdictCounts: Record<string, number> = { Strong: 0, Profitable: 0, Loser: 0 };
EVENTS.forEach((e) => (verdictCounts[e.verdict] += 1));
// facts behind the verdict counts (same ids as the backend: portfolio:n_strong / n_profitable / n_loser)
(["Strong", "Profitable", "Loser"] as Verdict[]).forEach((v) =>
  reg(`portfolio:n_${v.toLowerCase()}`, `${v} events`, verdictCounts[v], "count", `Count of events with verdict ${v}`, [], [`${verdictCounts[v]} of ${EVENTS.length} events have verdict ${v}`]),
);

// ---------- tactic response ----------
const cellMap = new Map<string, Evt[]>();
EVENTS.forEach((e) => {
  const k = `${e.sub}|${e.tactic}|${e.band}`;
  cellMap.set(k, [...(cellMap.get(k) ?? []), e]);
});
export const TACTIC_CELLS: TacticCell[] = [...cellMap.entries()].map(([k, evs]) => {
  const [sub, tactic, band] = k.split("|");
  const lifts = evs.map((e) => e.lift);
  const rois = evs.map((e) => e.roi);
  const avgLift = r1(mean(lifts));
  const avgRoi = r3(mean(rois));
  const base = `tactic:${sub}:${tactic}:${band}`;
  reg(`${base}:n_events`, `Events: ${sub} ${tactic} ${band}`, evs.length, "count", "Count of events in this subcategory x tactic x depth band", [],
    [`${evs.length} event${evs.length === 1 ? "" : "s"}${evs.length < 2 ? " - low evidence" : ""}`]);
  const avg_lift_pct = reg(`${base}:lift`, "Average lift", avgLift, "pct", "Average lift = mean of event lift % in this subcategory x tactic x depth band",
    evs.map((e) => fin(`${e.code} lift`, em(e).lift)), [...evs.map((e) => `${e.code}: ${fmtPct(e.lift)}`), `Average = ${fmtPct(avgLift)} over ${evs.length} event${evs.length === 1 ? "" : "s"}`]);
  const avg_roi = reg(`${base}:roi`, "Average ROI", avgRoi, "ratio", "Average ROI = mean of event ROI in this subcategory x tactic x depth band",
    evs.map((e) => fin(`${e.code} ROI`, em(e).roi)), [...evs.map((e) => `${e.code}: ${pctR(e.roi)}`), `Average = ${pctR(avgRoi)} over ${evs.length} event${evs.length === 1 ? "" : "s"}`]);
  return { subcategory: sub, tactic, depth_band: band, n_events: evs.length, avg_lift_pct, avg_roi, low_evidence: evs.length < 2 };
}).sort((a, b) => a.subcategory.localeCompare(b.subcategory) || TACTICS.indexOf(a.tactic) - TACTICS.indexOf(b.tactic) || DEPTH_BANDS.indexOf(a.depth_band) - DEPTH_BANDS.indexOf(b.depth_band));

// ---------- groups for rules ----------
const groupMap = new Map<string, Evt[]>();
EVENTS.forEach((e) => groupMap.set(e.groupKey, [...(groupMap.get(e.groupKey) ?? []), e]));
const grp = (sku: string, ret: string, tactic: string) => groupMap.get(`${sku}|${ret}|${tactic}`) ?? [];
const confidenceOf = (n: number): Confidence => (n >= 3 ? "High" : n === 2 ? "Medium" : "Low");
const YEARS_OF_DATA = 2;

interface Draft extends Omit<RecommendationCard, "rank"> {}
const drafts: Draft[] = [];
const ruleKey = (rule: string, g: Evt[], extra = "") => `rule:${rule}:${g[0].sku}:${g[0].ret}:${g[0].tactic}${extra}`;
function lowCaveat(n: number, what: string): string[] {
  return n >= 2 ? [] : [`Only ${n} ${what} event: low evidence, treat as a prompt to investigate rather than a firm finding.`];
}
function annualSpend(rule: string, g: Evt[], key = ruleKey(rule, g, ":annual_spend")): NM {
  const total = r2(sum(g.map((e) => e.spend)));
  const annual = r2(total / YEARS_OF_DATA);
  return reg(key, "Annual trade spend at stake", annual, "usd", "Annual trade spend at stake = sum of trade spend of these events / years of data",
    [...g.map((e) => fin(`${e.code} trade spend`, em(e).spend)), raw("Years of data", YEARS_OF_DATA, "count")],
    [`Sum = ${usd(total)}`, `Annual = ${usd(total)} / ${YEARS_OF_DATA} = ${usd(annual)}`]);
}
const sortedByDate = (g: Evt[]) => [...g].sort((a, b) => a.start.localeCompare(b.start));
const gName = (g: Evt[]) => g[0].name;

// R1 Stop
function addR1(g: Evt[], source: "llm" | "template" = "llm") {
  const last3 = sortedByDate(g).slice(-3);
  const bad = last3.filter((e) => e.roi < 0);
  if (bad.length < 2) return void console.warn(`mock: R1 group ${g[0].groupKey} has < 2 losers`);
  const annual = annualSpend("R1", g);
  const avg = mean(g.map((e) => e.roi));
  drafts.push({
    rule_id: "R1",
    title: `Stop the ${g[0].depth}% ${g[0].tactic} on ${gName(g)} at ${g[0].ret}`,
    action: `Stop ${g[0].tactic} promotions on ${g[0].sku} at ${g[0].ret}`,
    why: `${bad.length === last3.length ? "All" : `${bad.length} of the last ${last3.length}`} ${last3.length === 3 ? "three " : ""}${g[0].tactic} events lost money (ROI ${last3.map((e) => pctR(e.roi)).join(", ")}).`,
    expected_impact: `About ${fmtUsd(annual.value, 0)} of annual trade spend no longer committed at a negative return.`,
    fact_ids: [...last3.map((e) => em(e).roi.fact_id), annual.fact_id],
    caveats: lowCaveat(g.length, g[0].tactic),
    confidence: confidenceOf(g.length), priority: r1(annual.value * (0 - avg)), source, grounding_ok: true,
  });
}
// R2 Scale
function addR2(g: Evt[]) {
  const good = g.filter((e) => e.roi >= 0.5);
  if (good.length < 2) return void console.warn(`mock: R2 group ${g[0].groupKey} has < 2 strong events`);
  const avgRoi = r3(mean(g.map((e) => e.roi)));
  const avgSpend = r2(mean(g.map((e) => e.spend)));
  const gain = r2(avgSpend * avgRoi);
  const gainFact = reg(ruleKey("R2", g, ":event_gain"), "Net margin from one more event", gain, "usd", "Net margin per event = average trade spend per event x average ROI",
    [raw("Average trade spend per event", avgSpend, "usd"), raw("Average ROI", avgRoi, "ratio"), ...g.map((e) => fin(`${e.code} ROI`, em(e).roi))],
    [`Average spend = ${usd(avgSpend)}`, `Average ROI = ${pctR(avgRoi)}`, `Gain = ${usd(avgSpend)} x ${pctR(avgRoi)} = ${usd(gain)}`]);
  drafts.push({
    rule_id: "R2",
    title: `Run ${g[0].tactic} more often on ${gName(g)} at ${g[0].ret}`,
    action: `Add ${g[0].tactic} events on ${g[0].sku} at ${g[0].ret}, within the frequency cap`,
    why: `${good.length} of ${g.length} ${g[0].tactic} events returned at least 50.0% ROI (${g.map((e) => pctR(e.roi)).join(", ")}).`,
    expected_impact: `Each extra event at average spend would add about ${fmtUsd(gain, 0)} of net margin.`,
    fact_ids: [...g.map((e) => em(e).roi.fact_id), gainFact.fact_id],
    caveats: lowCaveat(g.length, g[0].tactic),
    confidence: confidenceOf(g.length), priority: r1(gain * 2 * (avgRoi - 0.5 + 0.5)), source: "llm", grounding_ok: true,
  });
}
// R3 Change tactic
function addR3(gA: Evt[], gB: Evt[]) {
  const a = r3(mean(gA.map((e) => e.roi)));
  const b = r3(mean(gB.map((e) => e.roi)));
  const gap = r3(a - b);
  if (gap < 0.3 || gA.length < 2 || gB.length < 2) return void console.warn("mock: R3 invalid");
  const annualB = annualSpend("R3", gB, ruleKey("R3", gB, ":annual_spend"));
  const recover = r2(annualB.value * gap);
  const gapFact = reg(`rule:R3:${gA[0].sku}:${gA[0].ret}:${gA[0].tactic}:vs:${gB[0].tactic}:roi_gap`, "ROI gap between tactics", gap, "ratio",
    "ROI gap = average ROI of the better tactic - average ROI of the weaker tactic",
    [raw(`${gA[0].tactic} average ROI`, a, "ratio"), raw(`${gB[0].tactic} average ROI`, b, "ratio"), ...gA.map((e) => fin(`${e.code} ROI`, em(e).roi)), ...gB.map((e) => fin(`${e.code} ROI`, em(e).roi))],
    [`${gA[0].tactic}: mean of ${gA.map((e) => pctR(e.roi)).join(", ")} = ${pctR(a)}`, `${gB[0].tactic}: mean of ${gB.map((e) => pctR(e.roi)).join(", ")} = ${pctR(b)}`, `Gap = ${pctR(a)} - ${pctR(b)} = ${pctR(gap)}`]);
  drafts.push({
    rule_id: "R3",
    title: `Switch ${gName(gA)} at ${gA[0].ret} from ${gB[0].tactic} to ${gA[0].tactic}`,
    action: `Replace ${gB[0].tactic} with ${gA[0].tactic} promotions on ${gA[0].sku} at ${gA[0].ret}`,
    why: `${gA[0].tactic} averaged ${pctR(a)} ROI over ${gA.length} events versus ${pctR(b)} for ${gB[0].tactic} over ${gB.length} events.`,
    expected_impact: `Moving ${fmtUsd(annualB.value, 0)} of annual ${gB[0].tactic} spend to ${gA[0].tactic} at the observed gap would recover about ${fmtUsd(recover, 0)}.`,
    fact_ids: [gapFact.fact_id, annualB.fact_id],
    caveats: gA.length + gB.length < 5 ? [`Each tactic has only ${Math.min(gA.length, gB.length)} events; retailer timing may differ.`] : [],
    confidence: confidenceOf(Math.min(gA.length, gB.length)), priority: r1(annualB.value * gap), source: "llm", grounding_ok: true,
  });
}
// R4 Reduce depth
function addR4() {
  let best: { shallow: TacticCell; deep: TacticCell; gap: number } | null = null;
  for (const deep of TACTIC_CELLS) {
    for (const shallow of TACTIC_CELLS) {
      if (deep.subcategory !== shallow.subcategory || deep.tactic !== shallow.tactic) continue;
      if (DEPTH_BANDS.indexOf(deep.depth_band) <= DEPTH_BANDS.indexOf(shallow.depth_band)) continue;
      if (deep.n_events < 2 || shallow.n_events < 2) continue;
      const gap = shallow.avg_roi.value! - deep.avg_roi.value!;
      if (gap > 0 && (!best || gap > best.gap)) best = { shallow, deep, gap };
    }
  }
  if (!best) return void console.warn("mock: no R4 candidate");
  const { shallow, deep, gap } = best;
  const deepEvents = EVENTS.filter((e) => e.sub === deep.subcategory && e.tactic === deep.tactic && e.band === deep.depth_band);
  const annual = annualSpend("R4", deepEvents, `rule:R4:${deep.subcategory}:${deep.tactic}:${deep.depth_band}:annual_spend`);
  const recover = r2(annual.value * gap);
  drafts.push({
    rule_id: "R4",
    title: `Reduce ${deep.tactic} depth in ${deep.subcategory}`,
    action: `Cap ${deep.tactic} depth on ${deep.subcategory} at the ${shallow.depth_band} band`,
    why: `${deep.tactic} at ${deep.depth_band} averaged ${pctR(deep.avg_roi.value!)} ROI over ${deep.n_events} events versus ${pctR(shallow.avg_roi.value!)} at ${shallow.depth_band} over ${shallow.n_events} events.`,
    expected_impact: `Re-pricing ${fmtUsd(annual.value, 0)} of annual deep-discount spend at the shallower band's ROI would add about ${fmtUsd(recover, 0)}.`,
    fact_ids: [deep.avg_roi.fact_id, shallow.avg_roi.fact_id, annual.fact_id],
    caveats: ["Cells combine several SKUs and retailers; depth is not the only difference between them."],
    confidence: confidenceOf(Math.min(deep.n_events, shallow.n_events)), priority: r1(annual.value * gap), source: "llm", grounding_ok: true,
  });
}
// R5 Cannibalization
function addR5(g: Evt[], source: "llm" | "template" = "llm") {
  const grossSum = sum(g.map((e) => e.gross));
  const cannSum = sum(g.map((e) => e.cann));
  const share = r1((cannSum / grossSum) * 100);
  if (share < 30) return void console.warn(`mock: R5 group ${g[0].groupKey} share ${share} < 30`);
  const victimName = g.flatMap((e) => e.victims).sort((a, b) => b.units - a.units)[0];
  const annual = annualSpend("R5", g);
  const shareFact = reg(ruleKey("R5", g, ":cannibal_share"), "Cannibalized share of gross incremental units", share, "pct",
    "Share = sum of cannibalized units / sum of gross incremental units over these events",
    [raw("Cannibalized units", cannSum, "units"), raw("Gross incremental units", grossSum, "units"), ...g.map((e) => fin(`${e.code} cannibalized`, em(e).cann))],
    [`Share = ${fmtInt(cannSum)} / ${fmtInt(grossSum)} = ${fmtPct(share)}`]);
  const tpl = source === "template";
  drafts.push({
    rule_id: "R5",
    title: `${g[0].tactic} on ${gName(g)} at ${g[0].ret} mostly shifts sales from ${victimName.sku}`,
    action: `Reduce ${g[0].tactic} frequency on ${g[0].sku} at ${g[0].ret}`,
    why: tpl
      ? `Cannibalized units were ${fmtPct(share)} of gross incremental units, at or above the 30.0% threshold.`
      : `${fmtPct(share)} of the extra units sold came out of ${victimName.name} (${victimName.sku}) rather than new demand.`,
    expected_impact: tpl
      ? `Annual trade spend on this tactic: ${fmtUsd(annual.value, 0)}.`
      : `About ${fmtUsd(annual.value, 0)} of annual trade spend is buying sales that mostly move between sister SKUs.`,
    fact_ids: [shareFact.fact_id, ...g.flatMap((e) => em(e).victims.map((m) => m.fact_id)).slice(0, 2), annual.fact_id],
    caveats: lowCaveat(g.length, g[0].tactic),
    confidence: confidenceOf(g.length), priority: r1(annual.value * (share / 100 - 0.3 + 0.2)), source, grounding_ok: true,
  });
}
// R6 Re-time
function addR6(g: Evt[]) {
  const grossSum = sum(g.map((e) => e.gross));
  const dipSum = sum(g.map((e) => e.dip));
  const share = r1((dipSum / grossSum) * 100);
  if (share < 25) return void console.warn(`mock: R6 group ${g[0].groupKey} share ${share} < 25`);
  const annual = annualSpend("R6", g);
  const shareFact = reg(ruleKey("R6", g, ":dip_share"), "Post-promo dip share of gross incremental units", share, "pct",
    "Share = sum of post-promo dip units / sum of gross incremental units over these events",
    [raw("Dip units", dipSum, "units"), raw("Gross incremental units", grossSum, "units"), ...g.map((e) => fin(`${e.code} dip`, em(e).dip))],
    [`Share = ${fmtInt(dipSum)} / ${fmtInt(grossSum)} = ${fmtPct(share)}`]);
  drafts.push({
    rule_id: "R6",
    title: `Space out ${g[0].tactic} on ${gName(g)} at ${g[0].ret}`,
    action: `Re-time ${g[0].tactic} on ${g[0].sku} at ${g[0].ret} to leave at least 4 weeks between events`,
    why: `The post-promo dip took back ${fmtPct(share)} of the gross incremental units${g.length > 1 ? " on average" : ""}.`,
    expected_impact: `Part of ${fmtUsd(annual.value, 0)} of annual trade spend is repaid by shoppers who stocked up and then bought less.`,
    fact_ids: [shareFact.fact_id, ...g.slice(0, 2).map((e) => em(e).dip.fact_id), annual.fact_id],
    caveats: lowCaveat(g.length, g[0].tactic),
    confidence: confidenceOf(g.length), priority: r1(annual.value * (share / 100 - 0.25 + 0.2)), source: "llm", grounding_ok: true,
  });
}

addR1(grp("SS4821", "Mass A", "TPR"));
addR1(grp("SS4841", "Grocery B", "Display"));
addR2(grp("SS4830", "Club D", "Display"));
addR2(grp("SS4842", "Club D", "Feature"));
addR3(grp("SS4830", "Mass A", "Feature"), grp("SS4830", "Mass A", "TPR"));
addR4();
addR5(grp("SS4831", "Mass A", "Feature"));
addR6(grp("SS4822", "Grocery B", "BOGO"));
addR6(grp("SS4823", "Club D", "Feature+Display"));
addR5(grp("SS4841", "Club D", "Other"), "template");

// Keep 10 cards, ranked by priority.
export const CARDS: RecommendationCard[] = drafts
  .sort((a, b) => b.priority - a.priority)
  .slice(0, 10)
  .map((d, i) => ({ rank: i + 1, ...d }));

// ---------- executive summary ----------
const leak = (() => {
  const m = new Map<string, number>();
  EVENTS.forEach((e) => m.set(`${e.tactic}|${e.ret}`, (m.get(`${e.tactic}|${e.ret}`) ?? 0) + (e.im - e.spend)));
  const [k] = [...m.entries()].sort((a, b) => a[1] - b[1])[0];
  const [tactic, ret] = k.split("|");
  return { tactic, ret };
})();
export const EXEC_SUMMARY: ExecutiveSummary = {
  text: `Across ${EVENTS.length} events, trade spend was ${fmtUsd(totalSpend, 0)} and incremental margin ${fmtUsd(totalIm, 0)}, a portfolio ROI of ${pctR(portfolioRoi)}. ${fmtPct(loserShare)} of events lost money; the largest leak is ${leak.tactic} at ${leak.ret}.`,
  fact_ids: [P_SPEND.fact_id, P_IM.fact_id, P_ROI.fact_id, P_LOSER.fact_id],
  source: "llm",
  grounding_ok: true,
};

// ---------- shortlist ----------
const shortMap = new Map<string, Evt[]>();
EVENTS.forEach((e) => shortMap.set(`${e.sku}|${e.ret}|${e.tactic}|${e.band}`, [...(shortMap.get(`${e.sku}|${e.ret}|${e.tactic}|${e.band}`) ?? []), e]));
export const SHORTLIST: ShortlistRow[] = [...shortMap.entries()]
  .filter(([, evs]) => evs.length >= 2)
  .map(([k, evs]) => ({ k, evs, avg: r3(mean(evs.map((e) => e.roi))) }))
  .sort((a, b) => b.avg - a.avg)
  .slice(0, 5)
  .map(({ k, evs, avg }, i) => {
    const [sku, retailer, tactic, depth_band] = k.split("|");
    const rank = i + 1;
    const lo = Math.min(...evs.map((e) => e.roi));
    const hi = Math.max(...evs.map((e) => e.roi));
    const inputs = evs.map((e) => fin(`${e.code} ROI`, em(e).roi));
    reg(`short:${rank}:n_events`, "Events in combination", evs.length, "count", "Count of events in this SKU x retailer x tactic x depth band", [], [`${evs.length} event(s)`]);
    return {
      rank, sku, retailer, tactic, depth_band, n_events: evs.length,
      avg_roi: reg(`short:${rank}:avg_roi`, "Average ROI", avg, "ratio", "Average ROI = mean of event ROI for this SKU x retailer x tactic x depth band", inputs,
        [...evs.map((e) => `${e.code}: ${pctR(e.roi)}`), `Average = ${pctR(avg)} over ${evs.length} events`]),
      roi_min: reg(`short:${rank}:roi_min`, "Lowest ROI", lo, "ratio", "Lowest ROI = minimum event ROI in this group", inputs, [`Minimum of ${evs.map((e) => pctR(e.roi)).join(", ")} = ${pctR(lo)}`]),
      roi_max: reg(`short:${rank}:roi_max`, "Highest ROI", hi, "ratio", "Highest ROI = maximum event ROI in this group", inputs, [`Maximum of ${evs.map((e) => pctR(e.roi)).join(", ")} = ${pctR(hi)}`]),
    };
  });

// ---------- runs ----------
export const MAIN_RUN_ID = "b3a9e8d2-71c4-4f0a-8e66-0c5d9a2f4b31";
export const RUNS: RunOut[] = [
  {
    id: MAIN_RUN_ID, dataset_id: "6f1d2c4e-3b7a-4c55-9a0e-2d8f5b1c7a10", dataset_name: "dev workbook", status: "completed", engine_version: "1.0",
    created_at: "2026-12-02T10:15:00Z", started_at: "2026-12-02T10:15:01Z", finished_at: "2026-12-02T10:15:49Z", duration_s: 48.2, message: null,
    n_events: EVENTS.length, llm_cost_usd: 0.0412,
  },
  {
    id: "e5c1a7b0-2f4d-4a9e-9d33-7b8e1c0f6a52", dataset_id: "0a9b3c7d-5e21-4f68-8b14-3d6f2e9a1c47", dataset_name: "test workbook (units column unmapped)", status: "failed", engine_version: "1.0",
    created_at: "2026-12-01T16:40:00Z", started_at: "2026-12-01T16:40:01Z", finished_at: "2026-12-01T16:40:02Z", duration_s: 1.1,
    message: "Required column 'units' is not mapped for sales", n_events: 0, llm_cost_usd: null,
  },
  {
    id: "7d2f9c18-6b3a-45e0-a1c9-4e8b0d5f3a66", dataset_id: "3c8e1f52-9a7d-4b06-b2e4-6d1a0c9f8e33", dataset_name: "dev workbook (earlier extract)", status: "completed", engine_version: "0.9",
    created_at: "2026-11-27T09:05:00Z", started_at: "2026-11-27T09:05:01Z", finished_at: "2026-11-27T09:06:12Z", duration_s: 71.4, message: null,
    n_events: EVENTS.length, llm_cost_usd: 0.0388,
  },
];

// ---------- endpoint payloads ----------
const sk = (e: Evt): ScorecardRow => {
  const m = em(e);
  return {
    event_id: e.id, event_code: e.code, sku: e.sku, product_name: e.name, subcategory: e.sub, retailer: e.ret, tactic: e.tactic,
    depth: m.depth, start_date: e.start, end_date: e.end, n_weeks: e.nWeeks, lift_pct: m.lift, gross_incremental_units: m.gross,
    net_units: m.net, trade_spend: m.spend, incremental_margin: m.im, roi: m.roi, verdict: e.verdict, flags: e.flags,
  };
};
export const scorecardPayload = (runId: string): Scorecard => ({ run_id: runId, rows: EVENTS.map(sk) });

export function eventPayload(eventId: string): EventDetail | null {
  const e = EVENTS.find((x) => x.id === eventId || x.code === eventId);
  if (!e) return null;
  const m = em(e);
  const pairs: CannibalPair[] = e.victims.map((v, i) => ({ victim_sku: v.sku, victim_name: v.name, cannibalized_units: m.victims[i], confidence: v.confidence }));
  return {
    event_id: e.id, event_code: e.code, sku: e.sku, retailer: e.ret, tactic: e.tactic, tactic_raw: e.tacticRaw, start_date: e.start, end_date: e.end,
    baseline_method: e.method, residual_std: e.sigma, verdict: e.verdict,
    metrics: {
      baseline_units: m.baseline, gross_incremental_units: m.gross, lift_pct: m.lift, post_promo_dip_units: m.dip, cannibalized_units: m.cann,
      net_units: m.net, trade_spend: m.spend, incremental_margin: m.im, roi: m.roi,
    },
    weekly: e.weekly, cannibal_pairs: pairs, flags: e.flags,
  };
}

export const tacticsPayload = (runId: string): TacticResponseOut => ({ run_id: runId, cells: TACTIC_CELLS });
export const recommendationsPayload = (runId: string): RecommendationsOut => ({
  run_id: runId, mode: "llm", grounding_ok: true, executive_summary: EXEC_SUMMARY, cards: CARDS, shortlist: SHORTLIST,
});
export const overviewPayload = (run: RunOut) => ({
  run,
  headline: { trade_spend: P_SPEND, incremental_margin: P_IM, roi: P_ROI, n_events: P_N },
  verdict_counts: verdictCounts,
  executive_summary: EXEC_SUMMARY,
  top_recommendations: CARDS.slice(0, 3),
});
