// Shared, short-lived cache of the run list so the header chip and the nav can resolve "the current run"
// without every screen refetching it.
import { useEffect, useState } from "react";
import { api } from "../api";
import type { RunOut } from "../types";

const TTL_MS = 15_000;
let cache: { at: number; promise: Promise<RunOut[]> } | null = null;

function loadRuns(): Promise<RunOut[]> {
  if (!cache || Date.now() - cache.at > TTL_MS) {
    const promise = api.listRuns().then((d) => d.runs);
    promise.catch(() => {
      cache = null; // do not cache failures
    });
    cache = { at: Date.now(), promise };
  }
  return cache.promise;
}

/** Call after creating a run so the header chip sees it immediately. */
export function invalidateRuns() {
  cache = null;
}

/** Run list for navigation purposes. `null` while loading or when the API is unreachable. */
export function useRuns(refreshKey: string): RunOut[] | null {
  const [runs, setRuns] = useState<RunOut[] | null>(null);
  useEffect(() => {
    let live = true;
    loadRuns().then(
      (r) => live && setRuns(r),
      () => live && setRuns(null),
    );
    return () => {
      live = false;
    };
  }, [refreshKey]);
  return runs;
}

export function latestCompleted(runs: RunOut[]): RunOut | undefined {
  return runs.find((r) => r.status === "completed") ?? runs[0];
}
