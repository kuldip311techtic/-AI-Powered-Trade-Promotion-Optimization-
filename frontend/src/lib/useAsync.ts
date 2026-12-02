import { useCallback, useEffect, useRef, useState } from "react";

export interface AsyncState<T> {
  status: "loading" | "success" | "error";
  data?: T;
  error?: Error;
  /** Re-run the request (shows the loading state again). */
  reload: () => void;
  /** Replace the data without a request (e.g. with the response of a PUT). */
  setData: (d: T) => void;
}

/** Runs `fn` whenever `deps` change; ignores stale responses. */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]): AsyncState<T> {
  const [state, setState] = useState<{ status: AsyncState<T>["status"]; data?: T; error?: Error }>({ status: "loading" });
  const [tick, setTick] = useState(0);
  const token = useRef(0);
  const fnRef = useRef(fn);
  fnRef.current = fn;

  useEffect(() => {
    const mine = ++token.current;
    setState({ status: "loading" });
    fnRef
      .current()
      .then((data) => {
        if (token.current === mine) setState({ status: "success", data });
      })
      .catch((e) => {
        if (token.current === mine) setState({ status: "error", error: e instanceof Error ? e : new Error(String(e)) });
      });
    return () => {
      token.current++; // invalidate on unmount / deps change
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const setData = useCallback((data: T) => {
    token.current++;
    setState({ status: "success", data });
  }, []);
  return { ...state, reload, setData };
}
