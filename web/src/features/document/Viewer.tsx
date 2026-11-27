import { Download, FileText, Mail, Minus, Plus, SearchX } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { apiUrl } from "@/api/client";
import type { Box, DocumentDetail, Page, Quote } from "@/api/types";
import { IconButton, Tooltip } from "@/components/ui";
import { focusKey, segment } from "@/lib/evidence";
import { cx } from "@/lib/format";
import { fieldLabel } from "@/lib/labels";

/** A change the buyer clicked: the box or quote to scroll to and pulse. `n` makes a repeated click count. */
export interface Focus { key: string; n: number }

const INJECTION = "hidden_instruction";
const ZOOMS = [50, 75, 100, 125, 150, 200];
/** Breathing room around the words a box marks, in screen pixels. */
const PAD_X = 3;
const PAD_Y = 2;

function pulse(el: Element) {
  el.scrollIntoView({ block: "center", inline: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  el.classList.remove("pulse");
  void (el as HTMLElement).offsetWidth;
  el.classList.add("pulse");
}

function BoxMark({ box, quote, changed }: { box: Box; quote: Quote | undefined; changed: string | undefined }) {
  const key = focusKey(box.line, box.field);
  const tip = (
    <span className="block">
      <span className="block font-medium">{box.line !== null ? `Item ${box.line} · ` : ""}{fieldLabel(box.field)}</span>
      {quote && <span className="mono block opacity-90">“{quote.text}”</span>}
      {changed && <span className="block">{changed}</span>}
      <span className="block opacity-75">{box.verified ? "Checked against the page text" : "Not confirmed by the page text"}</span>
    </span>
  );
  return (
    <Tooltip text={tip}>
      <button type="button" data-key={key} data-verified={box.verified} aria-label={`${fieldLabel(box.field)}${quote ? `: ${quote.text}` : ""}`}
        className={cx("box", changed && "changed", box.field === INJECTION && "inj")}
        style={{ left: `calc(${box.x * 100}% - ${PAD_X}px)`, top: `calc(${box.y * 100}% - ${PAD_Y}px)`, width: `calc(${box.w * 100}% + ${2 * PAD_X}px)`, height: `calc(${box.h * 100}% + ${2 * PAD_Y}px)` }} />
    </Tooltip>
  );
}

function PageImage({ page, doc, changes }: { page: Page; doc: DocumentDetail; changes: Map<string, string> }) {
  const quoteFor = (b: Box) => doc.quotes.find((q) => q.field === b.field && q.line === b.line);
  return (
    <div id={`page-${page.page}`} className="relative mx-auto bg-white shadow-[0_0_0_1px_var(--line),0_2px_8px_rgb(0_0_0/0.06)]" style={{ aspectRatio: `${page.width} / ${page.height}` }}>
      <img src={apiUrl(page.image_url)} alt={`Page ${page.page}`} width={page.width} height={page.height} className="absolute inset-0 size-full select-none" draggable={false} />
      {page.boxes.map((b, i) => <BoxMark key={i} box={b} quote={quoteFor(b)} changed={changes.get(focusKey(b.line, b.field))} />)}
    </div>
  );
}

function Pages({ doc, changes, zoom }: { doc: DocumentDetail; changes: Map<string, string>; zoom: number }) {
  const scroller = useRef<HTMLDivElement>(null);
  const jump = (n: number) => scroller.current?.querySelector(`#page-${n}`)?.scrollIntoView({ block: "start", behavior: "smooth" });
  return (
    <div className="flex min-h-0 flex-1">
      {doc.pages.length > 1 && (
        <div className="thin-scroll hidden w-20 shrink-0 space-y-2 overflow-y-auto border-r border-line bg-canvas p-2 sm:block" aria-label="Pages">
          {doc.pages.map((p) => (
            <button key={p.page} type="button" onClick={() => jump(p.page)} className="block w-full text-center text-2xs text-muted hover:text-ink">
              <img src={apiUrl(p.image_url)} alt="" className="mb-1 w-full rounded-sm border border-line bg-white" loading="lazy" />
              {p.page}
            </button>
          ))}
        </div>
      )}
      <div ref={scroller} className="thin-scroll min-w-0 flex-1 overflow-auto bg-canvas p-4">
        <div className="mx-auto space-y-4" style={{ width: `${zoom}%` }}>
          {doc.pages.map((p) => <PageImage key={p.page} page={p} doc={doc} changes={changes} />)}
        </div>
      </div>
    </div>
  );
}

function EmailText({ doc, changes }: { doc: DocumentDetail; changes: Map<string, string> }) {
  const quotes = useMemo(() => (doc.hidden_instruction ? [...doc.quotes, { text: doc.hidden_instruction, field: INJECTION, line: null, verified: true }] : doc.quotes), [doc]);
  const segs = useMemo(() => segment(doc.email_text, quotes), [doc.email_text, quotes]);
  if (!doc.email_text.trim()) return <p className="p-6 text-center text-muted">No email text with this document.</p>;
  return (
    <div className="thin-scroll min-h-0 flex-1 overflow-auto bg-canvas p-4">
      <pre className="mx-auto max-w-[44rem] whitespace-pre-wrap break-words rounded-md border border-line bg-bg p-5 font-mono text-sm leading-6">
        {segs.map((s, i) => {
          if (!s.quote) return <span key={i}>{s.text}</span>;
          const key = focusKey(s.quote.line, s.quote.field);
          return (
            <mark key={i} data-key={key} data-verified={s.quote.verified} title={`${fieldLabel(s.quote.field)}${s.quote.verified ? "" : " (not found in the document)"}`}
              className={cx("ev", changes.has(key) && "changed", s.quote.field === INJECTION && "inj")}>{s.text}</mark>
          );
        })}
      </pre>
    </div>
  );
}

type Tab = "pages" | "pdf" | "email";

/** The supplier's document: rendered pages with the read values boxed, inline PDF preview, or the email with quotes marked. */
export function Viewer({ doc, focus }: { doc: DocumentDetail; focus: Focus | null }) {
  const hasInlinePdf = doc.pages.length === 0 && Boolean(doc.attachment_url) && /\.pdf$/i.test(doc.filename ?? "");
  const [tab, setTab] = useState<Tab>(doc.pages.length ? "pages" : hasInlinePdf ? "pdf" : "email");
  const [zoom, setZoom] = useState(100);
  const root = useRef<HTMLDivElement>(null);
  const changes = useMemo(() => new Map(doc.changes.map((c) => [focusKey(c.line, c.field), `${c.ordered} → ${c.confirmed}`])), [doc.changes]);
  const missing = useMemo(() => notOnPage(doc), [doc]);

  useEffect(() => {
    if (!focus) return;
    const onPage = doc.pages.some((p) => p.boxes.some((b) => focusKey(b.line, b.field) === focus.key));
    setTab(onPage ? "pages" : "email");
    const timer = window.setTimeout(() => {
      const el = root.current?.querySelector(`[data-key="${CSS.escape(focus.key)}"]`);
      if (el) pulse(el);
    }, 60);
    return () => window.clearTimeout(timer);
  }, [focus, doc.pages]);

  const step = (d: number) => setZoom((z) => ZOOMS[Math.min(ZOOMS.length - 1, Math.max(0, ZOOMS.indexOf(z) + d))]);
  const tabCls = (on: boolean) => cx("flex h-10 items-center gap-1.5 border-b-2 px-1 text-sm transition-colors", on ? "border-ink font-medium text-ink" : "border-transparent text-muted hover:text-ink");
  return (
    <div ref={root} className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-center gap-4 border-b border-line px-4">
        <div role="tablist" aria-label="Document view" className="flex gap-4">
          {doc.pages.length > 0 && <button role="tab" aria-selected={tab === "pages"} className={tabCls(tab === "pages")} onClick={() => setTab("pages")}><FileText className="size-4" aria-hidden="true" />Document<span className="num text-xs text-muted">{doc.pages.length}</span></button>}
          {hasInlinePdf && <button role="tab" aria-selected={tab === "pdf"} className={tabCls(tab === "pdf")} onClick={() => setTab("pdf")}><FileText className="size-4" aria-hidden="true" />PDF</button>}
          <button role="tab" aria-selected={tab === "email"} className={tabCls(tab === "email")} onClick={() => setTab("email")}><Mail className="size-4" aria-hidden="true" />{hasInlinePdf ? "Extracted text" : "Email"}</button>
        </div>
        <div className="ml-auto flex items-center gap-0.5">
          {tab === "pages" && <>
            <IconButton label="Zoom out" onClick={() => step(-1)} disabled={zoom === ZOOMS[0]}><Minus /></IconButton>
            <button type="button" onClick={() => setZoom(100)} className="num w-12 rounded-sm text-center text-xs text-ink-2 hover:bg-surface-2" aria-label="Fit to width">{zoom}%</button>
            <IconButton label="Zoom in" onClick={() => step(1)} disabled={zoom === ZOOMS[ZOOMS.length - 1]}><Plus /></IconButton>
          </>}
          {doc.attachment_url && <a href={apiUrl(doc.attachment_url)} target="_blank" rel="noreferrer" aria-label="Download the original" title="Download the original" className="grid size-8 place-items-center rounded-md text-ink-2 hover:bg-surface-2 hover:text-ink"><Download className="size-4" /></a>}
        </div>
      </div>
      {tab === "pages"
        ? <Pages doc={doc} changes={changes} zoom={zoom} />
        : tab === "pdf" && doc.attachment_url
          ? <iframe src={apiUrl(doc.attachment_url)} title={doc.filename ?? "Uploaded PDF"} className="min-h-0 flex-1 w-full bg-canvas" />
          : <EmailText doc={doc} changes={changes} />}
      {tab === "pages" && <NotFound quotes={missing} />}
    </div>
  );
}

/** The API marks a quote it could not place on a page with this `where`. */
const NOT_ON_PAGE = "not found on the page";
/** Line references ("Item 1") are bookkeeping, not values a person checks; the locator does not place them yet. */
const NOT_CHECKED = new Set(["line_ref", "po_line_ref"]);
const quoteLabel = (q: Quote) => `${q.line !== null ? `item ${q.line} ` : ""}${fieldLabel(q.field).toLowerCase()} “${q.text}”`;
/** Values the reader reported whose words were not found in the document or not placed on a page. */
const notOnPage = (doc: DocumentDetail): Quote[] =>
  doc.pages.length ? doc.quotes.filter((q) => (!q.verified || q.where === NOT_ON_PAGE) && !NOT_CHECKED.has(q.field)) : [];
/** One quiet line, only when something could not be found on the page. */
function NotFound({ quotes }: { quotes: Quote[] }) {
  if (!quotes.length) return null;
  return (
    <p className="flex shrink-0 items-center gap-1.5 border-t border-line px-4 py-1.5 text-xs text-ink-2">
      <SearchX className="size-3.5 shrink-0 text-warn" aria-hidden="true" />
      <span className="min-w-0 truncate" title={quotes.map(quoteLabel).join(" · ")}>Not found on the page: {quotes.map(quoteLabel).join(", ")}</span>
    </p>
  );
}
