// Dev controls for the mock layer: simulate latency, empty results and errors so every screen's
// loading / empty / error states can be shown on demand.
//
// Set from the dev toolbar (bottom of the page, mocks only) or from the URL query string, e.g.
//   http://localhost:5173/?mock=empty&latency=1500#/runs/latest
//   mock    = ok | empty | error | math_error | upload_error      (default ok)
//   latency = milliseconds, or "forever" to stay in the loading state (default 250)
//   recon   = bad            break the upload reconciliation (input != loaded + excluded)
//   appmode = scorecard | classic   which app mode GET /api/health reports (default scorecard; read once, so reload)
//   margin  = 1              scorecard mode only: the data has margin, so ROI and the Worked / Broke even / Lost money labels appear
// Query-string values win on page load (they are not persisted); toolbar changes are kept in localStorage.
import { useSyncExternalStore } from "react";

export type MockMode = "ok" | "empty" | "error" | "math_error" | "upload_error";
export interface MockSettings {
  mode: MockMode;
  /** ms; Infinity = never resolve (shows the loading state indefinitely) */
  latencyMs: number;
  badReconciliation: boolean;
  /** what GET /api/health reports; scorecard mode hides Past runs, cannibalization and R1-R6 */
  appMode: "scorecard" | "classic";
  /** scorecard flavour only: false = no margin data (ROI null, verdict n/a) */
  hasMargin: boolean;
}

const KEY = "tpo.mock.settings";
const DEFAULTS: MockSettings = { mode: "ok", latencyMs: 250, badReconciliation: false, appMode: "scorecard", hasMargin: false };
const MODES: MockMode[] = ["ok", "empty", "error", "math_error", "upload_error"];

function load(): MockSettings {
  let s: MockSettings = { ...DEFAULTS };
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? "null");
    if (saved && typeof saved === "object") {
      s = {
        mode: MODES.includes(saved.mode) ? saved.mode : s.mode,
        latencyMs: saved.latencyMs === null ? Infinity : typeof saved.latencyMs === "number" ? saved.latencyMs : s.latencyMs,
        badReconciliation: !!saved.badReconciliation,
        appMode: saved.appMode === "classic" ? "classic" : "scorecard",
        hasMargin: !!saved.hasMargin,
      };
    }
  } catch {
    /* storage unavailable: keep defaults */
  }
  try {
    const q = new URLSearchParams(window.location.search);
    const mode = q.get("mock");
    if (mode && (MODES as string[]).includes(mode)) s.mode = mode as MockMode;
    const lat = q.get("latency");
    if (lat === "forever") s.latencyMs = Infinity;
    else if (lat !== null && lat !== "" && !Number.isNaN(Number(lat))) s.latencyMs = Math.max(0, Number(lat));
    const recon = q.get("recon");
    if (recon) s.badReconciliation = recon === "bad";
    const appmode = q.get("appmode");
    if (appmode === "classic" || appmode === "scorecard") s.appMode = appmode;
    const margin = q.get("margin");
    if (margin) s.hasMargin = margin === "1" || margin === "true";
  } catch {
    /* ignore */
  }
  return s;
}

let settings: MockSettings = load();
const listeners = new Set<() => void>();

function persist() {
  try {
    localStorage.setItem(KEY, JSON.stringify({ ...settings, latencyMs: Number.isFinite(settings.latencyMs) ? settings.latencyMs : null }));
  } catch {
    /* ignore */
  }
}

export function getMockSettings(): MockSettings {
  return settings;
}

export function setMockSettings(patch: Partial<MockSettings>) {
  settings = { ...settings, ...patch };
  persist();
  listeners.forEach((l) => l());
}

export function useMockSettings(): MockSettings {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => settings,
  );
}
