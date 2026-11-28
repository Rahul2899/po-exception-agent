import { ArrowLeft, Check, Clock, Cpu, FileText, Loader2, PanelLeftClose, PanelLeftOpen, RotateCcw, Server, ShieldAlert, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useOutletContext, useParams } from "react-router-dom";
import { runAction } from "@/api/actions";
import { api } from "@/api/client";
import type { Action, DocumentDetail } from "@/api/types";
import { useResource } from "@/api/useResource";
import { Button, ErrorNote, IconButton, NotFound, Skeleton, StatusPill, Tooltip } from "@/components/ui";
import { markSeen } from "@/features/inbox/seen";
import { focusKey } from "@/lib/evidence";
import { ago, cx, when, itemWording } from "@/lib/format";
import { readerName, shownFilename, statusInfo, TONE } from "@/lib/labels";
import { AllLines, Changes } from "./Changes";
import { HandledBy } from "./Handled";
import { ActivityLog, LinkOrder, SentEmail } from "./Panels";
import { Stepper } from "./Stages";
import { Viewer, type Focus } from "./Viewer";
export interface PaneContext { wide: boolean; toggleWide: () => void; back: string }
const POLL_PROCESSING_MS = 2000;
/** A person can approve from these; everything else settled already and only offers Undo. */
const OPEN = new Set(["needs_review", "ask_supplier"]);
const SETTLED = new Set(["posted", "auto_accepted", "approved", "accepted", "rejected"]);
function Header({ doc }: { doc: DocumentDetail }) {
  const { wide, toggleWide, back } = useOutletContext<PaneContext>();
  return (
    <header className="flex items-start gap-2 px-4 pb-3 pt-3 sm:px-5">
      <Link to={back} aria-label="Back to the list" className="-ml-1.5 mt-0.5 grid size-7 shrink-0 place-items-center rounded-md text-ink-2 hover:bg-surface-2 lg:hidden"><ArrowLeft className="size-4" /></Link>
      <span className="hidden lg:block"><IconButton label={wide ? "Show the list" : "Hide the list"} onClick={toggleWide} className="-ml-1.5 size-7">{wide ? <PanelLeftOpen /> : <PanelLeftClose />}</IconButton></span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
          <h1 className="truncate text-lg">{doc.supplier ?? "Unknown supplier"}</h1>
          {doc.status !== "needs_review" && <StatusPill status={doc.status} />}
          <span className="ml-auto"><HandledBy doc={doc} /></span>
        </div>
        <p className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-2">
          {doc.po_number && (doc.order
            ? <Link to={`/orders/${encodeURIComponent(doc.po_number)}`} className="mono link">PO {doc.po_number}</Link>
            : <span className="mono">PO {doc.po_number}</span>)}
          <Tooltip text={when(doc.received_at)}><span tabIndex={0} className="flex items-center gap-1"><Clock className="size-3.5 text-muted" aria-hidden="true" />{ago(doc.received_at)}</span></Tooltip>
          {shownFilename(doc.filename) && <span className="flex min-w-0 items-center gap-1"><FileText className="size-3.5 shrink-0 text-muted" aria-hidden="true" /><span className="truncate">{doc.filename}</span></span>}
          {doc.erp && <Tooltip text={when(doc.erp.booked_at)}><span tabIndex={0} className="flex items-center gap-1 text-ok"><Server className="size-3.5" aria-hidden="true" />Booked to ERP {ago(doc.erp.booked_at)} · {doc.erp.lines} {doc.erp.lines === 1 ? "item" : "items"}</span></Tooltip>}
          <Tooltip text={doc.reader}><span tabIndex={0} className="flex items-center gap-1"><Cpu className="size-3.5 text-muted" aria-hidden="true" />{readerName(doc.reader)}</span></Tooltip>
        </p>
      </div>
    </header>
  );
}
const Undo = ({ act, busy }: { act: (a: Action) => void; busy: Action | null }) => (
  <Button variant="ghost" busy={busy === "reopen"} onClick={() => act("reopen")} title="Reopen: back to the Needs you queue"><RotateCcw /> Undo</Button>
);
/** Only the actions that make sense now: approve or reject an exception; undo what is settled. */
function ActionButtons({ doc, act, busy }: { doc: DocumentDetail; act: (a: Action) => void; busy: Action | null }) {
  if (doc.status === "processing") return <span className="flex items-center gap-2 text-sm text-muted"><Loader2 className="size-4 animate-spin" />Reading</span>;
  if (SETTLED.has(doc.status)) return <Undo act={act} busy={busy} />;
  const open = OPEN.has(doc.status);
  if (!open && doc.status !== "waiting_supplier") return null;
  return (
    <div className="flex flex-wrap gap-2">
      <Button variant={open ? "primary" : "secondary"} busy={busy === "accept"} onClick={() => act("accept")} title="Approve and book to the ERP"><Check />Approve</Button>
      {open ? <Button variant="danger" busy={busy === "reject"} onClick={() => act("reject")}><X /> Reject</Button> : <Undo act={act} busy={busy} />}
    </div>
  );
}
function DecisionBar({ doc, act, busy }: { doc: DocumentDetail; act: (a: Action) => void; busy: Action | null }) {
  const tone = TONE[statusInfo(doc.status).tone];
  return (
    <div className="mx-4 flex flex-wrap items-center gap-x-4 gap-y-2.5 rounded-md border border-line bg-canvas py-2.5 pl-3 pr-2.5 sm:mx-5">
      <span className={cx("h-8 w-1 shrink-0 self-stretch rounded-full", tone.dot)} aria-hidden="true" />
      <p className="min-w-0 flex-1 basis-64 text-base font-medium text-ink">{itemWording(doc.decision)}</p>
      <ActionButtons doc={doc} act={act} busy={busy} />
    </div>
  );
}
function Notices({ doc, onDoc, focus }: { doc: DocumentDetail; onDoc: (d: DocumentDetail) => void; focus: (key: string) => void }) {
  const poMissing = doc.flags.includes("po_not_found") || !doc.order;
  if (!doc.hidden_instruction && !poMissing) return null;
  return (
    <div className="mx-4 mt-2 space-y-2 sm:mx-5">
      {doc.hidden_instruction && (
        <div role="alert" className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border border-warn/30 bg-warn-soft px-3 py-2 text-sm">
          <ShieldAlert className="size-4 shrink-0 text-warn" aria-hidden="true" />
          <span className="font-medium text-warn">Hidden instruction ignored</span>
          <span className="min-w-0 flex-1 basis-40 truncate italic text-ink-2" title={doc.hidden_instruction}>“{doc.hidden_instruction}”</span>
          <button type="button" className="link text-xs" onClick={() => focus(focusKey(null, "hidden_instruction"))}>Show where</button>
        </div>
      )}
      {poMissing && doc.status !== "processing" && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-md border border-review/30 bg-review-soft px-3 py-2 text-sm">
          <span className="min-w-0 flex-1 basis-48 text-review">{doc.po_number ? <>PO <span className="mono">{doc.po_number}</span> is not in your orders.</> : "No PO number found."}</span>
          {(OPEN.has(doc.status) || doc.status === "waiting_supplier") && (
            <div className="flex flex-wrap items-center gap-2">
              <LinkOrder doc={doc} onDoc={onDoc} />
              <Link
                to={`/upload?mode=create${doc.po_number ? `&po=${encodeURIComponent(doc.po_number)}` : ""}${doc.supplier ? `&supplier=${encodeURIComponent(doc.supplier)}` : ""}`}
                className="inline-flex h-7 items-center rounded-md border border-review/40 bg-bg px-2.5 text-xs font-medium text-ink hover:border-review"
              >
                Create PO{doc.po_number ? ` ${doc.po_number}` : ""}
              </Link>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
function DetailSkeleton() {
  return (
    <div className="flex-1 space-y-3 p-5" role="status" aria-label="Loading">
      <Skeleton className="h-6 w-56" /><Skeleton className="h-3.5 w-80" /><Skeleton className="h-12 w-full" />
      <div className="flex gap-4 pt-2"><Skeleton className="h-[60vh] flex-1" /><Skeleton className="hidden h-[60vh] w-80 sm:block" /></div>
    </div>
  );
}
function useDocument(id: string) {
  const [processing, setProcessing] = useState(false);
  const res = useResource(() => api.document(id), id, processing ? POLL_PROCESSING_MS : undefined);
  const busy = res.data?.status === "processing";
  useEffect(() => setProcessing(busy), [busy]);
  useEffect(() => markSeen(id), [id]);
  return res;
}
/** One document: who handled it and how sure it was, the decision, the page with its read values boxed, and the actions left. */
export function DocumentPage() {
  const id = useParams().id ?? "";
  const { data: doc, error, reload, setData } = useDocument(id);
  const [focus, setFocus] = useState<Focus | null>(null);
  const [busy, setBusy] = useState<Action | null>(null);
  useEffect(() => setFocus(null), [id]);
  const pick = (key: string) => setFocus((f) => ({ key, n: (f?.n ?? 0) + 1 }));
  const act = async (action: Action) => {
    setBusy(action);
    const next = await runAction(id, { action });
    setBusy(null);
    if (next) setData(next);
  };
  if (error && !doc) {
    return <div className="flex-1 bg-bg">{error.status === 404 ? <NotFound what="document" /> : <div className="p-5"><ErrorNote message={error.message} onRetry={reload} /></div>}</div>;
  }
  if (!doc || doc.id !== id) return <DetailSkeleton />;
  const showEmail = !!doc.outbox || doc.status === "waiting_supplier" || doc.status === "ask_supplier";
  return (
    <div key={doc.id} className="@container slide-in min-w-0 flex-1 bg-bg">
      <div className="thin-scroll flex h-full flex-col overflow-y-auto @3xl:overflow-hidden">
        <Header doc={doc} />
        <DecisionBar doc={doc} act={(a) => void act(a)} busy={busy} />
        <Notices doc={doc} onDoc={setData} focus={pick} />
        <div className="mt-3 flex flex-col border-t border-line @3xl:min-h-0 @3xl:flex-1 @3xl:flex-row">
          <div className="order-2 h-[75vh] min-w-0 shrink-0 border-y border-line @3xl:order-none @3xl:h-auto @3xl:flex-1 @3xl:border-y-0">
            <Viewer doc={doc} focus={focus} />
          </div>
          <aside aria-label="Details" className="contents @3xl:thin-scroll @3xl:flex @3xl:w-[22rem] @3xl:shrink-0 @3xl:flex-col @3xl:overflow-y-auto @3xl:border-l @3xl:border-line @5xl:w-[26rem]">
            <div className="order-1 p-4 sm:px-5 @3xl:pb-0"><Changes changes={doc.changes} reason={doc.status === "needs_review" ? doc.title : null} onPick={(c) => pick(focusKey(c.line, c.field))} />
              {showEmail && <div className="mt-6"><SentEmail doc={doc} /></div>}
            </div>
            <div className="order-3 space-y-6 p-4 pb-8 sm:px-5">
              <AllLines lines={doc.lines} defaultOpen={doc.changes.length === 0} />
              <section>
                <h2 className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted">How it was checked</h2>
                <Stepper stages={doc.stages} />
              </section>
              <ActivityLog activity={doc.activity} />
            </div>
          </aside>
        </div>
      </div>
    </div>
  );
}
