import { CircleHelp, FileQuestion, Repeat2, ScanLine, ShieldAlert, type LucideIcon } from "lucide-react";
import type { OrderStatus, StageName, Status } from "@/api/types";

/** Label and colour token for each document status. */
export const STATUS: Record<Status, { label: string; tone: Tone }> = {
  processing: { label: "Reading", tone: "muted" },
  needs_review: { label: "Needs you", tone: "review" },
  posted: { label: "Booked automatically", tone: "ok" },
  auto_accepted: { label: "Handled automatically", tone: "ok" },
  ask_supplier: { label: "Asked supplier", tone: "ask" },
  waiting_supplier: { label: "Waiting for supplier", tone: "ask" },
  approved: { label: "Approved", tone: "ok" },
  accepted: { label: "Approved", tone: "ok" },
  rejected: { label: "Rejected", tone: "warn" },
  failed: { label: "Could not read", tone: "warn" },
};
/** Label and tone for a status; an unexpected value from the API shows as itself rather than breaking the view. */
export const statusInfo = (s: string) => STATUS[s as Status] ?? { label: s.replaceAll("_", " "), tone: "muted" as Tone };

export type Tone = "muted" | "review" | "ask" | "ok" | "warn" | "brand";

export const ORDER_STATUS: Record<OrderStatus, { label: string; tone: Tone }> = {
  confirmed: { label: "Confirmed", tone: "ok" },
  awaiting_confirmation: { label: "Awaiting confirmation", tone: "muted" },
  needs_attention: { label: "Needs attention", tone: "review" },
};

/** The document flags the inbox shows as icons. Unknown flags fall back to a generic mark. */
export const FLAGS: Record<string, { label: string; icon: LucideIcon; tone: Tone }> = {
  hidden_instruction: { label: "Hidden instruction found and ignored", icon: ShieldAlert, tone: "warn" },
  scanned: { label: "Scanned document, read by OCR", icon: ScanLine, tone: "muted" },
  follow_up: { label: "Follow-up to an earlier confirmation", icon: Repeat2, tone: "muted" },
  po_not_found: { label: "PO number not found", icon: FileQuestion, tone: "review" },
};
export const flagInfo = (flag: string) => FLAGS[flag] ?? { label: flag.replaceAll("_", " "), icon: CircleHelp, tone: "muted" as Tone };

const FIELD: Record<string, string> = {
  quantity: "Quantity", unit_price: "Price", delivery_date: "Delivery", item: "Item", unit: "Unit",
  po_number: "PO number", supplier_item_code: "Item code", description: "Description", po_line_ref: "Order item", line_ref: "Item reference",
  supplier_name: "Supplier", confirmation_date: "Confirmation date", currency: "Currency", hidden_instruction: "Hidden instruction",
};
export const fieldLabel = (f: string) => FIELD[f] ?? f.replaceAll("_", " ");

export const STAGE_LABEL: Record<StageName, string> = {
  ingest: "Open document", extract: "Read values", verify: "Check evidence", normalise: "Convert units and dates", match: "Identify order items", decide: "Compare with order", confidence: "Check confidence", draft: "Prepare reply",
};
export const STAGES = Object.keys(STAGE_LABEL) as StageName[];

/** CSS classes per tone: text colour, soft background, solid dot. */
export const TONE: Record<Tone, { text: string; soft: string; dot: string }> = {
  muted: { text: "text-muted", soft: "bg-surface-2 text-ink-2", dot: "bg-muted" },
  review: { text: "text-review", soft: "bg-review-soft text-review", dot: "bg-review" },
  ask: { text: "text-ask", soft: "bg-ask-soft text-ask", dot: "bg-ask" },
  ok: { text: "text-ok", soft: "bg-ok-soft text-ok", dot: "bg-ok" },
  warn: { text: "text-warn", soft: "bg-warn-soft text-warn", dot: "bg-warn" },
  brand: { text: "text-brand", soft: "bg-brand-soft text-brand", dot: "bg-brand" },
};
/** "Offline reader" or "AI models" for the reader string the API records; the exact model ids go in a tooltip. */
export const readerName = (reader: string) => (/rule/i.test(reader) ? "Offline reader" : "AI models");

/** Statuses the agent settled on its own; a person can undo them. */
export const AGENT_DONE = new Set<string>(["posted", "auto_accepted", "waiting_supplier"]);
/** Exceptions open in the "Needs you" queue, everything else under "All documents". */
export const docPath = (id: string, status?: string) =>
  `${status === "needs_review" ? "/review" : "/documents"}/d/${encodeURIComponent(id)}`;
/** Internal file names (test cases "d06_….eml", mailbox "mail-<hash>.eml", a bare "attachment.pdf") are not shown; real file names are. */
export const shownFilename = (name: string | null) =>
  (name && !/^([a-z]\d{2}_\w+|mail-[0-9a-f]{12}|attachment)\.\w+$/i.test(name) ? name : null);
