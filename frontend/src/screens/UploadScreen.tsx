import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import { api } from "../api";
import { SeverityBadge, StatusBadge } from "../components/Badges";
import { AsyncBoundary, EmptyState, ErrorState, PageHead, Skeleton, SkeletonTiles, Spinner } from "../components/States";
import { fmtBytes, fmtDate, fmtInt } from "../lib/format";
import { Link, navigate, paths } from "../lib/router";
import { useIsScorecard } from "../lib/mode";
import { useAsync } from "../lib/useAsync";
import { invalidateRuns } from "../lib/useRuns";
import type { DatasetDetail, Issue, RunOut, Severity } from "../types";

const MAX_BYTES = 50 * 1024 * 1024;
const FILE_RE = /\.(csv|xlsx|xls)$/i;
const BOOK_RE = /\.(xlsx|xls)$/i;

export function validateFiles(files: File[]): string | null {
  if (files.length === 0) return "Choose three CSV/XLSX files, or one workbook with three sheets.";
  const bad = files.find((f) => !FILE_RE.test(f.name));
  if (bad) return `"${bad.name}" is not a CSV or XLSX file.`;
  const total = files.reduce((a, f) => a + f.size, 0);
  if (total > MAX_BYTES) return `Total size ${fmtBytes(total)} is over the 50 MB limit.`;
  if (files.length === 1 && !BOOK_RE.test(files[0].name)) return "One file must be an Excel workbook with three sheets (sales, promotions, products). Otherwise upload three CSV files.";
  if (files.length !== 1 && files.length !== 3) return `You chose ${files.length} files. Upload exactly three files (sales, promotions, products) or one workbook.`;
  return null;
}

// ---------------- drop zone ----------------
/** Best guess of what a file holds, from its name only (the server does the real recognising). */
export function guessFileKind(name: string): { label: string; known: boolean } {
  const n = name.toLowerCase();
  if (BOOK_RE.test(n)) return { label: "Workbook", known: true };
  if (/sale|sell|pos|transaction|weekly/.test(n)) return { label: "Sales", known: true };
  if (/promo|event|deal|trade|campaign/.test(n)) return { label: "Promotions", known: true };
  if (/product|sku|item|catalog|master/.test(n)) return { label: "Products", known: true };
  return { label: "Type not recognised", known: false };
}

function fixHint(files: File[]): string {
  if (files.some((f) => !FILE_RE.test(f.name))) return "Remove the file that is not a CSV or Excel file.";
  if (files.reduce((a, f) => a + f.size, 0) > MAX_BYTES) return "Remove a file or split the data so the total is under 50 MB.";
  if (files.length === 1) return "Add the other two CSV files, or choose an Excel workbook (.xlsx) that has all three sheets.";
  if (files.length > 3) return `Remove ${files.length - 3} file${files.length - 3 === 1 ? "" : "s"} with the x buttons below so that exactly three remain.`;
  if (files.length === 2) return "Add one more file so you have sales, promotions and products.";
  return "Choose the files again.";
}

const STEPS = ["Upload", "Check", "Run", "Results"];
function Stepper({ current }: { current: number }) {
  return (
    <ol className="stepper" aria-label="Progress" data-testid="stepper">
      {STEPS.map((s, i) => {
        const n = i + 1;
        const state = n < current ? "done" : n === current ? "current" : "todo";
        return (
          <li key={s} className={state} aria-current={state === "current" ? "step" : undefined}>
            <span className="step-dot" aria-hidden="true">{state === "done" ? "✓" : n}</span>
            <span>
              {s}
              <span className="sr-only">{state === "done" ? " (done)" : state === "current" ? " (current step)" : ""}</span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function DropZone() {
  const [files, setFiles] = useState<File[]>([]);
  const [name, setName] = useState("");
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const problem = files.length > 0 ? validateFiles(files) : null;

  const add = (list: FileList | File[]) => {
    setError(null);
    const incoming = Array.from(list); // snapshot: the input's FileList is live and cleared below
    setFiles((cur) => {
      const merged = [...cur];
      incoming.forEach((f) => {
        if (!merged.some((m) => m.name === f.name && m.size === f.size)) merged.push(f);
      });
      return merged;
    });
    if (inputRef.current) inputRef.current.value = ""; // lets the same file be chosen again after removing it
  };
  const remove = (f: File) => {
    setError(null);
    setFiles((cur) => cur.filter((x) => x !== f));
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    if (e.dataTransfer.files.length) add(e.dataTransfer.files);
  };
  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const d = await api.uploadDataset(files, name || undefined);
      navigate(paths.upload(d.id));
    } catch (e) {
      setError(e instanceof Error ? e : new Error(String(e)));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card" aria-labelledby="upload-h">
      <h2 id="upload-h">Upload your data</h2>
      <p className="muted">Three CSV/XLSX files (sales, promotions, products) or one workbook with three sheets. Up to 50 MB in total. Nothing is computed until you click Run analysis.</p>
      <label
        className={`dropzone ${over ? "over" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
      >
        <input
          ref={inputRef}
          type="file"
          className="sr-only-input"
          multiple
          accept=".csv,.xlsx,.xls"
          data-testid="file-input"
          onChange={(e) => e.target.files && add(e.target.files)}
        />
        <span className="dz-icon" aria-hidden="true">&#8683;</span>
        <span className="dz-title">Drag and drop files here</span>
        <span className="muted">or click to choose files (CSV, XLSX). You can add files one at a time.</span>
      </label>

      {files.length > 0 && (
        <ul className="file-list" aria-label="Selected files">
          {files.map((f) => {
            const kind = guessFileKind(f.name);
            const notData = !FILE_RE.test(f.name);
            return (
              <li key={f.name + f.size} className="file-row">
                <span className="fname" title={f.name}>{f.name}</span>
                <span className={`chip ${notData ? "ground-bad" : kind.known ? "src-llm" : "low-ev"}`}>{notData ? "Not a CSV or Excel file" : kind.label}</span>
                <span className="muted small nowrap">{fmtBytes(f.size)}</span>
                <button type="button" className="x" onClick={() => remove(f)} aria-label={`Remove ${f.name}`} title="Remove this file">&times;</button>
              </li>
            );
          })}
        </ul>
      )}
      {problem && (
        <div className="file-problem" role="alert" data-testid="file-problem">
          <span className="fp-icon" aria-hidden="true">!</span>
          <div>
            <p className="field-error" data-testid="file-error">{problem}</p>
            <p className="fp-fix">How to fix: {fixHint(files)}</p>
          </div>
        </div>
      )}
      <div className="row gap">
        <label className="field">
          <span>Dataset name (optional)</span>
          <input type="text" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. dev workbook" />
        </label>
        <button type="button" className="btn btn-primary" disabled={busy || files.length === 0 || validateFiles(files) !== null} onClick={submit}>
          {busy ? (
            <>
              <Spinner label="Uploading" /> Uploading and validating...
            </>
          ) : (
            "Upload and validate"
          )}
        </button>
      </div>
      {error && <ErrorState error={error} onRetry={submit} title="Upload failed" />}
    </section>
  );
}

// ---------------- mapping ----------------
const HOW: Record<string, string> = {
  alias: "known alias",
  saved: "saved mapping",
  fuzzy: "name similarity",
  exact: "exact name",
  none: "no suggestion",
  manual: "chosen by you",
};

type Draft = Record<string, Record<string, string>>;

function draftFrom(d: DatasetDetail): Draft {
  const out: Draft = {};
  Object.entries(d.mapping).forEach(([file, rows]) => {
    out[file] = {};
    rows.forEach((r) => (out[file][r.canonical] = r.source_column ?? ""));
  });
  return out;
}

function MappingSection({ dataset, draft, setDraft, dirty, busy, error, onRevalidate }: {
  dataset: DatasetDetail; draft: Draft; setDraft: (d: Draft) => void; dirty: boolean; busy: boolean; error: Error | null; onRevalidate: () => void;
}) {
  const files = Object.keys(dataset.mapping);
  return (
    <section className="card" aria-labelledby="map-h">
      <div className="row between">
        <h2 id="map-h">Column mapping</h2>
        <button type="button" className={`btn ${dirty ? "btn-primary" : ""}`} onClick={onRevalidate} disabled={busy}>
          {busy ? "Re-validating..." : "Re-validate"}
        </button>
      </div>
      <p className="muted">Check that each canonical column points at the right column in your file. Change a dropdown if not, then click Re-validate.{dirty && <strong> You have unsaved mapping changes.</strong>}</p>
      {error && <ErrorState error={error} onRetry={onRevalidate} title="Re-validation failed" />}
      {files.length === 0 && <EmptyState title="No mapping returned">The server did not return a column mapping for this dataset.</EmptyState>}
      {files.map((file) => {
        const rows = dataset.mapping[file];
        const unmapped = dataset.unmapped_source_columns[file] ?? [];
        const used = rows.map((r) => r.source_column).filter(Boolean) as string[];
        const options = [...new Set([...used, ...unmapped])];
        return (
          <div key={file} className="map-file">
            <h3 className="cap">{file} file</h3>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Canonical column</th>
                    <th scope="col">Required</th>
                    <th scope="col">Source column in your file</th>
                    <th scope="col" className="r">Match score</th>
                    <th scope="col">How suggested</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    const val = draft[file]?.[r.canonical] ?? "";
                    const missing = r.required && !val;
                    const id = `map-${file}-${r.canonical}`;
                    return (
                      <tr key={r.canonical} className={missing ? "row-bad" : ""}>
                        <th scope="row">
                          <label htmlFor={id}>
                            <code>{r.canonical}</code>
                          </label>
                        </th>
                        <td>{r.required ? <span className="chip req">Required</span> : <span className="muted">Optional</span>}</td>
                        <td>
                          <select
                            id={id}
                            value={val}
                            onChange={(e) => setDraft({ ...draft, [file]: { ...draft[file], [r.canonical]: e.target.value } })}
                            aria-invalid={missing}
                          >
                            <option value="">{r.required ? "Not mapped (required)" : "Not mapped"}</option>
                            {[...new Set([...options, ...(val ? [val] : [])])].map((o) => (
                              <option key={o} value={o}>
                                {o}
                              </option>
                            ))}
                          </select>
                          {missing && <span className="field-error inline"> Required</span>}
                        </td>
                        <td className="r">{r.source_column ? `${Math.round(r.score * 100)}%` : "-"}</td>
                        <td>{HOW[r.suggested_by] ?? r.suggested_by}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {unmapped.length > 0 && (
              <p className="muted small">
                Columns in your file that are not mapped: {unmapped.map((u) => (<code key={u} className="tag">{u}</code>))}
              </p>
            )}
          </div>
        );
      })}
    </section>
  );
}

// ---------------- validation report ----------------
const SEVERITIES: Severity[] = ["error", "warning", "info"];
const SEV_HELP: Record<Severity, string> = {
  error: "Row excluded",
  warning: "Row fixed or kept with a flag",
  info: "Flag only, no data change",
};

function IssueTable({ issues }: { issues: Issue[] }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th scope="col">Code</th>
            <th scope="col">Message</th>
            <th scope="col">Fix applied</th>
            <th scope="col">File</th>
            <th scope="col">Locator</th>
            <th scope="col" className="r">Rows affected</th>
          </tr>
        </thead>
        <tbody>
          {issues.map((i, idx) => (
            <tr key={`${i.code}-${idx}`}>
              <td><code className="code">{i.code}</code></td>
              <td>{i.message}</td>
              <td>{i.fix}</td>
              <td>{i.file}</td>
              <td><code className="loc">{i.locator}</code></td>
              <td className="r">{fmtInt(i.rows_affected)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ValidationReport({ issues }: { issues: Issue[] }) {
  return (
    <section className="card" aria-labelledby="val-h">
      <h2 id="val-h">Validation report</h2>
      {issues.length === 0 ? (
        <EmptyState title="No validation issues found">Every row passed checks V1 to V13. Nothing was fixed, flagged or excluded.</EmptyState>
      ) : (
        SEVERITIES.map((sev) => {
          const list = issues.filter((i) => i.severity === sev);
          if (!list.length) return null;
          return (
            <div key={sev} className="sev-group">
              <h3>
                <SeverityBadge severity={sev} /> {list.length} {sev === "info" ? "info" : sev === "error" ? (list.length === 1 ? "error" : "errors") : list.length === 1 ? "warning" : "warnings"}
                <span className="muted small"> &middot; {SEV_HELP[sev]}</span>
              </h3>
              <IssueTable issues={list} />
            </div>
          );
        })
      )}
    </section>
  );
}

// ---------------- reconciliation ----------------
function Reconciliation({ dataset }: { dataset: DatasetDetail }) {
  const entries = Object.entries(dataset.row_accounting);
  return (
    <section className="card" aria-labelledby="rec-h">
      <h2 id="rec-h">Row reconciliation</h2>
      <p className="muted">Every input row is either loaded or excluded: input = loaded + excluded. No row is dropped silently.</p>
      {entries.length === 0 ? (
        <EmptyState title="Reconciliation not available yet">Row counts appear once the required columns are mapped and the data is validated.</EmptyState>
      ) : (
        <div className="table-wrap">
          <table className="table" data-testid="recon-table">
            <thead>
              <tr>
                <th scope="col">File</th>
                <th scope="col" className="r">Input rows</th>
                <th scope="col" className="r">Loaded</th>
                <th scope="col" className="r">Excluded</th>
                <th scope="col">Check</th>
              </tr>
            </thead>
            <tbody>
              {entries.map(([file, a]) => {
                const ok = a.input === a.loaded + a.excluded;
                return (
                  <tr key={file} className={ok ? "" : "row-bad"} data-testid={`recon-${file}`}>
                    <th scope="row" className="cap">{file}</th>
                    <td className="r">{fmtInt(a.input)}</td>
                    <td className="r">{fmtInt(a.loaded)}</td>
                    <td className="r">{fmtInt(a.excluded)}</td>
                    <td>
                      {ok ? (
                        <span className="chip ground-ok"><span aria-hidden="true">&#10003;</span> {fmtInt(a.input)} = {fmtInt(a.loaded)} + {fmtInt(a.excluded)}</span>
                      ) : (
                        <span className="chip ground-bad" role="alert">
                          <span aria-hidden="true">&#9888;</span> Does not add up: {fmtInt(a.loaded)} + {fmtInt(a.excluded)} = {fmtInt(a.loaded + a.excluded)}, input is {fmtInt(a.input)} ({fmtInt(Math.abs(a.input - a.loaded - a.excluded))} rows unaccounted for)
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

// ---------------- run ----------------
function RunPanel({ dataset, dirty }: { dataset: DatasetDetail; dirty: boolean }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [run, setRun] = useState<RunOut | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const validated = dataset.status === "validated";
  const reconOk = Object.values(dataset.row_accounting).every((a) => a.input === a.loaded + a.excluded);
  const can = validated && !dirty && !busy && !run;
  const go = async () => {
    setBusy(true);
    setError(null);
    try {
      const done = await api.createRun(dataset.id);
      invalidateRuns();
      if (mounted.current) {
        setRun(done);
        navigate(paths.overview(done.id)); // go straight to the results
      }
    } catch (e) {
      if (mounted.current) setError(e instanceof Error ? e : new Error(String(e)));
    } finally {
      if (mounted.current) setBusy(false);
    }
  };
  return (
    <section className="card" aria-labelledby="run-h">
      <h2 id="run-h">Run analysis</h2>
      <p className="muted">Nothing is computed until you click this button. The analysis runs on the validated dataset and opens the Overview when it finishes.</p>
      <div className="row gap">
        <button type="button" className="btn btn-primary" disabled={!can} onClick={go}>
          {busy ? (
            <>
              <Spinner label="Running" /> Running analysis...
            </>
          ) : (
            "Run analysis"
          )}
        </button>
        {!validated && <span className="muted">Disabled: the dataset is "{dataset.status.replace(/_/g, " ")}", not validated.</span>}
        {validated && dirty && <span className="muted">Disabled: re-validate your mapping changes first.</span>}
        {validated && !reconOk && <span className="field-error inline">Warning: row reconciliation does not add up.</span>}
      </div>
      {busy && (
        <div className="progress-box" role="status" data-testid="run-progress">
          <div className="progress-track" aria-hidden="true"><span /></div>
          <p><strong>Analysing...</strong> <span className="muted">This can take up to a minute when the AI narrative is on. Please keep this page open.</span></p>
        </div>
      )}
      {error && <ErrorState error={error} onRetry={go} title="Run failed" />}
      {run && (
        <div className="success" role="status" data-testid="run-done">
          <strong>Analysis complete</strong> for {run.dataset_name}: {fmtInt(run.n_events)} events in {run.duration_s?.toFixed(1)} s.{" "}
          <Link to={paths.overview(run.id)} className="btn btn-primary btn-small">
            View Overview
          </Link>
        </div>
      )}
    </section>
  );
}

// ---------------- dataset page ----------------
function DatasetView({ datasetId }: { datasetId: string }) {
  const state = useAsync(() => api.getDataset(datasetId), [datasetId]);
  const [draft, setDraft] = useState<Draft>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const dataset = state.data;

  useEffect(() => {
    if (dataset) setDraft(draftFrom(dataset));
  }, [dataset]);

  const dirty = useMemo(() => {
    if (!dataset) return false;
    const base = draftFrom(dataset);
    return Object.keys(base).some((f) => Object.keys(base[f]).some((c) => (draft[f]?.[c] ?? "") !== base[f][c]));
  }, [dataset, draft]);
  // 1 Upload is done once a dataset exists; 2 Check until it is validated and the mapping is saved; 3 Run (also while running)
  const step = !dataset || dataset.status !== "validated" || dirty ? 2 : 3;

  const revalidate = useCallback(async () => {
    if (!dataset) return;
    setBusy(true);
    setError(null);
    const mapping: Record<string, Record<string, string>> = {};
    Object.entries(draft).forEach(([f, cols]) => {
      mapping[f] = {};
      Object.entries(cols).forEach(([c, s]) => s && (mapping[f][c] = s));
    });
    try {
      state.setData(await api.putMapping(dataset.id, { mapping }));
    } catch (e) {
      setError(e instanceof Error ? e : new Error(String(e)));
    } finally {
      setBusy(false);
    }
  }, [dataset, draft, state]);

  return (
    <AsyncBoundary
      state={state}
      errorTitle="Could not load the dataset"
      skeleton={<><Stepper current={2} /><SkeletonTiles n={4} /><Skeleton rows={8} /></>}
    >
      {(d) => (
        <>
          <section className="card">
            <Stepper current={step} />
          </section>
          <section className="card">
            <div className="row between">
              <div>
                <h2>{d.name}</h2>
                <p className="muted">Uploaded {fmtDate(d.created_at)} &middot; <StatusBadge status={d.status} /></p>
              </div>
              <Link to={paths.upload()} className="btn">Upload another dataset</Link>
            </div>
            {d.summary ? (
              <dl className="facts" data-testid="dataset-summary">
                <div><dt>SKUs</dt><dd>{fmtInt(d.summary.n_skus)}</dd></div>
                <div><dt>Retailers</dt><dd>{fmtInt(d.summary.n_retailers)}</dd></div>
                <div><dt>Events</dt><dd>{fmtInt(d.summary.n_events)}</dd></div>
                <div><dt>Weeks</dt><dd>{fmtInt(d.summary.n_weeks)}</dd></div>
                <div><dt>Date range</dt><dd>{fmtDate(d.summary.week_min)} to {fmtDate(d.summary.week_max)}</dd></div>
              </dl>
            ) : (
              <p className="muted">No summary yet: finish the column mapping below.</p>
            )}
          </section>
          <MappingSection dataset={d} draft={draft} setDraft={setDraft} dirty={dirty} busy={busy} error={error} onRevalidate={revalidate} />
          <ValidationReport issues={d.issues} />
          <Reconciliation dataset={d} />
          <RunPanel dataset={d} dirty={dirty} />
        </>
      )}
    </AsyncBoundary>
  );
}

export function UploadScreen({ datasetId }: { datasetId?: string }) {
  const scorecard = useIsScorecard();
  return (
    <div className="stack">
      <PageHead title="Upload and validate" sub="Load your sales, promotion and product data, check the validation report, then run the analysis." />
      {datasetId ? (
        <DatasetView key={datasetId} datasetId={datasetId} />
      ) : (
        <>
          <section className="card"><Stepper current={1} /></section>
          <DropZone />
          <EmptyState title="No dataset yet">Upload your files above to see the column mapping, validation report and row reconciliation. {scorecard ? (
            <> Already ran an analysis? Open the <Link to={paths.overview("latest")}>Overview</Link>.</>
          ) : (
            <> You can also look at <Link to={paths.runs()}>past runs</Link>.</>
          )}</EmptyState>
        </>
      )}
    </div>
  );
}
