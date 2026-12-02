// Shell: header (synthetic-data banner), top nav, hash routing, show-the-math provider.
// Screens: Upload, Overview, Scorecard, Event detail, Recommendations, Past runs (CLAUDE.md rule 13: each has
// loading, empty and error states).
import { useEffect } from "react";
import { USE_MOCKS } from "./config";
import { DevToolbar } from "./components/DevToolbar";
import { MathProvider } from "./components/MathPanel";
import { EmptyState } from "./components/States";
import { Link, currentRunId, paths, useLocation, type Route } from "./lib/router";
import { fmtShortDate } from "./lib/format";
import { latestCompleted, useRuns } from "./lib/useRuns";
import { EventDetailScreen } from "./screens/EventDetailScreen";
import { OverviewScreen } from "./screens/OverviewScreen";
import { PastRunsScreen } from "./screens/PastRunsScreen";
import { RecommendationsScreen } from "./screens/RecommendationsScreen";
import { RunScreen } from "./screens/RunScreen";
import { ScorecardScreen } from "./screens/ScorecardScreen";
import { UploadScreen } from "./screens/UploadScreen";

function navActive(route: Route, item: string): boolean {
  switch (item) {
    case "upload":
      return route.name === "upload";
    case "overview":
      return route.name === "overview";
    case "scorecard":
      return route.name === "scorecard" || route.name === "event";
    case "recommendations":
      return route.name === "recommendations";
    case "runs":
      return route.name === "runs";
    default:
      return false;
  }
}

const RUN_TABS = new Set(["overview", "scorecard", "recommendations"]);

const TITLES: Record<Route["name"], string> = {
  upload: "Upload and validate",
  runs: "Past runs",
  overview: "Overview",
  scorecard: "Event scorecard",
  event: "Event detail",
  recommendations: "Recommendations",
  notfound: "Not found",
};

function Screen({ route }: { route: Route }) {
  switch (route.name) {
    case "upload":
      return <UploadScreen datasetId={route.datasetId} />;
    case "runs":
      return <PastRunsScreen />;
    case "overview":
      return <RunScreen runId={route.runId}>{(id) => <OverviewScreen runId={id} />}</RunScreen>;
    case "scorecard":
      return <RunScreen runId={route.runId}>{(id) => <ScorecardScreen runId={id} />}</RunScreen>;
    case "event":
      return <RunScreen runId={route.runId}>{(id) => <EventDetailScreen runId={id} eventId={route.eventId} />}</RunScreen>;
    case "recommendations":
      return <RunScreen runId={route.runId}>{(id) => <RecommendationsScreen runId={id} />}</RunScreen>;
    default:
      return (
        <EmptyState title="Page not found" action={<Link to={paths.upload()} className="btn">Go to Upload</Link>}>
          There is no screen at {route.path}.
        </EmptyState>
      );
  }
}

/** Small chip in the header: which run the Overview / Scorecard / Recommendations tabs are showing. */
function RunChip({ runId }: { runId: string | null }) {
  const runs = useRuns(runId ?? "");
  if (!runId || !runs) return null;
  const run = runId === "latest" ? latestCompleted(runs) : runs.find((r) => r.id === runId);
  if (!run) return null;
  return (
    <a href={paths.overview(run.id)} className="run-chip" title={`Current run: ${run.dataset_name}. Click to open its Overview.`} data-testid="run-chip">
      <span className="rc-label">Run</span>
      <span className="rc-name">{run.dataset_name}</span>
      <span className="rc-date">{fmtShortDate(run.created_at)}</span>
    </a>
  );
}

export default function App() {
  const { route, path } = useLocation();
  const routeRun = "runId" in route ? route.runId : null;
  const remembered = currentRunId();
  const runs = useRuns(path);
  // The remembered run may have been deleted; fall back to the latest completed one so the tabs never lead nowhere.
  const known = runs && remembered !== "latest" && runs.some((r) => r.id === remembered);
  const run = routeRun && routeRun !== "latest" ? routeRun : known ? remembered : "latest";
  const noRuns = runs !== null && runs.length === 0;
  const chipRun = routeRun ?? (known ? remembered : runs && runs.length > 0 ? "latest" : null);
  useEffect(() => {
    document.title = `${TITLES[route.name]} - Trade Promotion Optimization (POC)`;
  }, [route.name]);

  const nav: { id: string; label: string; to: string }[] = [
    { id: "upload", label: "Upload", to: paths.upload() },
    { id: "overview", label: "Overview", to: paths.overview(run) },
    { id: "scorecard", label: "Scorecard", to: paths.scorecard(run) },
    { id: "recommendations", label: "Recommendations", to: paths.recommendations(run) },
    { id: "runs", label: "Past runs", to: paths.runs() },
  ];

  return (
    <MathProvider>
      <a
        href="#main"
        className="skip-link"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("main")?.focus();
        }}
      >
        Skip to content
      </a>
      <header className="app-header">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">Trade Promotion Optimization</span>
          <span className="chip banner-synth" role="note">Synthetic demo data</span>
          <RunChip runId={chipRun} />
          {USE_MOCKS && (
            <span className="chip banner-mock" title="API calls are answered by built-in mock data. Set VITE_USE_MOCKS=false to use the backend.">
              Mock API
            </span>
          )}
        </div>
        <nav aria-label="Main">
          <ul>
            {nav.map((n) => (
              <li key={n.id}>
                <a
                  href={n.to}
                  aria-current={navActive(route, n.id) ? "page" : undefined}
                  className={noRuns && RUN_TABS.has(n.id) ? "nav-idle" : undefined}
                  title={noRuns && RUN_TABS.has(n.id) ? "No analysis has been run yet" : undefined}
                >
                  {n.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      <main id="main" tabIndex={-1} key={path}>
        <Screen route={route} />
      </main>
      {USE_MOCKS && <DevToolbar />}
    </MathProvider>
  );
}
