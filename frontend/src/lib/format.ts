import type { Unit } from "../types";

const INT = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });

/** What a missing number looks like on screen (never "NaN", "0" or blank). */
export const NA = "n/a";
/** Default hint for a missing ROI (the usual reason); results.json gives the exact one per event. */
export const NA_ROI_REASON = "needs margin data";

/** ROI ratio (0.2 = 20%) from results.json; null shows "n/a". */
export function fmtRoi(v: number | null | undefined): string {
  return v == null || Number.isNaN(v) ? NA : fmtPct(v * 100);
}
/** A percent number from results.json (25.3 = 25.3%); null shows "n/a". */
export function fmtPctOrNA(v: number | null | undefined): string {
  return v == null || Number.isNaN(v) ? NA : fmtPct(v);
}

export function fmtInt(v: number): string {
  return INT.format(Math.round(v));
}

export function fmtUsd(v: number, digits?: number): string {
  const d = digits ?? (Math.abs(v) >= 10000 ? 0 : 2);
  const s = new Intl.NumberFormat("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }).format(Math.abs(v));
  const rounded = Number(s.replace(/,/g, ""));
  return `${v < 0 && rounded !== 0 ? "-" : ""}$${s}`;
}

export function fmtPct(v: number): string {
  const s = v.toFixed(1);
  return `${s === "-0.0" ? "0.0" : s}%`;
}

/**
 * Unit conventions:
 *  pct   -> value is already a percentage (80.0 -> "80.0%")
 *  ratio -> raw ratio shown as a percentage (-0.179 -> "-17.9%")
 *  usd   -> "$1,555.20" (no cents once >= $10,000)
 *  units / count -> integer with thousands separators
 *  weeks -> "2 weeks"
 */
export function formatValue(value: number | null | undefined, unit: Unit): string {
  if (value == null || Number.isNaN(value)) return NA;
  switch (unit) {
    case "usd":
      return fmtUsd(value);
    case "pct":
      return fmtPct(value);
    case "ratio":
      return fmtPct(value * 100);
    case "units":
    case "count":
      return fmtInt(value);
    case "weeks":
      return `${fmtInt(value)} ${Math.round(value) === 1 ? "week" : "weeks"}`;
    default:
      return String(value);
  }
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso.length <= 10 ? `${iso}T00:00:00Z` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" });
}

export function fmtShortDate(iso: string): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-US", { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function fmtDuration(s: number | null | undefined): string {
  if (s == null) return "-";
  if (s < 60) return `${s.toFixed(1)} s`;
  const m = Math.floor(s / 60);
  return `${m} min ${Math.round(s - m * 60)} s`;
}

export function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
