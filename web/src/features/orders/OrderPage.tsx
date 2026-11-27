import { ArrowLeft, Check, FileUp, Inbox } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { OrderLine } from "@/api/types";
import { useResource } from "@/api/useResource";
import { ErrorNote, NotFound, PageSkeleton, SectionTitle } from "@/components/ui";
import { InboxRow } from "@/features/inbox/InboxRow";
import { docPath } from "@/lib/labels";
import { date } from "@/lib/format";
import { OrderStatusPill } from "./OrdersPage";
/** The confirmed value under the requested one: a check when they match, the supplier's value when it differs. */
function Confirmed({ requested, confirmed }: { requested: string; confirmed: string | null }) {
  if (confirmed === null) return <span className="text-xs text-muted">open</span>;
  if (confirmed !== requested) return <span className="text-xs font-medium text-review"><span aria-label="confirmed as">→</span> {confirmed}</span>;
  return <Check className="size-3.5 text-ok" aria-label="confirmed" />;
}

function Pair({ requested, confirmed }: { requested: string; confirmed: string | null }) {
  return (
    <td className="num py-2 pr-4 align-top">
      <span className="flex items-center gap-1.5 text-ink-2">{requested}<Confirmed requested={requested} confirmed={confirmed} /></span>
    </td>
  );
}

function LineRow({ line }: { line: OrderLine }) {
  return (
    <tr className="border-b border-line">
      <td className="num py-2 pr-3 align-top text-muted">{line.line}</td>
      <td className="py-2 pr-4 align-top font-medium">{line.item}</td>
      <Pair requested={line.quantity} confirmed={line.confirmed_quantity} />
      <Pair requested={line.unit_price} confirmed={line.confirmed_price} />
      <Pair requested={line.requested_date} confirmed={line.confirmed_date} />
      <td className="py-2 align-top text-xs text-ink-2">{line.date_status.replaceAll("_", " ")}</td>
    </tr>
  );
}
/** A line as a small block on phones: requested and confirmed for each field. */
function LineCard({ line }: { line: OrderLine }) {
  const fields = [["Quantity", line.quantity, line.confirmed_quantity], ["Price", line.unit_price, line.confirmed_price], ["Delivery", line.requested_date, line.confirmed_date]] as const;
  return (
    <li className="py-3">
      <p className="font-medium"><span className="num mr-2 text-muted">{line.line}</span>{line.item}</p>
      <dl className="mt-1.5 grid grid-cols-3 gap-2 text-xs">
        {fields.map(([label, requested, confirmed]) => (
          <div key={label}>
            <dt className="text-2xs uppercase tracking-wide text-muted">{label}</dt>
            <dd className="num flex flex-wrap items-center gap-x-1.5 text-ink-2">{requested}<Confirmed requested={requested} confirmed={confirmed} /></dd>
          </div>
        ))}
      </dl>
    </li>
  );
}

/** One purchase order: its lines, what the supplier confirmed for each, and the confirmations received. */
export default function OrderPage() {
  const po = useParams().po ?? "";
  const { data: order, error, reload } = useResource(() => api.order(po), po);
  if (error?.status === 404) return <NotFound what="order" />;
  if (error && !order) return <div className="p-6"><ErrorNote message={error.message} onRetry={reload} /></div>;
  if (!order) return <PageSkeleton />;
  return (
    <div className="thin-scroll h-full overflow-y-auto">
      <div className="mx-auto max-w-[72rem] px-4 py-5 sm:px-6">
        <Link to="/orders" className="inline-flex items-center gap-1 text-xs text-muted hover:text-ink"><ArrowLeft className="size-3.5" />Orders</Link>
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2">
          <h1 className="mono text-lg">PO {order.po_number}</h1>
          <OrderStatusPill status={order.status} />
          <Link to="/upload" className="ml-auto inline-flex h-8 items-center gap-1.5 rounded-md border border-line bg-bg px-3 text-xs font-medium text-ink-2 hover:border-line-strong hover:text-ink">
            <FileUp className="size-3.5" aria-hidden="true" />Upload confirmation
          </Link>
        </div>
        <p className="mt-1 text-sm text-ink-2">{order.supplier} · ordered {date(order.order_date)} · {order.open_lines} of {order.lines.length} items open</p>
        <section className="mt-6">
          <SectionTitle count={order.lines.length}>Order items</SectionTitle>
          <ul className="divide-y divide-line border-y border-line sm:hidden">{order.lines.map((l) => <LineCard key={l.line} line={l} />)}</ul>
          <div className="thin-scroll hidden overflow-x-auto sm:block">
            <table className="w-full min-w-[40rem] text-sm">
              <thead className="text-left text-2xs uppercase tracking-wide text-muted">
                <tr className="border-y border-line">
                  <th className="py-2 pr-3 font-medium">#</th><th className="py-2 pr-4 font-medium">Item</th><th className="py-2 pr-4 font-medium">Quantity</th>
                  <th className="py-2 pr-4 font-medium">Price</th><th className="py-2 pr-4 font-medium">Delivery</th><th className="py-2 font-medium">Delivery status</th>
                </tr>
              </thead>
              <tbody>{order.lines.map((l) => <LineRow key={l.line} line={l} />)}</tbody>
            </table>
          </div>
        </section>
        <section className="mt-8">
          <SectionTitle count={order.documents.length}>Confirmations received</SectionTitle>
          {order.documents.length
            ? <div className="overflow-hidden rounded-md border border-line [&>a:last-child]:border-b-0">{order.documents.map((d) => <InboxRow key={d.id} doc={d} selected={false} to={docPath(d.id, d.status)} />)}</div>
            : <p className="flex items-center gap-2 text-sm text-muted"><Inbox className="size-4" />None yet.</p>}
        </section>
      </div>
    </div>
  );
}
