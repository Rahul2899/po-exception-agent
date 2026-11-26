import { CheckCheck, Inbox as InboxIcon, Search, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Outlet, useParams, useSearchParams } from "react-router-dom";
import { runAction } from "@/api/actions";
import { api } from "@/api/client";
import type { DocumentSummary, Status } from "@/api/types";
import { useResource } from "@/api/useResource";
import { Empty, ErrorNote, Kbd, Segmented, Skeleton } from "@/components/ui";
import { cx, int } from "@/lib/format";
import { useArrivals } from "@/lib/useArrivals";
import type { PaneContext } from "@/features/document/DocumentPage";
import { InboxRow } from "./InboxRow";
import { useListKeys } from "./useListKeys";

export type ListMode = "review" | "all";
/** Status filters for All documents; `short` shows when the list is narrow next to an open document. Empty ones are hidden. */
const TABS: { id: string; label: string; short: string; statuses: Status[] | null }[] = [
  { id: "all", label: "All", short: "All", statuses: null },
  { id: "auto", label: "Booked automatically", short: "Booked", statuses: ["posted", "auto_accepted"] },
  { id: "asked", label: "Asked supplier", short: "Asked", statuses: ["ask_supplier"] },
  { id: "waiting", label: "Waiting for supplier", short: "Waiting", statuses: ["waiting_supplier"] },
  { id: "review", label: "Needs you", short: "You", statuses: ["needs_review", "processing", "failed"] },
  { id: "approved", label: "Approved", short: "Approved", statuses: ["approved", "accepted"] },
  { id: "rejected", label: "Rejected", short: "Rejected", statuses: ["rejected"] },
];
const LIST_LIMIT = 200;
const inTab = (tab: (typeof TABS)[number], d: DocumentSummary) => !tab.statuses || tab.statuses.includes(d.status);
const oldestFirst = (a: DocumentSummary, b: DocumentSummary) => a.received_at.localeCompare(b.received_at);

/** The list, refreshed by live events. "Needs you" asks the API for exceptions only, so none is cut off by the limit. */
function useDocuments(mode: ListMode, q: string) {
  const status = mode === "review" ? "needs_review" : undefined;
  return useResource(() => api.documents({ q, status, limit: LIST_LIMIT }), `${mode}:${q}`);
}

function ListSkeleton() {
  return (
    <div aria-label="Loading" role="status">
      {Array.from({ length: 8 }, (_, i) => (
        <div key={i} className="flex gap-3 border-b border-line px-4 py-3">
          <Skeleton className="mt-1 size-2.5 rounded-full" />
          <div className="flex-1 space-y-2"><Skeleton className="h-3.5 w-2/5" /><Skeleton className="h-3 w-4/5" /></div>
        </div>
      ))}
    </div>
  );
}

function EmptyList({ mode, filtered }: { mode: ListMode; filtered: boolean }) {
  if (filtered) return <Empty icon={<InboxIcon />} title="Nothing here" />;
  if (mode === "review") return <Empty icon={<CheckCheck />} title="Nothing needs you">The agent handles new mail as it arrives.</Empty>;
  return <Empty icon={<InboxIcon />} title="No documents yet">They appear here as the mailbox receives them.</Empty>;
}

function NoSelection({ count, mode }: { count: number; mode: ListMode }) {
  return (
    <div className="hidden flex-1 flex-col items-center justify-center gap-4 bg-canvas text-center lg:flex">
      <InboxIcon className="size-8 text-line-strong" aria-hidden="true" />
      <p className="text-ink-2">{count ? `${int(count)} ${mode === "review" ? "waiting" : "in this view"}` : "Nothing selected"}</p>
      <div className="flex gap-4 text-xs text-muted">
        <span className="flex items-center gap-1"><Kbd>J</Kbd><Kbd>K</Kbd> move</span>
        <span className="flex items-center gap-1"><Kbd>↵</Kbd> open</span>
        <span className="flex items-center gap-1"><Kbd>E</Kbd> approve</span>
        <span className="flex items-center gap-1"><Kbd>R</Kbd> reject</span>
      </div>
    </div>
  );
}

/** The filter box: typing updates the URL after a short pause, so a link keeps the filter. */
function useFilterParam() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const [draft, setDraft] = useState(q);
  useEffect(() => setDraft(q), [q]);
  useEffect(() => {
    const timer = window.setTimeout(() => draft !== q && setParams((p) => { if (draft) p.set("q", draft); else p.delete("q"); return p; }, { replace: true }), 250);
    return () => window.clearTimeout(timer);
  }, [draft, q, setParams]);
  return { params, setParams, q, draft, setDraft };
}

/** "Needs you" (exceptions, oldest first) or "All documents" (newest first, by status), with the document pane beside it. */
export default function InboxPage({ mode }: { mode: ListMode }) {
  const { id } = useParams();
  const { params, setParams, q, draft, setDraft } = useFilterParam();
  const tab = mode === "review" ? TABS[0] : TABS.find((t) => t.id === params.get("view")) ?? TABS[0];
  const { data, error, loading, reload } = useDocuments(mode, q);
  const items = useMemo(() => (mode === "review" ? [...(data?.items ?? [])].sort(oldestFirst) : data?.items ?? []), [data, mode]);
  const visible = useMemo(() => items.filter((d) => inTab(tab, d)), [items, tab]);
  const counts = useMemo(() => Object.fromEntries(TABS.map((t) => [t.id, items.filter((d) => inTab(t, d)).length])), [items]);
  const arrived = useArrivals(useMemo(() => (data ? items.map((d) => d.id) : null), [data, items]));
  const search = params.toString() ? `?${params.toString()}` : "";
  const base = mode === "review" ? "/review" : "/documents";
  const rows = useRef(new Map<string, HTMLAnchorElement>());
  const selected = useListKeys(visible, id, base, search, (doc, action) => void runAction(doc.id, { action }));
  const loaded = visible.length > 0;
  useEffect(() => { if (selected) rows.current.get(selected)?.scrollIntoView({ block: "nearest" }); }, [selected, loaded]);
  const [wide, setWide] = useState(false);
  const pane: PaneContext = { wide, toggleWide: () => setWide((w) => !w), back: `${base}${search}` };
  const setTab = (t: string) => setParams((p) => { p.set("view", t); return p; }, { replace: true });
  const title = mode === "review" ? "Needs you" : "All documents";
  return (
    <div className="flex h-full">
      <section aria-label={title} className={cx("@container flex min-w-0 flex-col border-r border-line", id ? cx("hidden w-[21rem] shrink-0 xl:w-[24rem]", !wide && "lg:flex") : "w-full lg:w-[24rem] lg:shrink-0 xl:w-[28rem]")}>
        <div className={cx("shrink-0 border-b border-line px-4 pt-3", mode === "review" && "pb-3")}>
          <div className="flex items-center gap-3">
            <h1 className="shrink-0 text-md">{title}</h1>
            {mode === "review" && data && <span className="num text-sm text-muted">{int(items.length)}</span>}
            <label className="relative ml-auto w-full max-w-[15rem]">
              <span className="sr-only">Filter</span>
              <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted" aria-hidden="true" />
              <input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Filter" className="input h-7 w-full pl-8 pr-7 text-sm" />
              {draft && <button type="button" aria-label="Clear filter" onClick={() => setDraft("")} className="absolute right-1.5 top-1/2 -translate-y-1/2 text-muted hover:text-ink"><X className="size-3.5" /></button>}
            </label>
          </div>
          {mode === "all" && (
            <Segmented label="Filter by status" className="my-2.5" value={tab.id} onChange={setTab}
              options={TABS.filter((t) => !data || counts[t.id] > 0 || t.id === tab.id || t.id === "all")
                .map((t) => ({ id: t.id, label: t.label, short: t.short, count: data ? counts[t.id] : undefined }))} />
          )}
        </div>
        <div className="thin-scroll min-h-0 flex-1 overflow-y-auto">
          {error && !data && <div className="p-4"><ErrorNote message={error.message} onRetry={reload} /></div>}
          {loading && !data && !error && <ListSkeleton />}
          {data && !visible.length && <EmptyList mode={mode} filtered={!!q || items.length > 0} />}
          {visible.map((d) => (
            <InboxRow key={d.id} doc={d} selected={d.id === selected} arrived={arrived.has(d.id)} to={`${base}/d/${encodeURIComponent(d.id)}${search}`}
              ref={(el) => { if (el) rows.current.set(d.id, el); else rows.current.delete(d.id); }} />
          ))}
          {data && data.total > items.length && <p className="px-4 py-3 text-center text-xs text-muted">Newest {int(items.length)} of {int(data.total)}. Filter to find older ones.</p>}
        </div>
      </section>
      {id ? <Outlet context={pane} /> : <NoSelection count={visible.length} mode={mode} />}
    </div>
  );
}
