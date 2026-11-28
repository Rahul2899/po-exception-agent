import { ArrowRight, Check, CheckCheck, CircleAlert, FileUp, FlaskConical, Inbox, Mail, Reply, RotateCcw, Send, Server, X, type LucideIcon } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { runAction } from "@/api/actions";
import { api } from "@/api/client";
import { onLive } from "@/api/live";
import type { Activity, DocumentSummary, Overview } from "@/api/types";
import { useResource } from "@/api/useResource";
import { Button, ErrorNote, Skeleton } from "@/components/ui";
import { ago, clock, cx, int, pct, when, itemWording } from "@/lib/format";
import { useGate } from "@/api/useGate";
import { docPath, type Tone, TONE } from "@/lib/labels";
import { useArrivals } from "@/lib/useArrivals";
import { useNow, useOverview } from "./AgentPanel";

const WAITING_SHOWN = 5;
const today = new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long" });

/** The last 24 hours' counts, plus the automation rate as the one figure with a bar. */
function Figures({ overview }: { overview: Overview }) {
  const t = overview.last_24h;
  const cells: { label: string; value: number; to?: string; tone?: Tone }[] = [
    { label: "Received", value: t.received },
    { label: "Handled automatically", value: t.handled_automatically },
    { label: "Booked to ERP", value: t.booked },
    { label: "Asked suppliers", value: t.asked_supplier },
    { label: "Waiting for you", value: t.needs_review, to: "/review", tone: "review" },
  ];
  return (
    <div className="grid grid-cols-3 overflow-hidden rounded-lg border border-line lg:grid-cols-6">
      <div className="-mb-px -mr-px flex flex-col gap-1.5 border-b border-r border-line px-3 py-2.5 sm:px-4 sm:py-3">
        <span className="text-xs leading-tight text-ink-2">Automation rate</span>
        <span className="num mt-auto text-lg font-semibold leading-none tracking-tight sm:text-xl">{pct(overview.automation_rate)}</span>
        <span className="mt-1 h-1 overflow-hidden rounded-full bg-surface-2" aria-hidden="true">
          <span className="block h-full rounded-full bg-ok" style={{ width: `${overview.automation_rate * 100}%` }} />
        </span>
      </div>
      {cells.map((c) => {
        const body = (
          <>
            <span className="text-xs leading-tight text-ink-2">{c.label}</span>
            <span className={cx("num mt-auto text-lg font-semibold leading-none tracking-tight sm:text-xl", c.tone && c.value > 0 && TONE[c.tone].text)}>{int(c.value)}</span>
          </>
        );
        const cls = "-mb-px -mr-px flex flex-col gap-1.5 border-b border-r border-line px-3 py-2.5 sm:px-4 sm:py-3";
        return c.to
          ? <Link key={c.label} to={c.to} className={cx(cls, "transition-colors hover:bg-canvas")}>{body}</Link>
          : <div key={c.label} className={cls}>{body}</div>;
      })}
    </div>
  );
}

/**
 * The feed shows what the agent and people did, matched by wording. Internal steps of a document's
 * own log ("Read by the offline reader", "Decision: …") stay in that log.
 */
const KINDS: { test: RegExp; icon: LucideIcon; tone: Tone; review?: boolean }[] = [
  { test: /^booked|book(ed)? to (the )?erp/i, icon: Server, tone: "ok" },
  { test: /^approved/i, icon: Check, tone: "ok" },
  { test: /^asked|email(ed)? the supplier/i, icon: Send, tone: "ask" },
  { test: /waiting for (you|a person)|needs (you|a person)/i, icon: Inbox, tone: "review", review: true },
  { test: /^rejected/i, icon: X, tone: "warn" },
  { test: /^reopen/i, icon: RotateCcw, tone: "muted" },
  { test: /^the supplier replied/i, icon: Reply, tone: "ask" },
  { test: /^received/i, icon: Mail, tone: "muted" },
  { test: /failed/i, icon: CircleAlert, tone: "warn" },
];
const RECEIVED = /^received/i;
const kindOf = (a: Activity) => KINDS.find((k) => k.test.test(a.text));
const feedKey = (a: Activity) => `${a.at}|${a.document_id ?? ""}|${a.text}`;
/** The rule behind an automatic step stays in the document's log; the feed keeps the plain part. */
const plain = (text: string) => text.replace(/;\s*rule:[^)]*?(?=\)|\.?$)/i, "");
const confidenceIn = (text: string) => /confidence (\d\.\d+)/i.exec(text)?.[1];
/** An exception line says why, from the API's "Waiting for you: <title> (confidence …)": "Needs you: Price 5% above order, confidence 0.62"; the confidence only below the gate. */
function lineText(activity: Activity, review: boolean, gate: number | null): string {
  if (RECEIVED.test(activity.text)) return "Received by email"; // the subject repeats the PO shown beside it
  if (/^asked the supplier/i.test(activity.text)) return "Asked the supplier to clarify"; // the subject is in the supplier's language
  if (!review) return plain(activity.text);
  const title = activity.text.replace(/^waiting for (you|a person):?\s*/i, "").replace(/\s*\(confidence[^)]*\)\.?$/i, "");
  const confidence = Number(confidenceIn(activity.text));
  const low = gate !== null && confidence < gate ? `, confidence ${confidence.toFixed(2)}` : "";
  return `Needs you: ${title || "see the document"}${low}`;
}

function FeedLine({ activity, doc, arrived, gate }: { activity: Activity; doc: DocumentSummary | undefined; arrived: boolean; gate: number | null }) {
  const kind = kindOf(activity) ?? { icon: Mail, tone: "muted" as Tone, review: false };
  const supplier = activity.supplier ?? doc?.supplier;
  const po = activity.po_number ?? doc?.po_number;
  const body = (
    <>
      <time dateTime={activity.at} title={when(activity.at)} className="num mono w-11 shrink-0 pt-px text-xs text-muted">{clock(activity.at)}</time>
      <kind.icon className={cx("mt-0.5 size-3.5 shrink-0", TONE[kind.tone].text)} aria-hidden="true" />
      <span className="min-w-0 flex-1 text-ink-2 sm:truncate" title={itemWording(activity.text)}>
        {supplier && <><span className="font-medium text-ink group-hover:underline">{supplier}</span><span className="text-muted"> · </span></>}
        {itemWording(lineText(activity, !!kind.review, gate))}
      </span>
      {po && <span className="mono hidden shrink-0 pt-px text-xs text-muted sm:inline">PO {po}</span>}
    </>
  );
  const cls = cx("group flex items-start gap-3 px-4 py-2", arrived && "arrive");
  return (
    <li className="border-b border-line last:border-0">
      {activity.document_id
        ? <Link to={docPath(activity.document_id, doc?.status)} className={cx(cls, "transition-colors hover:bg-canvas")}>{body}</Link>
        : <div className={cls}>{body}</div>}
    </li>
  );
}

const FEED_DOCS = 200;
const FEED_SHOWN = 40;
/** Activity that streamed in while this page is open, newest first, so the feed grows beyond the overview's last 30. */
function useLiveActivity(): Activity[] {
  const [live, setLive] = useState<Activity[]>([]);
  useEffect(() => onLive((e) => {
    if (e.kind === "activity") setLive((all) => [e.activity, ...all].slice(0, FEED_SHOWN * 3));
  }), []);
  return live;
}
/** The live activity feed: newest on top, each line named by its supplier and PO; new lines slide in. */
function Feed({ recent }: { recent: Activity[] }) {
  const docs = useResource(() => api.documents({ limit: FEED_DOCS }), "feed-docs");
  const byId = useMemo(() => new Map((docs.data?.items ?? []).map((d) => [d.id, d])), [docs.data]);
  const live = useLiveActivity();
  const gate = useGate();
  const lines = useMemo(() => {
    const unique = new Map([...live, ...recent].map((a) => [feedKey(a), a]));
    const shown = [...unique.values()].filter((a) => kindOf(a));
    // "Received" matters only until the agent has done something with the document
    const acted = new Set(shown.filter((a) => !RECEIVED.test(a.text)).map((a) => a.document_id));
    return shown.filter((a) => !RECEIVED.test(a.text) || !acted.has(a.document_id))
      .sort((a, b) => b.at.localeCompare(a.at)).slice(0, FEED_SHOWN);
  }, [live, recent]);
  const arrived = useArrivals(useMemo(() => lines.map(feedKey), [lines]));
  return (
    <section aria-label="Activity" className="min-w-0 flex-1">
      <h2 className="mb-2 flex h-7 items-center gap-2 text-xs font-semibold uppercase tracking-wide text-muted">
        Activity<span className="live-dot size-1.5 rounded-full bg-ok" aria-hidden="true" />
      </h2>
      <ol aria-live="polite" className="overflow-hidden rounded-lg border border-line">
        {lines.length
          ? lines.map((a) => <FeedLine key={feedKey(a)} activity={a} doc={a.document_id ? byId.get(a.document_id) : undefined} arrived={arrived.has(feedKey(a))} gate={gate} />)
          : <li className="px-4 py-6 text-center text-sm text-muted">No activity yet.</li>}
      </ol>
    </section>
  );
}

function WaitingRow({ doc, now }: { doc: DocumentSummary; now: number }) {
  const [busy, setBusy] = useState(false);
  const approve = async () => { setBusy(true); await runAction(doc.id, { action: "accept" }); setBusy(false); };
  return (
    <li className="flex items-center gap-3 border-b border-line px-4 py-2.5 last:border-0">
      <Link to={docPath(doc.id, doc.status)} className="min-w-0 flex-1">
        <span className="flex items-baseline gap-2">
          <span className="truncate font-medium hover:underline">{doc.supplier ?? "Unknown supplier"}</span>
          <span className="num ml-auto shrink-0 text-xs text-muted">{ago(doc.received_at, now)}</span>
        </span>
        <span className="mt-0.5 flex items-baseline gap-2 text-ink-2">
          <span className="min-w-0 flex-1 truncate">{itemWording(doc.title)}</span>
          <span className="mono shrink-0 text-xs text-muted">{doc.po_number ?? "no PO"}</span>
        </span>
      </Link>
      <Button className="h-7 px-2.5" busy={busy} onClick={() => void approve()} aria-label={`Approve ${doc.supplier ?? "document"}`} title="Approve and book to the ERP"><Check /><span className="hidden sm:inline">Approve</span></Button>
    </li>
  );
}

/** The newest exceptions with their reason and a one-click Approve; the full queue is one click away. */
function Waiting() {
  const { data, error, reload } = useResource(() => api.documents({ status: "needs_review", limit: WAITING_SHOWN }), "overview-waiting");
  const now = useNow();
  return (
    <section aria-label="Waiting for you" className="w-full shrink-0 lg:w-[26rem]">
      <h2 className="mb-2 flex h-7 items-center gap-2 text-xs font-semibold uppercase tracking-wide text-muted">
        Waiting for you
        {data && <span className="num rounded-sm bg-review-soft px-1.5 text-2xs font-semibold text-review">{int(data.total)}</span>}
        {data && data.total > 0 && <Link to="/review" className="ml-auto flex items-center gap-1 text-xs font-medium normal-case tracking-normal text-brand hover:underline">Open queue<ArrowRight className="size-3.5" /></Link>}
      </h2>
      {error && !data && <ErrorNote message={error.message} onRetry={reload} />}
      {!data && !error && <Skeleton className="h-64 w-full rounded-lg" />}
      {data && (
        <ul className="overflow-hidden rounded-lg border border-line">
          {data.items.length
            ? data.items.map((d) => <WaitingRow key={d.id} doc={d} now={now} />)
            : <li className="flex items-center justify-center gap-2 px-4 py-6 text-sm text-muted"><CheckCheck className="size-4 text-ok" aria-hidden="true" />Nothing needs you.</li>}
        </ul>
      )}
    </section>
  );
}

/** Home: what the agent did in the last 24 hours, the live activity feed, and the exceptions left for a person. */
export default function OverviewPage() {
  const { data, error, reload } = useOverview();
  return (
    <div className="thin-scroll h-full overflow-y-auto">
      <div className="mx-auto max-w-[80rem] px-4 py-5 sm:px-6">
        <div className="mb-3 flex flex-wrap items-center gap-3">
          <div className="flex items-baseline gap-3">
            <h1 className="text-lg">Last 24 hours</h1>
            <span className="text-sm text-muted">{today.format(new Date())}</span>
          </div>
          <div className="ml-auto flex flex-wrap gap-2">
            <Link to="/upload?mode=create" className="inline-flex h-8 items-center gap-1.5 rounded-md border border-line-strong bg-bg px-3 text-sm font-medium text-ink hover:bg-surface-2">
              <FlaskConical className="size-3.5 text-brand" aria-hidden="true" />Create PO &amp; test
            </Link>
            <Link to="/upload" className="inline-flex h-8 items-center gap-1.5 rounded-md bg-brand px-3 text-sm font-medium text-bg hover:brightness-110">
              <FileUp className="size-3.5" aria-hidden="true" />Upload confirmation
            </Link>
          </div>
        </div>
        <p className="mb-4 max-w-3xl text-sm text-ink-2">
          Plumbline reads supplier order confirmations (PDF, scan, or email), checks each item against the purchase order, books clean matches automatically, and flags only exceptions for your review.
        </p>
        {error && !data && <ErrorNote message={error.message} onRetry={reload} />}
        {!data && !error && <Skeleton className="h-[74px] w-full rounded-lg" />}
        {data && <Figures overview={data} />}
        <div className="mt-6 flex flex-col gap-6 lg:flex-row lg:items-start">
          <div className="order-2 min-w-0 flex-1 lg:order-none">{data ? <Feed recent={data.recent} /> : <Skeleton className="h-96 w-full rounded-lg" />}</div>
          <div className="order-1 lg:order-none"><Waiting /></div>
        </div>
      </div>
    </div>
  );
}
