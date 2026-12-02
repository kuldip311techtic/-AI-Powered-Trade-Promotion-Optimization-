import type { Confidence, Severity, Verdict } from "../types";

const VERDICT_GLYPH: Record<Verdict, string> = { Strong: "▲", Profitable: "●", Loser: "▼" };

/** Verdict chip: glyph + text + colour (never colour only). Colour-blind-safe blue / grey / orange. */
export function VerdictChip({ verdict }: { verdict: Verdict | string }) {
  const v = verdict as Verdict;
  return (
    <span className={`chip verdict verdict-${String(verdict).toLowerCase()}`}>
      <span aria-hidden="true">{VERDICT_GLYPH[v] ?? "○"}</span> {verdict}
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
