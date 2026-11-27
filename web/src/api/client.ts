import type {
  ActionRequest, ApiStatus, CreateOrderRequest, DocumentDetail, DocumentList, DocumentSummary, OrderDetail, OrderList, Overview, Quality, Sample, SearchHit, Stage,
} from "./types";

const BASE = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "");

/** An API answer that was not 2xx, with the server's plain-sentence reason. */
export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

/** A path from the API ("/api/...") as a URL the browser can load. */
export const apiUrl = (path: string) => (path.startsWith("/") ? BASE + path : path);

/** The live stream reconnects and reloads every view when the API is back (see live.ts). */
const UNREACHABLE = "Plumbline is not reachable right now. This view refreshes when it is back.";
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(apiUrl(path), init);
  } catch {
    throw new ApiError(0, UNREACHABLE);
  }
  if (res.ok) return res.json() as Promise<T>;
  if (res.status === 502 || res.status === 504) throw new ApiError(res.status, UNREACHABLE); // the proxy: the API is restarting
  const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
  throw new ApiError(res.status, typeof body?.detail === "string" ? body.detail : `Request failed (${res.status}).`);
}

const post = <T>(path: string, body?: FormData | object) =>
  request<T>(path, {
    method: "POST",
    headers: { "X-Plumbline-Client": "web", ...(body && !(body instanceof FormData) ? { "Content-Type": "application/json" } : {}) },
    body: body instanceof FormData ? body : body && JSON.stringify(body),
  });

const query = (params: Record<string, string | number | undefined>) => {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : "";
};

export const api = {
  status: () => request<ApiStatus>("/api/status"),
  documents: (p: { status?: string; q?: string; limit?: number } = {}) => request<DocumentList>(`/api/documents${query(p)}`),
  document: (id: string) => request<DocumentDetail>(`/api/documents/${encodeURIComponent(id)}`),
  upload: (files: File[], emailText: string) => {
    const form = new FormData();
    for (const f of files) form.append("files[]", f);
    if (emailText.trim()) form.append("email_text", emailText);
    return post<{ id: string }>("/api/documents", form);
  },
  act: (id: string, body: ActionRequest) => post<DocumentDetail>(`/api/documents/${encodeURIComponent(id)}/actions`, body),
  link: (id: string, po_number: string) => post<DocumentDetail>(`/api/documents/${encodeURIComponent(id)}/link`, { po_number }),
  orders: (q = "") => request<OrderList>(`/api/orders${query({ q })}`),
  order: (po: string) => request<OrderDetail>(`/api/orders/${encodeURIComponent(po)}`),
  createOrder: (body: CreateOrderRequest) => post<OrderDetail>("/api/orders", body),
  search: (q: string) => request<{ hits: SearchHit[] }>(`/api/search${query({ q })}`),
  samples: () => request<Sample[]>("/api/samples"),
  submitSample: (id: string) => post<{ id: string }>(`/api/samples/${encodeURIComponent(id)}/submit`),
  quality: () => request<Quality>("/api/quality"),
  overview: () => request<Overview>("/api/overview"),
  setFeed: (running: boolean) => post<{ running: boolean }>("/api/feed", { running }),
  feedTick: () => post<{ running: boolean; document: DocumentSummary | null; capped?: number }>("/api/feed/tick"),
};

export interface StreamHandlers { stage: (s: Stage) => void; done: (d: DocumentSummary) => void; error: (message: string) => void }

/** Follow a document's processing over Server-Sent Events. Returns a function that stops listening. */
export function followDocument(id: string, on: StreamHandlers): () => void {
  const source = new EventSource(apiUrl(`/api/documents/${encodeURIComponent(id)}/events`));
  const parse = (e: Event) => JSON.parse((e as MessageEvent<string>).data) as unknown;
  source.addEventListener("stage", (e) => on.stage(parse(e) as Stage));
  source.addEventListener("done", (e) => { source.close(); on.done(parse(e) as DocumentSummary); });
  source.addEventListener("error", (e) => {
    // a server "error" event carries data; a dropped connection does not and EventSource retries it
    if (e instanceof MessageEvent && e.data) { source.close(); on.error((parse(e) as { message: string }).message); return; }
    if (source.readyState === EventSource.CLOSED) on.error("Lost the connection to the Plumbline service.");
  });
  return () => source.close();
}

/** Tell every open view that documents changed (an action, an upload, a link). */
export const announceChange = () => window.dispatchEvent(new Event("plumbline:changed"));
