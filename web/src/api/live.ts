import { useSyncExternalStore } from "react";
import { announceChange, apiUrl } from "./client";
import type { Activity, DocumentSummary } from "./types";

/** "open": events are flowing; "connecting": first attempt; "retrying": the API went away and we are reconnecting. */
export type LiveState = "connecting" | "open" | "retrying";
export type LiveEvent = { kind: "document"; doc: DocumentSummary } | { kind: "activity"; activity: Activity };

const BACKOFF_MS = [1000, 2000, 4000, 8000, 15000, 30000];
/** Bursts of events (one document emits several) become one refresh of every open view. */
const REFRESH_DEBOUNCE_MS = 250;

let state: LiveState = "connecting";
const stateListeners = new Set<() => void>();
const eventListeners = new Set<(e: LiveEvent) => void>();

function setState(next: LiveState) {
  if (next === state) return;
  state = next;
  for (const l of stateListeners) l();
}

let refreshTimer = 0;
function refreshSoon() {
  window.clearTimeout(refreshTimer);
  refreshTimer = window.setTimeout(announceChange, REFRESH_DEBOUNCE_MS);
}

function emit(e: LiveEvent) {
  for (const l of eventListeners) l(e);
  refreshSoon();
}

const parse = <T,>(e: Event) => JSON.parse((e as MessageEvent<string>).data) as T;

let source: EventSource | null = null;
let retryTimer = 0;
let attempt = 0;

/** Close the stream and try again after a growing pause (1 s, 2 s, 4 s … 30 s). */
function retry() {
  source?.close();
  source = null;
  window.clearTimeout(retryTimer);
  // Edge Workers close idle SSE streams gracefully; confirm /api/status before flagging "retrying".
  void fetch(apiUrl("/api/status"), { cache: "no-store" })
    .then((r) => {
      if (r.ok) {
        attempt = 0;
        setState("open");
        retryTimer = window.setTimeout(connect, 15000);
      } else {
        setState("retrying");
        retryTimer = window.setTimeout(connect, BACKOFF_MS[Math.min(attempt++, BACKOFF_MS.length - 1)]);
      }
    })
    .catch(() => {
      setState("retrying");
      retryTimer = window.setTimeout(connect, BACKOFF_MS[Math.min(attempt++, BACKOFF_MS.length - 1)]);
    });
}

/**
 * Open the one app-wide event stream (GET /api/events). The browser's own retry gives up when the
 * server answers with an error (a restarting API behind the proxy), so every drop reconnects here.
 */
function connect() {
  const es = new EventSource(apiUrl("/api/events"));
  source = es;
  es.onopen = () => {
    if (state === "retrying") refreshSoon(); // catch up on whatever happened while we were away
    attempt = 0;
    setState("open");
  };
  es.addEventListener("document", (e) => emit({ kind: "document", doc: parse<DocumentSummary>(e) }));
  es.addEventListener("activity", (e) => emit({ kind: "activity", activity: parse<Activity>(e) }));
  es.onerror = retry;
}

/**
 * A proxy can keep a dead stream open without an error, and SSE heartbeats are invisible to the page,
 * so a light status check notices when the API is gone.
 */
const WATCHDOG_MS = 10000;
async function watchdog() {
  if (state !== "open") return;
  const alive = await fetch(apiUrl("/api/status"), { cache: "no-store" }).then((r) => r.ok, () => false);
  if (!alive) retry();
}

let started = false;
/** Start the stream once for the whole app. */
export function startLive() {
  if (started) return;
  started = true;
  connect();
  window.setInterval(() => void watchdog(), WATCHDOG_MS);
}

/** The stream's connection state, for the "Reconnecting…" pill. */
export const useLiveState = () =>
  useSyncExternalStore((cb) => { stateListeners.add(cb); return () => stateListeners.delete(cb); }, () => state);

/** Listen to live events; returns a function that stops listening. */
export function onLive(listener: (e: LiveEvent) => void): () => void {
  eventListeners.add(listener);
  return () => eventListeners.delete(listener);
}
