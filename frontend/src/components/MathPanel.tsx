import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "../api";
import { NA, NA_ROI_REASON, formatValue } from "../lib/format";
import { useAsync, type AsyncState } from "../lib/useAsync";
import type { FactInput, FactMath, Metric, Unit } from "../types";
import { ErrorState, Skeleton } from "./States";

// ---------- contexts ----------
interface MathCtx {
  stack: string[];
  /** open the panel on a fact (replaces any current drill-down) */
  open: (factId: string) => void;
  /** drill into an input of the fact currently shown */
  drill: (factId: string) => void;
  back: () => void;
  close: () => void;
}
const MathContext = createContext<MathCtx | null>(null);
/** The run whose facts the panel should fetch. Set by the run screens. */
export const RunContext = createContext<string | null>(null);

export function MathProvider({ children }: { children: ReactNode }) {
  const [stack, setStack] = useState<string[]>([]);
  const opener = useRef<HTMLElement | null>(null);

  const open = useCallback((factId: string) => {
    setStack((s) => {
      if (s.length === 0) opener.current = document.activeElement as HTMLElement | null;
      return [factId];
    });
  }, []);
  const drill = useCallback((factId: string) => setStack((s) => [...s, factId]), []);
  const back = useCallback(() => setStack((s) => s.slice(0, -1)), []);
  const close = useCallback(() => {
    setStack([]);
    // return focus to whatever opened the panel
    const el = opener.current;
    window.setTimeout(() => el?.focus?.(), 0);
  }, []);

  // close on navigation
  useEffect(() => {
    const on = () => setStack([]);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  const value = useMemo(() => ({ stack, open, drill, back, close }), [stack, open, drill, back, close]);
  return <MathContext.Provider value={value}>{children}</MathContext.Provider>;
}

export function useMath(): MathCtx {
  const c = useContext(MathContext);
  if (!c) throw new Error("useMath must be used inside <MathProvider>");
  return c;
}

// ---------- Num: any number with a fact id as a button that opens show-the-math ----------
export function FactNum({ factId, label, value, unit, className = "", naReason }: {
  factId: string; label: string; value: number | null; unit: Unit; className?: string;
  /** why the number is missing (shown as a tooltip when value is null) */
  naReason?: string;
}) {
  const { open } = useMath();
  const text = formatValue(value, unit);
  // A missing number is plain text, never a math button: there is nothing to show the math for.
  if (value == null || Number.isNaN(value)) {
    const why = naReason ?? (unit === "ratio" ? NA_ROI_REASON : "not available for this data");
    return <span className={`na ${className}`} title={`${label}: ${why}`} aria-label={`${label}: ${NA} (${why})`}>{NA}</span>;
  }
  return (
    <button
      type="button"
      className={`num ${className}`}
      onClick={(e) => {
        e.stopPropagation();
        open(factId);
      }}
      aria-haspopup="dialog"
      aria-label={`${label}: ${text}. Show the math`}
      title={`${label}: show the math`}
      data-fact-id={factId}
    >
      {text}
    </button>
  );
}

/** A Metric from the API. */
export function Num({ metric, className = "", naReason }: { metric: Metric; className?: string; naReason?: string }) {
  return <FactNum factId={metric.fact_id} label={metric.label} value={metric.value} unit={metric.unit} className={className} naReason={naReason} />;
}

/** A chip that opens a fact by id (evidence links). */
export function FactChip({ factId }: { factId: string }) {
  const { open } = useMath();
  return (
    <button type="button" className="fact-chip" onClick={() => open(factId)} aria-haspopup="dialog" title="Show the math" data-fact-id={factId}>
      <span aria-hidden="true">&#8721;</span> {factId}
    </button>
  );
}

// ---------- the drawer ----------
function InputRow({ input }: { input: FactInput }) {
  const { drill } = useMath();
  const text = formatValue(input.value, input.unit as Unit);
  return (
    <tr>
      <th scope="row">{input.name}</th>
      <td className="r">
        {input.fact_id ? (
          <button type="button" className="num" onClick={() => drill(input.fact_id as string)} aria-label={`${input.name}: ${text}. Drill into its math`} title="Drill into this input">
            {text}
          </button>
        ) : (
          <span title="Raw input with no further breakdown">{text}</span>
        )}
      </td>
    </tr>
  );
}

function MathBody({ state }: { state: AsyncState<FactMath> }) {
  if (state.status === "loading") return <Skeleton rows={6} label="Loading the math" />;
  if (state.status === "error") return <ErrorState error={state.error} onRetry={state.reload} title="Could not load the math" />;
  const f = state.data!;
  return (
    <div data-testid="math-body">
      <p className="math-value" aria-label={`Value ${formatValue(f.value, f.unit)}`}>
        {formatValue(f.value, f.unit)}
      </p>
      <h3 className="math-h">Formula</h3>
      <p className="formula">{f.formula}</p>
      <h3 className="math-h">Inputs</h3>
      {f.inputs.length === 0 ? (
        <p className="muted">No further inputs: this value is a count taken directly from the data.</p>
      ) : (
        <div className="inputs-scroll">
          <table className="math-table">
            <tbody>
              {f.inputs.map((i, idx) => (
                <InputRow key={`${i.name}-${idx}`} input={i} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h3 className="math-h">Steps</h3>
      {f.steps.length === 0 ? (
        <p className="muted">No worked steps were provided for this value.</p>
      ) : (
        <ol className="steps">
          {f.steps.map((s, i) => (
            <li key={i}>{s}</li>
          ))}
        </ol>
      )}
      <p className="muted small">
        Fact id: <code>{f.fact_id}</code>
      </p>
    </div>
  );
}

const FOCUSABLE = 'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';

/** Right-hand drawer (modal dialog). Render it once per run screen. */
export function MathPanel() {
  const { stack } = useMath();
  const runId = useContext(RunContext);
  if (stack.length === 0) return null;
  return <OpenPanel runId={runId} factId={stack[stack.length - 1]} />;
}

const noRun = () => Promise.reject(new Error("No run selected"));

function OpenPanel({ runId, factId }: { runId: string | null; factId: string }) {
  const { stack, back, close } = useMath();
  const ref = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const state = useAsync<FactMath>(() => (runId ? api.getFact(runId, factId) : noRun()), [runId, factId]);

  useEffect(() => {
    closeRef.current?.focus();
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        close();
      } else if (e.key === "Tab" && ref.current) {
        const els = Array.from(ref.current.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => !el.hasAttribute("disabled"));
        if (!els.length) return;
        const first = els[0];
        const last = els[els.length - 1];
        const active = document.activeElement;
        if (e.shiftKey && (active === first || !ref.current.contains(active))) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && (active === last || !ref.current.contains(active))) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [close]);

  const title = state.status === "success" ? state.data!.label : state.status === "loading" ? "Loading..." : "Fact";
  return (
    <div className="drawer-backdrop" onMouseDown={(e) => e.target === e.currentTarget && close()}>
      <div ref={ref} className="drawer" role="dialog" aria-modal="true" aria-labelledby="math-title" data-testid="math-panel">
        <header className="drawer-head">
          <div>
            <p className="eyebrow">Show the math</p>
            <h2 id="math-title" className="drawer-title">
              {title}
            </h2>
          </div>
          <div className="drawer-actions">
            {stack.length > 1 && (
              <button type="button" className="btn btn-small" onClick={back}>
                &larr; Back
              </button>
            )}
            <button ref={closeRef} type="button" className="btn btn-small" onClick={close} aria-label="Close the math panel">
              Close
            </button>
          </div>
        </header>
        {stack.length > 1 && (
          <p className="muted small crumbs" aria-label="Drill-down path">
            {stack.map((s, i) => (
              <span key={i}>
                {i > 0 && " \u203A "}
                {shortId(s)}
              </span>
            ))}
          </p>
        )}
        <div className="drawer-body">
          <MathBody state={state} />
        </div>
      </div>
    </div>
  );
}

const shortId = (id: string) => (id.length > 34 ? `${id.slice(0, 31)}...` : id);
