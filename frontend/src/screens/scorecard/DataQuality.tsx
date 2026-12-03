// Section 2: data-quality warnings (+ caveats), collapsed behind one summary line.
import { SeverityBadge } from "../../components/Badges";
import { fmtInt } from "../../lib/format";
import { handlingText } from "../../lib/scorecardModel";
import type { ScorecardResults, Severity } from "../../types";

const ORDER: Severity[] = ["error", "warning", "info"];
const WORD: Record<Severity, [string, string]> = { error: ["error", "errors"], warning: ["warning", "warnings"], info: ["note", "notes"] };

export function DataQuality({ r }: { r: ScorecardResults }) {
  const warnings = [...r.data_quality.warnings].sort((a, b) => ORDER.indexOf(a.severity) - ORDER.indexOf(b.severity));
  const caveats = r.caveats;
  const n = warnings.length;
  if (n === 0 && caveats.length === 0) {
    return (
      <p className="status-line status-ok screen-only" data-testid="data-quality">
        <span className="sl-icon" aria-hidden="true">&#10003;</span>
        <span>No data-quality warnings: every row in your files was used.</span>
      </p>
    );
  }
  const bySeverity = ORDER.map((s) => [s, warnings.filter((w) => w.severity === s).length] as const).filter(([, c]) => c > 0);
  return (
    <details className="card evidence dq screen-only" data-testid="data-quality">
      <summary>
        <span className="dq-count">{n} warning{n === 1 ? "" : "s"}</span>
        <span className="dq-chips">
          {bySeverity.map(([s, c]) => (
            <span key={s} className={`chip sev sev-${s}`} title={`${c} ${WORD[s][c === 1 ? 0 : 1]}`}>
              <span aria-hidden="true" className="sev-glyph">{s === "error" ? "✕" : s === "warning" ? "!" : "i"}</span> {c} {WORD[s][c === 1 ? 0 : 1]}
            </span>
          ))}
        </span>
        <span className="muted small">about your uploaded data. Click to {n > 0 ? "read them" : "see the notes"}.</span>
      </summary>
      {n > 0 && (
        <ul className="dq-list">
          {warnings.map((w, i) => (
            <li key={`${w.code}-${i}`}>
              <SeverityBadge severity={w.severity} /> <strong>{w.code}</strong> <span>{w.message}</span>
              <span className="muted small dq-meta">
                {w.issues != null && ` ${fmtInt(w.issues)} case${w.issues === 1 ? "" : "s"}`}
                {w.rows_affected != null && `, ${fmtInt(w.rows_affected)} row${w.rows_affected === 1 ? "" : "s"} affected`}
                {w.handling ? ` · ${handlingText(w.handling)}` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
      {caveats.length > 0 && (
        <>
          <h3 className="math-h">Things to keep in mind</h3>
          <ul className="dq-list">
            {caveats.map((c) => <li key={c.id}>{c.text}</li>)}
          </ul>
        </>
      )}
    </details>
  );
}
