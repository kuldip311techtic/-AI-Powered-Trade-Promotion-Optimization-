// ALL API calls live in this file (starter rule). With USE_MOCKS the calls are answered by src/mock/handlers.ts
// (same shapes as docs/api_contract.md); otherwise they hit the real backend at VITE_API_URL.
import { USE_MOCKS } from "./config";
import type {
  DatasetDetail, EventDetail, FactMath, HealthOut, MappingUpdate, RecommendationsOut, RunList, RunOut, RunOverview, Scorecard, ScorecardResults, TacticResponseOut,
} from "./types";
import { ApiError } from "./errors";
import * as mock from "./mock/handlers";

const BASE_URL: string = String(import.meta.env.VITE_API_URL ?? "http://localhost:8001").replace(/\/+$/, "");

export { ApiError } from "./errors";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE_URL}/api${path}`, init);
  } catch (e) {
    throw new ApiError(0, `Cannot reach the API at ${BASE_URL} (${e instanceof Error ? e.message : String(e)})`);
  }
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body && typeof body.detail === "string") detail = body.detail;
      else if (body && Array.isArray(body.detail)) detail = body.detail.map((d: { msg?: string }) => d.msg ?? JSON.stringify(d)).join("; ");
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});
const enc = encodeURIComponent;

export const api = {
  health: (): Promise<HealthOut> => (USE_MOCKS ? mock.health() : request("/health")),

  uploadDataset: (files: File[], name?: string): Promise<DatasetDetail> => {
    if (USE_MOCKS) return mock.uploadDataset(files, name);
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    if (name) form.append("name", name);
    return request("/datasets", { method: "POST", body: form });
  },
  getDataset: (id: string): Promise<DatasetDetail> => (USE_MOCKS ? mock.getDataset(id) : request(`/datasets/${enc(id)}`)),
  putMapping: (id: string, body: MappingUpdate): Promise<DatasetDetail> =>
    USE_MOCKS ? mock.putMapping(id, body) : request(`/datasets/${enc(id)}/mapping`, json("PUT", body)),

  createRun: (datasetId: string): Promise<RunOut> =>
    USE_MOCKS ? mock.createRun(datasetId) : request("/runs", json("POST", { dataset_id: datasetId })),
  listRuns: (): Promise<RunList> => (USE_MOCKS ? mock.listRuns() : request("/runs")),
  getRun: (runId: string): Promise<RunOverview> => (USE_MOCKS ? mock.getRun(runId) : request(`/runs/${enc(runId)}`)),
  getScorecard: (runId: string): Promise<Scorecard> => (USE_MOCKS ? mock.getScorecard(runId) : request(`/runs/${enc(runId)}/scorecard`)),
  getEvent: (runId: string, eventId: string): Promise<EventDetail> =>
    USE_MOCKS ? mock.getEvent(runId, eventId) : request(`/runs/${enc(runId)}/events/${enc(eventId)}`),
  getTactics: (runId: string): Promise<TacticResponseOut> => (USE_MOCKS ? mock.getTactics(runId) : request(`/runs/${enc(runId)}/tactics`)),
  /** scorecard mode only (404 for a classic-mode run) */
  results: (runId: string): Promise<ScorecardResults> => (USE_MOCKS ? mock.results(runId) : request(`/runs/${enc(runId)}/results.json`)),
  getRecommendations: (runId: string): Promise<RecommendationsOut> =>
    USE_MOCKS ? mock.getRecommendations(runId) : request(`/runs/${enc(runId)}/recommendations`),
  /** fact ids contain ':' and may contain '>' '%' and spaces, so they are always URL-encoded */
  getFact: (runId: string, factId: string): Promise<FactMath> =>
    USE_MOCKS ? mock.getFact(runId, factId) : request(`/runs/${enc(runId)}/facts/${enc(factId)}`),
};
