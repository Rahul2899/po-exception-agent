import { toast } from "@/components/Toaster";
import { announceChange, api } from "./client";
import type { Action, ActionRequest, DocumentDetail } from "./types";

const DONE: Record<Action, string> = {
  accept: "Approved and booked to the ERP",
  reject: "Rejected",
  ask_supplier: "Email to the supplier saved (demo outbox)",
  reopen: "Reopened. It is back with you",
};
/** After these, Undo (reopen) brings the document back to the queue. */
const REOPENABLE = new Set(["approved", "accepted", "rejected"]);

/** Apply a person's action, tell every view, and toast the result with Undo (which reopens). */
export async function runAction(id: string, req: ActionRequest): Promise<DocumentDetail | null> {
  try {
    const doc = await api.act(id, req);
    announceChange();
    const undo = REOPENABLE.has(doc.status) && req.action !== "reopen";
    toast(DONE[req.action], undo ? { action: { label: "Undo", run: () => void runAction(id, { action: "reopen" }) } } : {});
    return doc;
  } catch (e) {
    toast((e as Error).message, { error: true });
    return null;
  }
}
