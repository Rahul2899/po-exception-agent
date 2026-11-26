// The JSON shapes of the Plumbline API, exactly as in ../PRODUCT_CONTRACT.md.

// posted: booked to the ERP by the agent; waiting_supplier: the agent emailed the supplier; approved: a person approved (booked).
// auto_accepted, ask_supplier and accepted are the pre-autonomy names, still accepted so older data shows.
export type Status = "processing" | "posted" | "auto_accepted" | "needs_review" | "ask_supplier" | "waiting_supplier" | "approved" | "accepted" | "rejected" | "failed";
export interface ErpBooking { booked_at: string; lines: number }
export interface OutboxEmail { sent_at: string; to: string | null; subject: string; body: string }

export interface DocumentSummary {
  id: string;
  received_at: string;
  filename: string | null;
  supplier: string | null;
  po_number: string | null;
  title: string;
  status: Status;
  lines: number;
  changed_lines: number;
  flags: string[];
  reader: string;
  source: string;
  /** Document-level confidence (the lowest line). Optional until every API build sends it. */
  confidence?: number;
  handled_by?: "agent" | "person" | null;
  erp?: ErpBooking | null;
  outbox?: OutboxEmail | null;
}

export type StageName = "ingest" | "extract" | "verify" | "normalise" | "match" | "decide" | "confidence" | "draft";

export interface Stage {
  name: StageName;
  status: "pending" | "running" | "ok" | "warn" | "fail" | "skipped";
  summary: string;
  ms: number | null;
}

export type ChangeField = "quantity" | "unit_price" | "delivery_date" | "item" | "unit";

export interface Change {
  line: number;
  item: string;
  field: ChangeField;
  ordered: string;
  confirmed: string;
  difference: string | null;
  quote: string | null;
}

interface LineValues { quantity: string | null; unit_price: string | null; delivery_date: string | null }

export interface LineView {
  line: number | null;
  item: string;
  route: Status;
  reason: string;
  ordered: LineValues;
  confirmed: LineValues;
  confidence: number;
  parts: { quantity: string; delivery_date: string }[];
}

export interface Box { page: number; x: number; y: number; w: number; h: number; field: string; line: number | null; verified: boolean }

export interface Page { page: number; image_url: string; width: number; height: number; boxes: Box[] }

/** `document_id` comes with the app-wide feed; a document's own log has none. */
export interface Activity { at: string; who: string; text: string; document_id?: string | null; supplier?: string | null; po_number?: string | null }

/** `where` ("email", "page 1", "not found on the page") is sent by the API beyond the contract; optional so either shape works. */
export interface Quote { text: string; field: string; line: number | null; verified: boolean; where?: string }

/** `sent_at` is set once the buyer saved it as sent (demo: nothing is sent). */
export interface DraftEmail { to: string | null; subject: string; body: string; sent_at?: string | null }

export interface DocumentDetail extends Omit<DocumentSummary, "lines"> {
  decision: string;
  changes: Change[];
  lines: LineView[];
  email_text: string;
  quotes: Quote[];
  pages: Page[];
  attachment_url: string | null;
  hidden_instruction: string | null;
  draft_email: DraftEmail | null;
  stages: Stage[];
  activity: Activity[];
  order: OrderSummary | null;
}

export type OrderStatus = "confirmed" | "awaiting_confirmation" | "needs_attention";

export interface OrderSummary { po_number: string; supplier: string; order_date: string; lines: number; open_lines: number; status: OrderStatus }

export interface OrderLine {
  line: number;
  item: string;
  quantity: string;
  unit_price: string;
  requested_date: string;
  confirmed_quantity: string | null;
  confirmed_price: string | null;
  confirmed_date: string | null;
  date_status: string;
}

export interface OrderDetail extends Omit<OrderSummary, "lines"> {
  lines: OrderLine[];
  documents: DocumentSummary[];
}

export type HitKind = "document" | "order" | "supplier" | "item";

export interface SearchHit { kind: HitKind; id: string; title: string; subtitle: string; snippet: string | null }

export interface Sample { id: string; title: string; description: string; filename: string; kind: "pdf" | "scan" | "email"; download_url: string }

export interface ApiStatus { reader: string; model_ready: boolean; documents: number; version: string; gate: number }

export interface DocumentList { items: DocumentSummary[]; total: number; counts: Record<Status, number> }

export interface OrderList { items: OrderSummary[]; total: number }

/** A rate with its counts and 95% Wilson interval, as the evaluation reports it. */
export interface Rate { k: number; n: number; rate: number; low: number; high: number }

export interface Quality { summary: Record<string, unknown>; targets: { met: number; not_proven: number; missed: number }; report_url: string }

export type Action = "accept" | "reject" | "ask_supplier" | "reopen";

export interface ActionRequest { action: Action; note?: string; email?: { subject: string; body: string } }
export interface Connector { name: string; kind: "mailbox" | "erp" | "outbox"; status: "connected" | "paused" | string; last_event_at: string | null }
export interface Overview {
  last_24h: { received: number; handled_automatically: number; booked: number; asked_supplier: number; needs_review: number };
  automation_rate: number;
  connectors: Connector[];
  feed: { running: boolean; interval_s: number };
  recent: Activity[];
}
