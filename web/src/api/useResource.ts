import { ApiError } from "./client";
import { useCallback, useEffect, useRef, useState } from "react";

export interface Resource<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
  setData: (d: T) => void;
}

/**
 * Load one API resource and keep it fresh: it reloads when `key` changes, when any view
 * announces a change, and every `pollMs` while given. A stale answer never overwrites a newer one.
 */
export function useResource<T>(load: () => Promise<T>, key: string, pollMs?: number): Resource<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const loadRef = useRef(load);
  loadRef.current = load;
  const seq = useRef(0);

  const reload = useCallback(() => {
    const mine = ++seq.current;
    loadRef.current().then(
      (d) => { if (mine === seq.current) { setData(d); setError(null); setLoading(false); } },
      (e: Error) => { if (mine === seq.current) { setError(e instanceof ApiError ? e : new ApiError(0, e.message)); setLoading(false); } },
    );
  }, []);

  useEffect(() => { setLoading(true); reload(); }, [key, reload]);
  useEffect(() => {
    window.addEventListener("plumbline:changed", reload);
    return () => window.removeEventListener("plumbline:changed", reload);
  }, [reload]);
  useEffect(() => {
    if (!pollMs) return;
    const timer = window.setInterval(reload, pollMs);
    return () => window.clearInterval(timer);
  }, [pollMs, reload]);

  return { data, error, loading, reload, setData };
}
