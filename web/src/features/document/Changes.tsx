import { AlertCircle, ArrowRight, ChevronRight, Crosshair } from "lucide-react";
import { useState } from "react";
import type { Change, LineView } from "@/api/types";
import { Pill, SectionTitle, Tooltip } from "@/components/ui";
import { cx, itemWording } from "@/lib/format";
import { fieldLabel, statusInfo, TONE } from "@/lib/labels";

/** Only what differs from the order. Clicking a change points at it in the document. */
export function Changes({ changes, reason, onPick }: { changes: Change[]; reason: string | null; onPick: (c: Change) => void }) {
  if (!changes.length) {
    return (
      <section>
        <SectionTitle>What changed</SectionTitle>
        {reason
          ? <p className="flex items-start gap-2 rounded-md border border-review/30 bg-review-soft px-3 py-2.5 text-ink-2"><AlertCircle className="mt-0.5 size-4 shrink-0 text-review" aria-hidden="true" />{itemWording(reason)}: nothing differs from the order yet, but a buyer must check it.</p>
          : <p className="flex items-center gap-2 rounded-md border border-line px-3 py-2.5 text-ink-2">All items match the purchase order within tolerance.</p>}
      </section>
    );
  }
  return (
    <section>
      <SectionTitle count={changes.length}>What changed</SectionTitle>
      <ul className="overflow-hidden rounded-md border border-line">
        {changes.map((c, i) => (
          <li key={i} className="border-b border-line last:border-0">
            <button type="button" onClick={() => onPick(c)} className="group flex w-full items-start gap-3 px-3 py-2.5 text-left transition-colors hover:bg-canvas">
              <span className="num mt-px grid h-5 min-w-7 place-items-center rounded-sm bg-surface-2 px-1 text-2xs font-medium text-ink-2">Item {c.line}</span>
              <span className="min-w-0 flex-1">
                <span className="flex items-baseline gap-2">
                  <span className="font-medium">{fieldLabel(c.field)}</span>
                  <span className="truncate text-xs text-muted">{c.item}</span>
                </span>
                <span className="num mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                  <span className="text-muted">Ordered <b className="font-medium">{c.ordered}</b></span>
                  <ArrowRight className="size-3 text-muted" aria-label="to" />
                  <span>Supplier <b className="font-semibold text-ink">{c.confirmed}</b></span>
                  {c.difference && <Pill tone="review" className="ml-1">{c.difference}</Pill>}
                </span>
              </span>
              <Crosshair className="mt-0.5 size-3.5 shrink-0 text-muted opacity-0 transition group-hover:opacity-100" aria-label="Show in document" />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

const Cell = ({ ordered, confirmed }: { ordered: string | null; confirmed: string | null }) => {
  const differs = confirmed !== null && confirmed !== ordered;
  return (
    <td className="px-2 py-1.5 align-top">
      <span className={cx("block", differs ? "font-medium text-ink" : "text-ink-2")}>{confirmed ?? "–"}</span>
      {differs && <span className="block text-2xs text-muted">ordered {ordered ?? "–"}</span>}
    </td>
  );
};

/** Every line; expanded automatically when nothing changed so clean matches show what was verified. */
export function AllLines({ lines, defaultOpen = false }: { lines: LineView[]; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="mb-2 flex min-h-7 w-full items-center gap-2 text-left">
        <ChevronRight className={cx("size-3.5 text-muted transition-transform", open && "rotate-90")} aria-hidden="true" />
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">Order items</h2>
        <span className="num rounded-sm bg-surface-2 px-1.5 text-2xs font-medium text-ink-2">{lines.length}</span>
      </button>
      {open && (
        <div className="fade-in thin-scroll overflow-x-auto rounded-md border border-line">
          <table className="w-full min-w-[30rem] text-xs">
            <thead className="bg-canvas text-left text-2xs uppercase tracking-wide text-muted">
              <tr><th className="px-2 py-1.5 font-medium">Item</th><th className="px-2 py-1.5 font-medium">Qty</th><th className="px-2 py-1.5 font-medium">Price</th><th className="px-2 py-1.5 font-medium">Delivery</th><th className="px-2 py-1.5 font-medium">Outcome</th></tr>
            </thead>
            <tbody className="num">
              {lines.map((l, i) => (
                <tr key={i} className="border-t border-line">
                  <td className="max-w-[9rem] px-2 py-1.5 align-top"><span className="block truncate font-medium" title={l.item}>{l.line ?? "?"} · {l.item}</span></td>
                  <Cell ordered={l.ordered.quantity} confirmed={l.confirmed.quantity} />
                  <Cell ordered={l.ordered.unit_price} confirmed={l.confirmed.unit_price} />
                  <Cell ordered={l.ordered.delivery_date} confirmed={l.parts.length > 1 ? `${l.parts.length} deliveries` : l.confirmed.delivery_date} />
                  <td className="px-2 py-1.5 align-top">
                    <Tooltip text={<>{itemWording(l.reason)}<br />Confidence {Math.round(l.confidence * 100)}%</>}>
                      <span tabIndex={0} className="flex items-center gap-1.5 whitespace-nowrap"><span className={cx("size-1.5 rounded-full", TONE[statusInfo(l.route).tone].dot)} />{statusInfo(l.route).label}</span>
                    </Tooltip>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
