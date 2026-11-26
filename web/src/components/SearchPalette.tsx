import { Building2, FileText, Loader2, Package, Search, Tag } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import type { HitKind, SearchHit } from "@/api/types";
import { cx } from "@/lib/format";
import { Kbd } from "./ui";

const GROUPS: { kind: HitKind; label: string; icon: typeof FileText }[] = [
  { kind: "document", label: "Documents", icon: FileText },
  { kind: "order", label: "Orders", icon: Package },
  { kind: "supplier", label: "Suppliers", icon: Building2 },
  { kind: "item", label: "Items", icon: Tag },
];

/** Where a hit leads. Suppliers and items open the list they narrow down. */
const target = (h: SearchHit) => ({
  document: `/documents/d/${encodeURIComponent(h.id)}`,
  order: `/orders/${encodeURIComponent(h.id)}`,
  supplier: `/documents?q=${encodeURIComponent(h.title)}`,
  item: `/orders?q=${encodeURIComponent(h.title)}`,
})[h.kind];

/** Bold the words of the query inside a snippet. */
function Marked({ text, q }: { text: string; q: string }) {
  const words = q.trim().split(/\s+/).filter((w) => w.length > 1).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!words.length) return <>{text}</>;
  const parts = text.split(new RegExp(`(${words.join("|")})`, "gi"));
  return <>{parts.map((p, i) => (i % 2 ? <b key={i} className="font-semibold text-ink">{p}</b> : p))}</>;
}

const DEBOUNCE_MS = 140;

function useSearch(q: string) {
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [state, setState] = useState<"idle" | "loading" | "error">("idle");
  useEffect(() => {
    if (!q.trim()) { setHits([]); setState("idle"); return; }
    let live = true;
    setState("loading");
    const timer = window.setTimeout(() => {
      api.search(q).then((r) => { if (live) { setHits(r.hits); setState("idle"); } }, () => live && setState("error"));
    }, DEBOUNCE_MS);
    return () => { live = false; window.clearTimeout(timer); };
  }, [q]);
  return { hits, state };
}

export function SearchPalette({ onClose }: { onClose: () => void }) {
  const [q, setQ] = useState("");
  const [cursor, setCursor] = useState(0);
  const { hits, state } = useSearch(q);
  const navigate = useNavigate();
  const list = useRef<HTMLDivElement>(null);
  const ordered = useMemo(() => GROUPS.flatMap((g) => hits.filter((h) => h.kind === g.kind)), [hits]);
  useEffect(() => setCursor(0), [hits]);
  useEffect(() => { list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" }); }, [cursor]);

  const open = (h: SearchHit) => { onClose(); navigate(target(h)); };
  const onKey = (e: KeyboardEvent) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step && ordered.length) { e.preventDefault(); setCursor((c) => (c + step + ordered.length) % ordered.length); }
    if (e.key === "Enter" && ordered[cursor]) open(ordered[cursor]);
    if (e.key === "Escape") onClose();
  };

  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center bg-black/35 px-3 pt-[10vh] backdrop-blur-[1px] fade-in" onMouseDown={onClose}>
      <div role="dialog" aria-modal="true" aria-label="Search" onMouseDown={(e) => e.stopPropagation()}
        className="pop-in w-full max-w-[38rem] overflow-hidden rounded-lg border border-line bg-bg shadow-pop">
        <div className="flex h-12 items-center gap-2.5 border-b border-line px-4">
          {state === "loading" ? <Loader2 className="size-4 animate-spin text-muted" aria-hidden="true" /> : <Search className="size-4 text-muted" aria-hidden="true" />}
          <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={onKey} placeholder="Search documents, orders, suppliers, items"
            role="combobox" aria-expanded={ordered.length > 0} aria-controls="search-results" aria-activedescendant={ordered[cursor] ? `hit-${cursor}` : undefined}
            className="h-full min-w-0 flex-1 bg-transparent text-base outline-none" />
          <Kbd>Esc</Kbd>
        </div>
        <div ref={list} id="search-results" role="listbox" className="thin-scroll max-h-[min(26rem,60vh)] overflow-y-auto p-1.5">
          {!q.trim() && <p className="px-3 py-6 text-center text-sm text-muted">Type a PO number, supplier, item or any word from a document.</p>}
          {q.trim() && state === "idle" && !ordered.length && <p className="px-3 py-6 text-center text-sm text-muted">No matches for “{q}”.</p>}
          {state === "error" && <p className="px-3 py-6 text-center text-sm text-warn">Search is not available right now.</p>}
          {GROUPS.map((g) => {
            const group = ordered.filter((h) => h.kind === g.kind);
            if (!group.length) return null;
            return (
              <div key={g.kind} role="group" aria-label={g.label} className="mb-1">
                <p className="px-2.5 pb-1 pt-2 text-2xs font-semibold uppercase tracking-wide text-muted">{g.label}</p>
                {group.map((h) => {
                  const i = ordered.indexOf(h);
                  return (
                    <div key={`${h.kind}-${h.id}`} id={`hit-${i}`} role="option" aria-selected={i === cursor} onMouseMove={() => setCursor(i)} onClick={() => open(h)}
                      className={cx("flex cursor-pointer items-start gap-3 rounded-md px-2.5 py-2", i === cursor && "bg-surface-2")}>
                      <g.icon className={cx("mt-0.5 size-4 shrink-0", i === cursor ? "text-brand" : "text-muted")} aria-hidden="true" />
                      <div className="min-w-0 flex-1">
                        <p className="flex items-baseline gap-2"><span className="min-w-0 flex-1 truncate font-medium">{h.title}</span><span className="max-w-[45%] shrink-0 truncate text-xs text-muted">{h.subtitle}</span></p>
                        {h.snippet && <p className="mt-0.5 line-clamp-1 text-xs text-ink-2"><Marked text={h.snippet} q={q} /></p>}
                      </div>
                    </div>
                  );
                })}
              </div>
            );
          })}
        </div>
        <div className="flex items-center gap-4 border-t border-line bg-canvas px-4 py-2 text-2xs text-muted">
          <span className="flex items-center gap-1"><Kbd>↑</Kbd><Kbd>↓</Kbd> move</span>
          <span className="flex items-center gap-1"><Kbd>↵</Kbd> open</span>
        </div>
      </div>
    </div>
  );
}
