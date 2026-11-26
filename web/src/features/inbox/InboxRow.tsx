import { Loader2 } from "lucide-react";
import type { Ref } from "react";
import { Link } from "react-router-dom";
import type { DocumentSummary } from "@/api/types";
import { Tooltip } from "@/components/ui";
import { ago, cx, when, itemWording } from "@/lib/format";
import { flagInfo, statusInfo, TONE } from "@/lib/labels";
import { isUnread } from "./seen";

function StatusMark({ doc }: { doc: DocumentSummary }) {
  const s = statusInfo(doc.status);
  if (doc.status === "processing") return <Loader2 className="size-3.5 animate-spin text-brand" aria-label="Processing" />;
  return (
    <Tooltip text={s.label}>
      <span className="grid size-3.5 place-items-center" role="img" aria-label={s.label}>
        <span className={cx("size-2 rounded-full", TONE[s.tone].dot)} />
      </span>
    </Tooltip>
  );
}

function Flags({ flags }: { flags: string[] }) {
  return (
    <span className="flex shrink-0 items-center gap-1">
      {flags.map((f) => {
        const info = flagInfo(f);
        return (
          <Tooltip key={f} text={info.label}>
            <span role="img" aria-label={info.label} className={cx("grid size-4 place-items-center", TONE[info.tone].text)}><info.icon className="size-3.5" /></span>
          </Tooltip>
        );
      })}
    </span>
  );
}

/** One document in a list: status, supplier, the one-line title, PO, flags and when it arrived. `arrived` slides in a row that came in live. */
export function InboxRow({ doc, selected, arrived = false, to, ref }: { doc: DocumentSummary; selected: boolean; arrived?: boolean; to: string; ref?: Ref<HTMLAnchorElement> }) {
  const unread = isUnread(doc);
  return (
    <Link ref={ref} to={to} aria-current={selected ? "true" : undefined}
      className={cx("group relative flex gap-3 border-b border-line px-4 py-2.5 transition-colors", arrived && "arrive", selected ? "bg-brand-soft" : "hover:bg-canvas")}>
      {selected && <span className="absolute inset-y-0 left-0 w-0.5 bg-brand" aria-hidden="true" />}
      <span className="mt-[3px] shrink-0"><StatusMark doc={doc} /></span>
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline gap-2">
          <span className={cx("truncate", unread ? "font-semibold text-ink" : "font-medium text-ink")}>{doc.supplier ?? "Unknown supplier"}</span>
          {unread && <span className="size-1.5 shrink-0 self-center rounded-full bg-brand" aria-label="New" />}
          <time dateTime={doc.received_at} title={when(doc.received_at)} className="num ml-auto shrink-0 text-xs text-muted">{ago(doc.received_at)}</time>
        </span>
        <span className="mt-0.5 flex items-center gap-2">
          <span className={cx("min-w-0 flex-1 truncate", doc.status === "processing" ? "text-muted" : "text-ink-2")}>{doc.status === "processing" ? "Reading the document…" : itemWording(doc.title)}</span>
          <Flags flags={doc.flags} />
          <span className="mono shrink-0 text-xs text-muted">{doc.po_number ?? "no PO"}</span>
        </span>
      </span>
    </Link>
  );
}
