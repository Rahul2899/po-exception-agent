import { Package, Plus, Search, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import type { OrderStatus } from "@/api/types";
import { useResource } from "@/api/useResource";
import { Empty, ErrorNote, Pill, Segmented, Skeleton } from "@/components/ui";
import { cx, date, int } from "@/lib/format";
import { ORDER_STATUS, TONE } from "@/lib/labels";
const FILTERS: (OrderStatus | "all")[] = ["all", "needs_attention", "awaiting_confirmation", "confirmed"];
export function OrderStatusPill({ status }: { status: OrderStatus }) {
  const s = ORDER_STATUS[status];
  return <Pill tone={s.tone}><span className={cx("size-1.5 rounded-full", TONE[s.tone].dot)} />{s.label}</Pill>;
}
/** Every purchase order with how much of it the supplier has confirmed. */
export default function OrdersPage() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const filter = (params.get("status") ?? "all") as OrderStatus | "all";
  const [draft, setDraft] = useState(q);
  const navigate = useNavigate();
  useEffect(() => {
    const timer = window.setTimeout(() => draft !== q && setParams((p) => { if (draft) p.set("q", draft); else p.delete("q"); return p; }, { replace: true }), 250);
    return () => window.clearTimeout(timer);
  }, [draft, q, setParams]);
  const { data, error, reload } = useResource(() => api.orders(q), `orders:${q}`);
  const items = data?.items.filter((o) => filter === "all" || o.status === filter) ?? [];
  const count = (f: OrderStatus | "all") => data?.items.filter((o) => f === "all" || o.status === f).length;
  return (
    <div className="thin-scroll h-full overflow-y-auto">
      <div className="mx-auto max-w-[72rem] px-4 py-5 sm:px-6">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-lg">Orders</h1>
          {data && <span className="num text-sm text-muted">{int(data.total)}</span>}
          <label className="relative ml-auto w-full sm:w-64">
            <span className="sr-only">Search orders</span>
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted" aria-hidden="true" />
            <input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="PO number, supplier or item" className="input w-full pl-8 pr-7" />
            {draft && <button type="button" aria-label="Clear search" onClick={() => setDraft("")} className="absolute right-2 top-1/2 -translate-y-1/2 text-muted hover:text-ink"><X className="size-3.5" /></button>}
          </label>
          <Link to="/upload?mode=create" className="inline-flex h-8 items-center gap-1.5 rounded-md bg-brand px-3 text-sm font-medium text-bg hover:brightness-110">
            <Plus className="size-3.5" aria-hidden="true" />New PO
          </Link>
        </div>
        <Segmented label="Filter by status" className="mt-4 w-fit max-w-full" value={filter} onChange={(f) => setParams((p) => { p.set("status", f); return p; }, { replace: true })}
          options={FILTERS.map((f) => ({ id: f, label: f === "all" ? "All" : ORDER_STATUS[f].label, count: count(f) }))} />
        {error && !data && <div className="mt-4"><ErrorNote message={error.message} onRetry={reload} /></div>}
        {!data && !error && <div className="mt-2 space-y-2">{Array.from({ length: 8 }, (_, i) => <Skeleton key={i} className="h-9 w-full" />)}</div>}
        {data && !items.length && <Empty icon={<Package />} title="No orders match">Try another PO number or supplier.</Empty>}
        {items.length > 0 && (
          <table className="mt-3 w-full text-sm">
            <thead className="text-left text-2xs uppercase tracking-wide text-muted">
              <tr className="border-b border-line">
                <th className="py-2 pr-3 font-medium">PO number</th>
                <th className="py-2 pr-3 font-medium">Supplier</th>
                <th className="hidden py-2 pr-3 font-medium sm:table-cell">Order date</th>
                <th className="hidden py-2 pr-3 text-right font-medium md:table-cell">Items</th>
                <th className="hidden py-2 pr-3 text-right font-medium md:table-cell">Open</th>
                <th className="py-2 font-medium"><span className="sr-only sm:not-sr-only">Status</span></th>
              </tr>
            </thead>
            <tbody>
              {items.map((o) => (
                <tr key={o.po_number} onClick={() => navigate(`/orders/${encodeURIComponent(o.po_number)}`)} className="cursor-pointer border-b border-line transition-colors hover:bg-canvas">
                  <td className="py-2 pr-3"><Link to={`/orders/${encodeURIComponent(o.po_number)}`} onClick={(e) => e.stopPropagation()} className="mono font-medium">{o.po_number}</Link></td>
                  <td className="max-w-[10rem] truncate py-2 pr-3 sm:max-w-none">{o.supplier}</td>
                  <td className="num hidden py-2 pr-3 text-ink-2 sm:table-cell">{date(o.order_date)}</td>
                  <td className="num hidden py-2 pr-3 text-right text-ink-2 md:table-cell">{o.lines}</td>
                  <td className={cx("num hidden py-2 pr-3 text-right md:table-cell", o.open_lines ? "font-medium" : "text-muted")}>{o.open_lines}</td>
                  <td className="py-2 text-right sm:text-left"><OrderStatusPill status={o.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
