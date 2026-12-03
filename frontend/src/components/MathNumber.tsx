// A number on the Scorecard page: a real button that opens the show-the-math drawer for its fact. A missing value (null) or a
// value without a fact id is plain text with a tooltip, never a math link.
import type { ReactNode } from "react";
import { NA } from "../lib/format";
import { useMath } from "./MathPanel";

export function MathNumber({ factId, value, text, label, na = NA, naReason, className = "" }: {
  factId: string | undefined;
  value: number | null | undefined;
  /** the formatted number, e.g. "25.3%" */
  text: string;
  /** what the number is, e.g. "lift": used for the aria-label "Show the math for lift 25.3%" */
  label: string;
  /** what to show instead of a missing number */
  na?: ReactNode;
  /** tooltip for a missing number */
  naReason?: string;
  className?: string;
}) {
  const { open } = useMath();
  if (value == null || Number.isNaN(value)) {
    const why = naReason ?? "not available for this data";
    return <span className={`na ${className}`} title={`${label}: ${why}`}>{na}</span>;
  }
  if (!factId) return <span className={className} title={`${label}: no math available`}>{text}</span>;
  return (
    <button
      type="button"
      className={`num ${className}`}
      onClick={(e) => {
        e.stopPropagation();
        open(factId);
      }}
      aria-haspopup="dialog"
      aria-label={`Show the math for ${label} ${text}`}
      title={`${label}: show the math`}
      data-fact-id={factId}
    >
      {text}
    </button>
  );
}
