import { useEffect, useRef } from "react";

/** Long enough for the slide-in to finish even if the list re-renders meanwhile. */
const ARRIVING_MS = 1500;

/**
 * Which keys appeared since the list was first shown, so rows that arrive live can slide in.
 * The first load animates nothing; a new key stays "arriving" for a moment after it first shows.
 */
export function useArrivals(keys: string[] | null): Set<string> {
  const firstSeen = useRef<Map<string, number> | null>(null);
  const now = Date.now();
  const seen = firstSeen.current;
  const fresh = new Set(seen && keys ? keys.filter((k) => now - (seen.get(k) ?? now) < ARRIVING_MS) : []);
  useEffect(() => {
    if (!keys) return;
    const first = firstSeen.current === null;
    firstSeen.current ??= new Map();
    for (const k of keys) if (!firstSeen.current.has(k)) firstSeen.current.set(k, first ? 0 : Date.now());
  }, [keys]);
  return fresh;
}
