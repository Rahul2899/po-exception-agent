import { Bot, Link2, Send, User } from "lucide-react";
import { useState } from "react";
import { announceChange, api } from "@/api/client";
import type { Activity, DocumentDetail } from "@/api/types";
import { useResource } from "@/api/useResource";
import { toast } from "@/components/Toaster";
import { Button, SectionTitle, Tooltip } from "@/components/ui";
import { ago, cx, when, itemWording } from "@/lib/format";

type OnDoc = (d: DocumentDetail) => void;
/** The email the agent sent to the supplier (read-only), or its unsent draft. The outbox is simulated. */
export function SentEmail({ doc }: { doc: DocumentDetail }) {
  const sentAt = doc.outbox?.sent_at ?? (doc.status === "waiting_supplier" ? doc.draft_email?.sent_at : null) ?? null;
  const mail = doc.outbox ?? doc.draft_email;
  if (!mail) return null;
  return (
    <section>
      <SectionTitle right={sentAt && <Tooltip text={when(sentAt)}><time tabIndex={0} dateTime={sentAt} className="num text-xs text-ink-2">Sent {ago(sentAt)}</time></Tooltip>}>
        {sentAt ? "Sent to the supplier" : "Draft to the supplier"}
      </SectionTitle>
      <div className="overflow-hidden rounded-md border border-line">
        <p className="flex gap-2 border-b border-line px-3 py-1.5 text-xs"><span className="w-12 shrink-0 text-muted">To</span><span className="truncate">{doc.supplier && mail.to ? `${doc.supplier} <${mail.to}>` : (mail.to ?? doc.supplier ?? "Supplier")}</span></p>
        <p className="flex gap-2 border-b border-line px-3 py-1.5 text-xs"><span className="w-12 shrink-0 text-muted">Subject</span><span className="min-w-0 font-medium">{mail.subject}</span></p>
        <p className="thin-scroll max-h-72 overflow-y-auto whitespace-pre-wrap px-3 py-2 text-sm leading-relaxed text-ink-2">{mail.body}</p>
        <p className="flex items-center gap-1.5 border-t border-line bg-canvas px-3 py-1.5 text-2xs text-muted"><Send className="size-3" aria-hidden="true" />Demo outbox: nothing leaves this computer</p>
      </div>
    </section>
  );
}

/** Re-decide a confirmation against another purchase order, for a missing or mistyped PO number. */
export function LinkOrder({ doc, onDoc }: { doc: DocumentDetail; onDoc: OnDoc }) {
  const [po, setPo] = useState("");
  const [busy, setBusy] = useState(false);
  const orders = useResource(() => api.orders(), "orders");
  const link = async () => {
    setBusy(true);
    try {
      onDoc(await api.link(doc.id, po.trim()));
      announceChange();
      toast(`Linked to PO ${po.trim()} and checked again`);
    } catch (e) {
      toast((e as Error).message, { error: true });
    }
    setBusy(false);
  };
  return (
    <form onSubmit={(e) => { e.preventDefault(); void link(); }} className="flex flex-wrap items-center gap-2">
      <input list="po-options" value={po} onChange={(e) => setPo(e.target.value)} placeholder="PO number" aria-label="PO number to link"
        className="input mono h-7 w-40 text-sm" />
      <datalist id="po-options">
        {orders.data?.items.map((o) => <option key={o.po_number} value={o.po_number}>{o.supplier}</option>)}
      </datalist>
      <Button type="submit" className="h-7" busy={busy} disabled={!po.trim()}><Link2 /> Link to order</Button>
    </form>
  );
}
const ACTIVITY_SHOWN = 4;
const PERSON = new Set(["buyer", "person"]);

/** What happened to this document, newest last, by the agent or a person. */
export function ActivityLog({ activity }: { activity: Activity[] }) {
  const [all, setAll] = useState(false);
  const hidden = all ? 0 : Math.max(0, activity.length - ACTIVITY_SHOWN);
  return (
    <section>
      <SectionTitle count={activity.length} right={hidden > 0 && <button type="button" className="link text-xs" onClick={() => setAll(true)}>Show {hidden} earlier</button>}>Activity</SectionTitle>
      <ol className="relative ml-2.5 border-l border-line">
        {activity.slice(hidden).map((a, i) => (
          <li key={i} className="relative pb-3 pl-5 last:pb-0">
            <span className={cx("absolute -left-[9px] top-0 grid size-[18px] place-items-center rounded-full border border-line bg-bg", PERSON.has(a.who) ? "text-brand" : "text-muted")}>
              {PERSON.has(a.who) ? <User className="size-2.5" aria-label="A person" /> : <Bot className="size-2.5" aria-label="The agent" />}
            </span>
            <p className="text-sm text-ink-2">{itemWording(a.text)}</p>
            <Tooltip text={when(a.at)}><time tabIndex={0} dateTime={a.at} className="text-2xs text-muted">{ago(a.at)}</time></Tooltip>
          </li>
        ))}
      </ol>
    </section>
  );
}
