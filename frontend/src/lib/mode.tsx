// App-wide mode from GET /api/health (read once). "scorecard" (the backend default) hides Past runs, cannibalization and
// the R1-R6 cards / shortlist, and turns Recommendations into the Readout. "classic" keeps the original screens.
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api } from "../api";
import type { AppMode } from "../types";

interface ModeCtx {
  /** null until /api/health has answered */
  mode: AppMode | null;
}
const ModeContext = createContext<ModeCtx>({ mode: null });

export function ModeProvider({ children }: { children: ReactNode }) {
  const [mode, setMode] = useState<AppMode | null>(null);
  useEffect(() => {
    let live = true;
    api.health().then(
      (h) => live && setMode(h.mode === "scorecard" ? "scorecard" : "classic"),
      // API unreachable: fall back to the classic shell; every screen shows its own error state
      () => live && setMode("classic"),
    );
    return () => {
      live = false;
    };
  }, []);
  return <ModeContext.Provider value={{ mode }}>{children}</ModeContext.Provider>;
}

export const useMode = (): AppMode | null => useContext(ModeContext).mode;
/** True in scorecard mode. Screens render after the mode is known, so null (still loading) counts as false. */
export const useIsScorecard = (): boolean => useMode() === "scorecard";
