import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { AppState } from "./types";
import { api, errorText, MOCK } from "./api";
import { mockStore } from "./mock/mockApi";

interface Ctx {
  state: AppState | null;
  error: string;
  setState: (s: AppState) => void;
  refetch: () => Promise<void>;
}
const StateCtx = createContext<Ctx>({ state: null, error: "", setState: () => {}, refetch: async () => {} });

/** One place that loads /api/state and refetches whenever /api/events says it changed. */
export function StateProvider({ children }: { children: ReactNode }) {
  const [state, setStateRaw] = useState<AppState | null>(null);
  const [error, setError] = useState("");
  const alive = useRef(true);

  const refetch = useCallback(async () => {
    try {
      const s = await api.getState();
      if (!alive.current) return;
      setStateRaw(s);
      setError("");
    } catch (e) {
      if (alive.current) setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    let es: EventSource | null = null;
    let retry: number | undefined;
    let stopped = false;

    void refetch();

    if (MOCK) {
      const off = mockStore.subscribe(() => void refetch());
      return () => { alive.current = false; off(); };
    }

    const connect = () => {
      if (stopped) return;
      es = new EventSource("/api/events");
      es.onmessage = () => void refetch();
      es.onopen = () => void refetch();
      es.onerror = () => {
        // EventSource retries by itself; if it gave up, reconnect by hand.
        if (es && es.readyState === EventSource.CLOSED) {
          es.close();
          retry = window.setTimeout(connect, 2000);
        }
      };
    };
    connect();
    // Safety net: if the first fetch failed, keep trying.
    const poll = window.setInterval(() => { void refetch(); }, 15000);

    return () => {
      stopped = true;
      alive.current = false;
      es?.close();
      window.clearTimeout(retry);
      window.clearInterval(poll);
    };
  }, [refetch]);

  const setState = useCallback((s: AppState) => { setStateRaw(s); setError(""); }, []);
  return <StateCtx.Provider value={{ state, error, setState, refetch }}>{children}</StateCtx.Provider>;
}

export const useAppState = () => useContext(StateCtx);

/** Run one request at a time; keeps the busy flag and a plain error message. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const { setState } = useAppState();
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError("");
    try {
      const r = await fn();
      if (r && typeof r === "object" && "family" in (r as object) && "mode" in (r as object)) setState(r as unknown as AppState);
      return r;
    } catch (e) {
      if (mounted.current) setError(errorText(e));
      return undefined;
    } finally {
      if (mounted.current) setBusy(false);
    }
  }, [setState]);
  return { run, busy, error };
}
