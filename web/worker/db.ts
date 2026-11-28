import rawSeed from "../../cloudflare/seed/seed.json";
import { toSummary } from "./engine";
import type {
  Activity,
  CreateOrderRequest,
  DocumentDetail,
  DocumentSummary,
  OrderDetail,
  OrderSummary,
  Overview,
  SearchHit,
  SeedBundle,
  Status,
  WorkerEnv,
} from "./types";

export const SEED: SeedBundle = rawSeed as unknown as SeedBundle;

const SEED_DOC_MAP = new Map<string, DocumentDetail>(SEED.documents.map((d) => [d.id, d]));
const SEED_ORDER_MAP = new Map<string, OrderDetail>(SEED.orders.map((o) => [o.po_number, o]));

const STATUS_KEYS: Status[] = [
  "processing",
  "posted",
  "waiting_supplier",
  "needs_review",
  "approved",
  "rejected",
  "failed",
];

function clone<T>(v: T): T {
  return JSON.parse(JSON.stringify(v)) as T;
}

/** Merge immutable Python-exported seed documents with per-visitor D1 overlays. */
export async function listDocuments(env: WorkerEnv, sid: string): Promise<DocumentDetail[]> {
  const rows = await env.DB.prepare("SELECT doc_id, detail_json FROM session_docs WHERE sid = ?")
    .bind(sid)
    .all<{ doc_id: string; detail_json: string }>();

  const merged = new Map<string, DocumentDetail>();
  for (const d of SEED.documents) merged.set(d.id, d);
  for (const r of rows.results) {
    merged.set(r.doc_id, JSON.parse(r.detail_json) as DocumentDetail);
  }
  return [...merged.values()].sort((a, b) => b.received_at.localeCompare(a.received_at));
}

/** Count the seed and visitor documents without reading their detail JSON. */
export async function countDocuments(env: WorkerEnv, sid: string): Promise<number> {
  const seedIds = [...SEED_DOC_MAP.keys()];
  const extra = await env.DB.prepare(
    `SELECT COUNT(*) AS total FROM session_docs WHERE sid = ? AND doc_id NOT IN (${seedIds.map(() => "?").join(", ")})`,
  ).bind(sid, ...seedIds).first<{ total: number }>();
  return seedIds.length + (extra?.total ?? 0);
}

export async function getDocument(env: WorkerEnv, sid: string, docId: string): Promise<DocumentDetail | null> {
  const row = await env.DB.prepare(
    "SELECT detail_json FROM session_docs WHERE sid = ? AND doc_id = ?",
  )
    .bind(sid, docId)
    .first<{ detail_json: string }>();
  if (row) return JSON.parse(row.detail_json) as DocumentDetail;
  const seed = SEED_DOC_MAP.get(docId);
  return seed ? clone(seed) : null;
}

export async function saveDocument(env: WorkerEnv, sid: string, doc: DocumentDetail): Promise<void> {
  await env.DB.prepare(
    "INSERT INTO session_docs (sid, doc_id, received_at, status, po_number, supplier, detail_json) " +
      "VALUES (?, ?, ?, ?, ?, ?, ?) " +
      "ON CONFLICT(sid, doc_id) DO UPDATE SET " +
      "received_at = excluded.received_at, status = excluded.status, po_number = excluded.po_number, " +
      "supplier = excluded.supplier, detail_json = excluded.detail_json",
  )
    .bind(sid, doc.id, doc.received_at, doc.status, doc.po_number, doc.supplier, JSON.stringify(doc))
    .run();
}

export async function listOrders(env: WorkerEnv, sid: string): Promise<OrderDetail[]> {
  const rows = await env.DB.prepare("SELECT po_number, detail_json FROM session_orders WHERE sid = ?")
    .bind(sid)
    .all<{ po_number: string; detail_json: string }>();

  const merged = new Map<string, OrderDetail>();
  for (const o of SEED.orders) merged.set(o.po_number, o);
  for (const r of rows.results) {
    merged.set(r.po_number, JSON.parse(r.detail_json) as OrderDetail);
  }
  return [...merged.values()].sort((a, b) => b.po_number.localeCompare(a.po_number));
}

export async function getOrder(env: WorkerEnv, sid: string, poNumber: string): Promise<OrderDetail | null> {
  const row = await env.DB.prepare(
    "SELECT detail_json FROM session_orders WHERE sid = ? AND po_number = ?",
  )
    .bind(sid, poNumber)
    .first<{ detail_json: string }>();
  if (row) return JSON.parse(row.detail_json) as OrderDetail;
  const seed = SEED_ORDER_MAP.get(poNumber);
  return seed ? clone(seed) : null;
}

export async function saveOrder(env: WorkerEnv, sid: string, order: OrderDetail): Promise<void> {
  await env.DB.prepare(
    "INSERT INTO session_orders (sid, po_number, supplier, detail_json) VALUES (?, ?, ?, ?) " +
      "ON CONFLICT(sid, po_number) DO UPDATE SET supplier = excluded.supplier, detail_json = excluded.detail_json",
  )
    .bind(sid, order.po_number, order.supplier, JSON.stringify(order))
    .run();
}

export async function logAudit(
  env: WorkerEnv,
  sid: string,
  actor: string,
  action: string,
  poNumber: string | null,
  docId: string | null,
  detail: string,
): Promise<void> {
  await env.DB.prepare(
    "INSERT INTO session_audit (sid, at, actor, action, po_number, doc_id, detail) VALUES (?, ?, ?, ?, ?, ?, ?)",
  )
    .bind(sid, new Date().toISOString(), actor, action, poNumber, docId, detail)
    .run();
}

export function buildCounts(docs: DocumentDetail[]): Record<Status, number> {
  const counts = Object.fromEntries(STATUS_KEYS.map((k) => [k, 0])) as Record<Status, number>;
  for (const d of docs) {
    counts[d.status] = (counts[d.status] ?? 0) + 1;
  }
  return counts;
}

export function toOrderSummary(o: OrderDetail): OrderSummary {
  return {
    po_number: o.po_number,
    supplier: o.supplier,
    order_date: o.order_date,
    lines: o.lines.length,
    open_lines: o.open_lines,
    status: o.status,
  };
}

export function createOrderDetail(body: CreateOrderRequest): OrderDetail {
  const unitLabel: Record<string, string> = { KG: "kg", PCE: "pcs", TNE: "t" };
  const oneLabel: Record<string, string> = { KG: "kg", PCE: "pc", TNE: "t" };
  const today = new Date().toISOString().slice(0, 10);
  const order: OrderDetail & { trusted_supplier?: boolean; criticalities?: Record<number, string> } = {
    po_number: body.po_number.trim(),
    supplier: body.supplier_name.trim(),
    order_date: body.po_date || today,
    open_lines: body.lines.length,
    status: "awaiting_confirmation",
    trusted_supplier: body.trusted_supplier !== false,
    criticalities: Object.fromEntries(body.lines.map((ln, idx) => [idx + 1, ln.criticality || "B"])),
    lines: body.lines.map((ln, idx) => ({
      line: idx + 1,
      item: ln.description.trim(),
      quantity: `${ln.quantity} ${unitLabel[ln.unit] ?? ln.unit}`,
      unit_price: `${ln.unit_price} ${ln.currency} per ${oneLabel[ln.unit] ?? ln.unit}`,
      requested_date: ln.requested_date,
      confirmed_quantity: null,
      confirmed_price: null,
      confirmed_date: null,
      date_status: "none",
    })),
    documents: [],
  };
  return order;
}

const ACTION_PREFIXES = [
  "Booked to ERP",
  "Asked the supplier",
  "Waiting for you",
  "Approved",
  "Rejected",
  "Reopened",
];

export async function buildOverview(env: WorkerEnv, sid: string): Promise<Overview> {
  const docs = await listDocuments(env, sid);
  const sess = await env.DB.prepare("SELECT feed_running FROM sessions WHERE sid = ?")
    .bind(sid)
    .first<{ feed_running: number }>();

  const received = docs.length;
  const booked = docs.filter((d) => d.status === "posted" || d.status === "approved").length;
  const asked = docs.filter((d) => d.status === "waiting_supplier").length;
  const review = docs.filter((d) => d.status === "needs_review").length;
  const auto = docs.filter(
    (d) => d.handled_by === "agent" && (d.status === "posted" || d.status === "waiting_supplier"),
  ).length;

  const recent: Activity[] = [];
  for (const d of docs) {
    for (const a of d.activity) {
      if (!ACTION_PREFIXES.some((p) => a.text.startsWith(p))) continue;
      recent.push({
        at: a.at,
        who: a.who,
        text: a.text,
        document_id: d.id,
        supplier: d.supplier,
        po_number: d.po_number,
      });
    }
  }
  recent.sort((a, b) => b.at.localeCompare(a.at));

  const lastErp = docs.find((d) => d.erp?.booked_at)?.erp?.booked_at ?? null;
  const lastOutbox = docs.find((d) => d.outbox?.sent_at)?.outbox?.sent_at ?? null;
  const lastInbox = docs[0]?.received_at ?? null;

  return {
    last_24h: {
      received,
      handled_automatically: auto,
      booked,
      asked_supplier: asked,
      needs_review: review,
    },
    automation_rate: received > 0 ? Math.round((auto / received) * 1000) / 1000 : 0,
    connectors: [
      { name: "Mailbox", kind: "mailbox", status: "connected", last_event_at: lastInbox },
      { name: "ERP", kind: "erp", status: "connected", last_event_at: lastErp },
      { name: "Outbox", kind: "outbox", status: "connected", last_event_at: lastOutbox },
    ],
    feed: { running: Boolean(sess?.feed_running), interval_s: 20 },
    recent: recent.slice(0, 30),
  };
}

export async function searchAll(env: WorkerEnv, sid: string, q: string): Promise<SearchHit[]> {
  const needle = q.trim().toLowerCase();
  if (!needle) return [];
  const [docs, orders] = await Promise.all([listDocuments(env, sid), listOrders(env, sid)]);
  const hits: SearchHit[] = [];

  for (const d of docs) {
    const hay = `${d.id} ${d.supplier ?? ""} ${d.po_number ?? ""} ${d.title} ${d.email_text}`.toLowerCase();
    if (!hay.includes(needle)) continue;
    hits.push({
      kind: "document",
      id: d.id,
      title: d.title,
      subtitle: `${d.supplier ?? "Unknown supplier"}${d.po_number ? ` · PO ${d.po_number}` : ""}`,
      snippet: d.decision.slice(0, 140),
    });
    if (hits.length >= 12) break;
  }

  for (const o of orders) {
    const hay = `${o.po_number} ${o.supplier} ${o.lines.map((l) => l.item).join(" ")}`.toLowerCase();
    if (!hay.includes(needle)) continue;
    hits.push({
      kind: "order",
      id: o.po_number,
      title: `PO ${o.po_number}`,
      subtitle: `${o.supplier} · ordered ${o.order_date}`,
      snippet: o.lines[0]?.item ?? null,
    });
    if (hits.length >= 24) break;
  }
  return hits;
}

export async function saveFile(
  env: WorkerEnv,
  sid: string,
  docId: string,
  filename: string,
  contentType: string,
  bodyB64: string,
): Promise<void> {
  await env.DB.prepare(
    "INSERT INTO session_files (sid, doc_id, filename, content_type, body_b64) VALUES (?, ?, ?, ?, ?) " +
      "ON CONFLICT(sid, doc_id) DO UPDATE SET filename = excluded.filename, content_type = excluded.content_type, body_b64 = excluded.body_b64",
  )
    .bind(sid, docId, filename, contentType, bodyB64)
    .run();
}

export async function getFile(
  env: WorkerEnv,
  sid: string,
  docId: string,
): Promise<{ filename: string; content_type: string; body_b64: string } | null> {
  return env.DB.prepare(
    "SELECT filename, content_type, body_b64 FROM session_files WHERE sid = ? AND doc_id = ?",
  )
    .bind(sid, docId)
    .first<{ filename: string; content_type: string; body_b64: string }>();
}

export async function resetSession(env: WorkerEnv, sid: string): Promise<number> {
  await env.DB.batch([
    env.DB.prepare("DELETE FROM session_files WHERE sid = ?").bind(sid),
    env.DB.prepare("DELETE FROM session_docs WHERE sid = ?").bind(sid),
    env.DB.prepare("DELETE FROM session_orders WHERE sid = ?").bind(sid),
    env.DB.prepare("DELETE FROM session_audit WHERE sid = ?").bind(sid),
    env.DB.prepare("UPDATE sessions SET feed_running = 0 WHERE sid = ?").bind(sid),
  ]);
  return SEED.documents.length;
}

export function filterSummaries(
  docs: DocumentDetail[],
  status: string | null,
  q: string | null,
  limit: number,
): { items: DocumentSummary[]; total: number } {
  const needle = (q ?? "").trim().toLowerCase();
  const matches = docs
    .filter((d) => (!status || d.status === status))
    .filter((d) => {
      if (!needle) return true;
      return `${d.supplier ?? ""} ${d.po_number ?? ""} ${d.title} ${d.filename ?? ""}`.toLowerCase().includes(needle);
    });
  // total counts every match, not every document, so "6 of 6 waiting" never reads "6 of 25".
  return { items: matches.slice(0, limit).map(toSummary), total: matches.length };
}
