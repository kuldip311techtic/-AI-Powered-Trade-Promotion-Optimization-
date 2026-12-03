// Section 1 of the Scorecard page: a compact drop zone. Upload -> (validation is part of the upload) -> run -> show results.
import { useRef, useState, type DragEvent } from "react";
import { api } from "../../api";
import { Spinner } from "../../components/States";
import { fmtBytes } from "../../lib/format";
import { Link, paths } from "../../lib/router";
import { invalidateRuns } from "../../lib/useRuns";
import type { DatasetDetail } from "../../types";

const FILE_RE = /\.(csv|xlsx|xls)$/i;
type Phase = "idle" | "uploading" | "running";

interface Problem {
  title: string;
  /** what to do next, in plain words */
  hint?: string;
  /** the API's own message, shown as is */
  message: string;
  /** more lines (for example the blocking validation issues) */
  details?: string[];
  fixLink?: { to: string; label: string };
}

/** Turn technical API / database errors into a sentence a business user can act on. The raw text stays available. */
function plain(msg: string): { text: string; hint?: string } {
  const m = msg.toLowerCase();
  if (m.includes("failed to fetch") || m.includes("networkerror") || m.includes("econnrefused"))
    return { text: "Cannot reach the analysis server.", hint: "Check that the backend is running, then reload this page and try again." };
  if (m.includes("too long for type") || m.includes("stringdatarighttruncation"))
    return { text: "The server could not store part of your data (a name was longer than the database allows).", hint: "Restart the backend (it widens the columns on start-up) and upload again." };
  if (m.includes("tpm sheet lists"))
    return { text: msg, hint: "Set the account name once (TPO_CLIENT_ACCOUNT in .env, or the tenant setting) or keep only one account in the TPM file." };
  if (m.includes("missing") && m.includes("column"))
    return { text: msg, hint: "Compare your file's header row with the template (download link above) and add or rename the column." };
  if (m.includes("date"))
    return { text: msg, hint: "Dates should look like 2025-03-17 or 3/17/2025. Fix the rows named above and upload again." };
  return { text: msg };
}

/** What blocks a dataset that was read but is not runnable: the error-level validation issues, in plain words. */
function blockers(d: DatasetDetail): string[] {
  const errs = d.issues.filter((i) => i.severity === "error");
  const lines = errs.slice(0, 5).map((i) => `${i.file ? `${i.file}: ` : ""}${i.message}${i.fix ? ` (${i.fix})` : ""}`);
  if (errs.length > 5) lines.push(`and ${errs.length - 5} more`);
  return lines;
}

export function UploadPanel({ hasRun, onDone }: { hasRun: boolean; onDone: (runId: string) => void }) {
  const [files, setFiles] = useState<File[]>([]);
  const [over, setOver] = useState(false);
  const [phase, setPhase] = useState<Phase>("idle");
  const [problem, setProblem] = useState<Problem | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const busy = phase !== "idle";
  const badFiles = files.filter((f) => !FILE_RE.test(f.name));

  const add = (list: FileList | File[]) => {
    setProblem(null);
    const incoming = Array.from(list); // snapshot: the input's FileList is live and cleared below
    setFiles((cur) => {
      const merged = [...cur];
      incoming.forEach((f) => {
        if (!merged.some((m) => m.name === f.name && m.size === f.size)) merged.push(f);
      });
      return merged;
    });
    if (inputRef.current) inputRef.current.value = "";
  };
  const remove = (f: File) => {
    setProblem(null);
    setFiles((cur) => cur.filter((x) => x !== f));
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    if (e.dataTransfer.files.length) add(e.dataTransfer.files);
  };

  const submit = async () => {
    setProblem(null);
    setPhase("uploading");
    try {
      const d = await api.uploadDataset(files);
      if (d.status !== "validated") {
        setProblem({
          title: "We read your files, but something needs fixing before we can analyse them",
          message: `The dataset is "${d.status.replace(/_/g, " ")}". ${d.status === "needs_mapping" ? "Some required columns could not be matched to your file's columns." : ""}`.trim(),
          details: blockers(d),
          fixLink: { to: paths.upload(d.id), label: "Open the column mapping" },
        });
        return;
      }
      setPhase("running");
      const run = await api.createRun(d.id);
      invalidateRuns();
      if (run.status !== "completed") {
        setProblem({ title: "The analysis did not finish", message: run.message ?? `The run ended with status "${run.status}".` });
        return;
      }
      setFiles([]);
      onDone(run.id);
    } catch (e) {
      const raw = e instanceof Error ? e.message : String(e);
      const p = plain(raw);
      setProblem({
        title: phase === "running" ? "The analysis could not be completed" : "We could not use these files",
        message: p.text,
        hint: p.hint,
        details: p.text === raw ? undefined : [`Technical detail: ${raw}`],
      });
    } finally {
      setPhase("idle");
    }
  };

  return (
    <section className="card upload-panel screen-only" aria-labelledby="up-h" data-testid="upload-panel">
      <div className="up-head">
        <div>
          <h2 id="up-h">{hasRun ? "Analyse new data" : "Step 1: Upload your data"}</h2>
          <p className="muted small">Drop your Excel or CSV files below. We check them, then show which promotions made money.</p>
          <ul className="up-formats small muted">
            <li><strong>Two files:</strong> a sales / consumption export and a TPM (trade spend) export</li>
            <li><strong>One file:</strong> a single sheet with weekly sales and promo columns (see the template)</li>
            <li><strong>Three files:</strong> sales, promotions and products</li>
          </ul>
        </div>
      </div>
      <label
        className={`dropzone dropzone-compact ${over ? "over" : ""}`}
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
          data-testid="scorecard-file-input"
          aria-label="Choose CSV or Excel files to upload"
          onChange={(e) => e.target.files && add(e.target.files)}
          disabled={busy}
        />
        <span className="dz-icon" aria-hidden="true">&#8683;</span>
        <span>
          <span className="dz-title">Drop your files here</span> <span className="muted">or click to browse &middot; .xlsx or .csv &middot; up to 50 MB</span>
        </span>
      </label>

      {files.length > 0 && (
        <ul className="file-list" aria-label="Selected files">
          {files.map((f) => (
            <li key={f.name + f.size} className="file-row">
              <span className="fname" title={f.name}>{f.name}</span>
              {!FILE_RE.test(f.name) && <span className="chip ground-bad">Not a CSV or Excel file</span>}
              <span className="muted small nowrap">{fmtBytes(f.size)}</span>
              <button type="button" className="x" onClick={() => remove(f)} aria-label={`Remove ${f.name}`} title="Remove this file" disabled={busy}>&times;</button>
            </li>
          ))}
        </ul>
      )}
      {badFiles.length > 0 && (
        <p className="field-error" role="alert">Only .csv and .xlsx files can be analysed. Remove {badFiles.map((f) => f.name).join(", ")}.</p>
      )}

      <div className="row gap wrap">
        <button type="button" className="btn btn-primary" disabled={busy || files.length === 0 || badFiles.length > 0} onClick={submit} data-testid="upload-run">
          {busy ? (<><Spinner label="Working" /> {phase === "uploading" ? "Checking your files..." : "Analysing promotions..."}</>) : "Upload and analyse"}
        </button>
        {files.length === 0 && !busy && <span className="muted small">Add your file(s) to enable the button.</span>}
      </div>

      {busy && (
        <div className="progress-box" role="status" data-testid="run-progress">
          <div className="progress-track" aria-hidden="true"><span /></div>
          <ol className="up-steps">
            <li className={phase === "uploading" ? "current" : "done"}>1. Reading your files and checking data quality</li>
            <li className={phase === "running" ? "current" : ""}>2. Working out lift and ROI for each promotion</li>
          </ol>
          <p className="muted small">This usually takes under a minute. Keep this page open: the scorecard appears below when it is done.</p>
        </div>
      )}

      {problem && (
        <div className="file-problem" role="alert" data-testid="upload-error">
          <span className="fp-icon" aria-hidden="true">!</span>
          <div>
            <p><strong>{problem.title}</strong></p>
            <p className="field-error" data-testid="upload-error-message">{problem.message}</p>
            {problem.hint && <p className="fp-hint"><strong>What to do:</strong> {problem.hint}</p>}
            {problem.details && problem.details.length > 0 && (
              <ul className="up-blockers">{problem.details.map((l, i) => <li key={i}>{l}</li>)}</ul>
            )}
            {problem.fixLink && <p className="fp-fix"><Link to={problem.fixLink.to}>{problem.fixLink.label}</Link></p>}
          </div>
        </div>
      )}
    </section>
  );
}
