import { setMockSettings, useMockSettings, type MockMode } from "../mock/control";

const LATENCIES: { label: string; value: number }[] = [
  { label: "250 ms (default)", value: 250 },
  { label: "None", value: 0 },
  { label: "1.5 s", value: 1500 },
  { label: "4 s", value: 4000 },
  { label: "Forever (stay loading)", value: Infinity },
];
const MODES: { label: string; value: MockMode }[] = [
  { label: "Normal data", value: "ok" },
  { label: "Empty results", value: "empty" },
  { label: "Server error (500)", value: "error" },
  { label: "Show-the-math fails", value: "math_error" },
  { label: "Upload / run fails", value: "upload_error" },
];

/** Mock-only dev toggle: simulate latency, empty results and errors. Changes apply to the next request (use Retry or reload). */
export function DevToolbar() {
  const s = useMockSettings();
  return (
    <aside className="dev-toolbar" aria-label="Mock data controls">
      <strong>Mock data</strong>
      <label>
        Response
        <select value={s.mode} onChange={(e) => setMockSettings({ mode: e.target.value as MockMode })}>
          {MODES.map((m) => (
            <option key={m.value} value={m.value}>{m.label}</option>
          ))}
        </select>
      </label>
      <label>
        Latency
        <select value={String(s.latencyMs)} onChange={(e) => setMockSettings({ latencyMs: Number(e.target.value) })}>
          {LATENCIES.map((l) => (
            <option key={l.label} value={String(l.value)}>{l.label}</option>
          ))}
        </select>
      </label>
      <label>
        App mode
        <select
          value={s.appMode}
          title="What GET /api/health reports. The page reloads because the mode is read once."
          onChange={(e) => {
            setMockSettings({ appMode: e.target.value as "scorecard" | "classic" });
            window.location.reload();
          }}
        >
          <option value="scorecard">Scorecard</option>
          <option value="classic">Classic</option>
        </select>
      </label>
      {s.appMode === "scorecard" && (
        <label className="check" title="Scorecard mode: with margin data ROI is shown; without it ROI is n/a. Applies to the next request.">
          <input type="checkbox" checked={s.hasMargin} onChange={(e) => setMockSettings({ hasMargin: e.target.checked })} />
          Has margin data
        </label>
      )}
      <label className="check">
        <input type="checkbox" checked={s.badReconciliation} onChange={(e) => setMockSettings({ badReconciliation: e.target.checked })} />
        Break reconciliation
      </label>
      <button type="button" className="btn btn-small" onClick={() => window.location.reload()}>Reload page</button>
    </aside>
  );
}
