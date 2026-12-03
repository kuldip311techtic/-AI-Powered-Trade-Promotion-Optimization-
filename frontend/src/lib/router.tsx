// Tiny hash router (no router library is installed). Routes look like  #/runs/<runId>/scorecard?verdict=Loser
import { useEffect, useState, type AnchorHTMLAttributes } from "react";

export type Route =
  | { name: "home"; runId?: string }
  | { name: "upload"; datasetId?: string }
  | { name: "runs" }
  | { name: "overview"; runId: string }
  | { name: "scorecard"; runId: string }
  | { name: "event"; runId: string; eventId: string }
  | { name: "recommendations"; runId: string }
  | { name: "notfound"; path: string };

export interface Location {
  path: string;
  query: URLSearchParams;
  route: Route;
}

export function parseHash(hash: string): Location {
  const raw = hash.replace(/^#/, "") || "/";
  const [pathPart, queryPart = ""] = raw.split("?");
  const path = pathPart.startsWith("/") ? pathPart : `/${pathPart}`;
  const seg = path.split("/").filter(Boolean).map((s) => {
    try {
      return decodeURIComponent(s);
    } catch {
      return s;
    }
  });
  let route: Route = { name: "notfound", path };
  if (seg.length === 0) route = { name: "home" };
  else if (seg[0] === "scorecard" && seg.length <= 2) route = { name: "home", runId: seg[1] };
  else if (seg[0] === "upload" && seg.length <= 2) route = { name: "upload", datasetId: seg[1] };
  else if (seg[0] === "runs" && seg.length === 1) route = { name: "runs" };
  else if (seg[0] === "runs" && seg.length === 2) route = { name: "overview", runId: seg[1] };
  else if (seg[0] === "runs" && seg[2] === "scorecard" && seg.length === 3) route = { name: "scorecard", runId: seg[1] };
  else if (seg[0] === "runs" && seg[2] === "recommendations" && seg.length === 3) route = { name: "recommendations", runId: seg[1] };
  else if (seg[0] === "runs" && seg[2] === "events" && seg.length === 4) route = { name: "event", runId: seg[1], eventId: seg[3] };
  return { path, query: new URLSearchParams(queryPart), route };
}

export function useLocation(): Location {
  const [loc, setLoc] = useState(() => parseHash(window.location.hash));
  useEffect(() => {
    const on = () => setLoc(parseHash(window.location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return loc;
}

export function navigate(to: string) {
  window.location.hash = to.startsWith("#") ? to : `#${to}`;
}

export function setQuery(params: Record<string, string | null>) {
  const loc = parseHash(window.location.hash);
  const q = new URLSearchParams(loc.query);
  Object.entries(params).forEach(([k, v]) => (v === null || v === "" ? q.delete(k) : q.set(k, v)));
  const s = q.toString();
  // replace (not push) so filter changes do not pollute history
  window.history.replaceState(null, "", `#${loc.path}${s ? `?${s}` : ""}`);
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}

export const paths = {
  /** the one-page Scorecard (scorecard mode home); without a run id it shows the latest completed run */
  home: (runId?: string) => (runId ? `#/scorecard/${encodeURIComponent(runId)}` : "#/"),
  upload: (datasetId?: string) => `#/upload${datasetId ? `/${encodeURIComponent(datasetId)}` : ""}`,
  runs: () => "#/runs",
  overview: (runId: string) => `#/runs/${encodeURIComponent(runId)}`,
  scorecard: (runId: string, query = "") => `#/runs/${encodeURIComponent(runId)}/scorecard${query ? `?${query}` : ""}`,
  recommendations: (runId: string) => `#/runs/${encodeURIComponent(runId)}/recommendations`,
  event: (runId: string, eventId: string) => `#/runs/${encodeURIComponent(runId)}/events/${encodeURIComponent(eventId)}`,
};

export function Link(props: AnchorHTMLAttributes<HTMLAnchorElement> & { to: string }) {
  const { to, ...rest } = props;
  return <a href={to} {...rest} />;
}

// ---- "current run" memory: the nav's Overview / Scorecard / Recommendations links follow the last run you opened ----
const RUN_KEY = "tpo.currentRun";
export function rememberRun(runId: string) {
  if (runId === "latest") return;
  try {
    localStorage.setItem(RUN_KEY, runId);
  } catch {
    /* ignore */
  }
}
export function currentRunId(): string {
  try {
    return localStorage.getItem(RUN_KEY) || "latest";
  } catch {
    return "latest";
  }
}
