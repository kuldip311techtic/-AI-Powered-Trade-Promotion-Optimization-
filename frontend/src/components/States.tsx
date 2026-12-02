import type { ReactNode } from "react";
import type { AsyncState } from "../lib/useAsync";
import { ApiError } from "../errors";

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <span className="spinner-wrap" role="status">
      <span className="spinner" aria-hidden="true" />
      <span className="sr-only">{label}</span>
    </span>
  );
}

/** Generic skeleton: `rows` grey bars. */
export function Skeleton({ rows = 4, height = 16, label = "Loading" }: { rows?: number; height?: number; label?: string }) {
  return (
    <div className="skeleton" role="status" aria-busy="true" data-testid="loading">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="skeleton-bar" style={{ height, width: `${100 - ((i * 13) % 35)}%` }} aria-hidden="true" />
      ))}
    </div>
  );
}

export function SkeletonTiles({ n = 4 }: { n?: number }) {
  return (
    <div className="tiles" role="status" aria-busy="true" data-testid="loading">
      <span className="sr-only">Loading</span>
      {Array.from({ length: n }, (_, i) => (
        <div key={i} className="tile" aria-hidden="true">
          <div className="skeleton-bar" style={{ height: 12, width: "60%" }} />
          <div className="skeleton-bar" style={{ height: 30, width: "80%", marginTop: 10 }} />
        </div>
      ))}
    </div>
  );
}

/** Placeholder cards shaped like recommendation cards. */
export function SkeletonCards({ n = 6 }: { n?: number }) {
  return (
    <div className="rec-grid" role="status" aria-busy="true" data-testid="loading">
      <span className="sr-only">Loading</span>
      {Array.from({ length: n }, (_, i) => (
        <div key={i} className="skeleton-card" aria-hidden="true">
          <div className="skeleton-bar" style={{ height: 14, width: "45%" }} />
          <div className="skeleton-bar" style={{ height: 22, width: "90%" }} />
          <div className="skeleton-bar" style={{ height: 14, width: "100%" }} />
          <div className="skeleton-bar" style={{ height: 14, width: "70%" }} />
        </div>
      ))}
    </div>
  );
}

/** Page title area: h1, optional one-line description and a right-hand slot. */
export function PageHead({ title, sub, meta, aside }: { title: string; sub?: ReactNode; meta?: ReactNode; aside?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {sub && <p className="sub">{sub}</p>}
        {meta && <div className="meta">{meta}</div>}
      </div>
      {aside}
    </div>
  );
}

export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="state state-empty" data-testid="empty">
      <div className="state-icon" aria-hidden="true">
        &#9707;
      </div>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

export function ErrorState({ error, onRetry, title = "Something went wrong" }: { error: Error | undefined; onRetry?: () => void; title?: string }) {
  const status = error instanceof ApiError && error.status ? ` (HTTP ${error.status})` : "";
  return (
    <div className="state state-error" role="alert" data-testid="error">
      <div className="state-icon" aria-hidden="true">
        !
      </div>
      <h3>
        {title}
        {status}
      </h3>
      <p>{error?.message ?? "Unknown error"}</p>
      {onRetry && (
        <button type="button" className="btn" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}

interface BoundaryProps<T> {
  state: AsyncState<T>;
  isEmpty?: (d: T) => boolean;
  empty?: ReactNode;
  skeleton?: ReactNode;
  errorTitle?: string;
  children: (d: T) => ReactNode;
}

/** Renders loading skeleton, error with retry, empty state, or the data. */
export function AsyncBoundary<T>({ state, isEmpty, empty, skeleton, errorTitle, children }: BoundaryProps<T>) {
  if (state.status === "loading") return <>{skeleton ?? <Skeleton rows={5} />}</>;
  if (state.status === "error") return <ErrorState error={state.error} onRetry={state.reload} title={errorTitle} />;
  const data = state.data as T;
  if (isEmpty?.(data)) return <>{empty}</>;
  return <>{children(data)}</>;
}
