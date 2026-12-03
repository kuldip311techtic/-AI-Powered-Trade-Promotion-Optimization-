import type { Confidence, Severity, Verdict } from "../types";

// Known labels get a glyph; any other label (the backend sends a free string) still renders, with a neutral glyph.
const VERDICT_GLYPH: Record<string, string> = {
  Strong: "▲", Profitable: "●", Loser: "▼",
  Worked: "▲", "Broke even": "●", "Lost money": "▼", "n/a": "–",
};
const VERDICT_TITLE: Record<string, string> = {
  "n/a": "No verdict: ROI could not be calculated (usually needs margin data)",
};
/** CSS class suffix: lower case, non-letters become "-" ("Lost money" -> "lost-money", "n/a" -> "n-a"). */
export const verdictClass = (v: string): string => v.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

/** Verdict chip: glyph + text + colour (never colour only). Classic: blue / grey / orange. Scorecard: green / amber / red / grey. */
export function VerdictChip({ verdict, label }: { verdict: Verdict | string; /** text to show instead of the verdict string (e.g. "Not rated" for "n/a") */ label?: string }) {
  const v = String(verdict);
  return (
    <span className={`chip verdict verdict-${verdictClass(v)}`} title={VERDICT_TITLE[v]}>
      <span aria-hidden="true">{VERDICT_GLYPH[v] ?? "○"}</span> {label ?? v}
    </span>
  );
}

const CONF_GLYPH: Record<Confidence, string> = { High: "◆◆◆", Medium: "◆◆◇", Low: "◆◇◇" };
export function ConfidenceBadge({ confidence }: { confidence: Confidence }) {
  return (
    <span className={`chip conf conf-${confidence.toLowerCase()}`} title={confidence === "Low" ? "Low evidence: fewer than 2 events" : `${confidence} confidence`}>
      <span aria-hidden="true">{CONF_GLYPH[confidence]}</span> {confidence} confidence
    </span>
  );
}

export function SourceBadge({ source }: { source: "llm" | "template" | string }) {
  return source === "template" ? (
    <span className="chip src-template" title="Text produced from a fixed template, not by the language model">
      Template
    </span>
  ) : (
    <span className="chip src-llm" title="Written by the language model from the cited facts">
      AI-written
    </span>
  );
}

export function GroundingBadge({ ok }: { ok: boolean }) {
  return ok ? (
    <span className="chip ground-ok" title="Every number and name in this text matches a cited fact">
      <span aria-hidden="true">&#10003;</span> Grounded
    </span>
  ) : (
    <span className="chip ground-bad" title="The grounding checker found a mismatch">
      <span aria-hidden="true">&#9888;</span> Grounding check failed
    </span>
  );
}

const SEV_GLYPH: Record<Severity, string> = { error: "✕", warning: "!", info: "i" };
export function SeverityBadge({ severity }: { severity: Severity }) {
  return (
    <span className={`chip sev sev-${severity}`}>
      <span aria-hidden="true" className="sev-glyph">
        {SEV_GLYPH[severity]}
      </span>{" "}
      {severity}
    </span>
  );
}

export const RULE_NAMES: Record<string, string> = {
  R1: "Stop",
  R2: "Scale",
  R3: "Change tactic",
  R4: "Reduce depth",
  R5: "Cannibalization",
  R6: "Re-time",
};

/** Plain-language rule tag ("Change tactic"); the rule code is secondary (tooltip). */
export function RuleTag({ rule }: { rule: string }) {
  return (
    <span className="rule-tag" title={`Rule ${rule}`}>
      {RULE_NAMES[rule] ?? "Action"}
    </span>
  );
}

export function RuleChip({ rule }: { rule: string }) {
  return <span className="chip rule">{rule}</span>;
}
export function ActionChip({ rule }: { rule: string }) {
  return <span className="chip action">{RULE_NAMES[rule] ?? "Action"}</span>;
}

export function StatusBadge({ status }: { status: string }) {
  const kind = status === "completed" || status === "validated" ? "ok" : status === "failed" ? "bad" : "warn";
  const glyph = kind === "ok" ? "✓" : kind === "bad" ? "✕" : "…";
  return (
    <span className={`chip status status-${kind}`}>
      <span aria-hidden="true">{glyph}</span> {status.replace(/_/g, " ")}
    </span>
  );
}
