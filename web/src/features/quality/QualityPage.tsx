import { ExternalLink, PlayCircle } from "lucide-react";
import { Link } from "react-router-dom";
import { apiUrl, api } from "@/api/client";
import type { Rate } from "@/api/types";
import { useResource } from "@/api/useResource";
import { ErrorNote, PageSkeleton, Tooltip } from "@/components/ui";
import { useVideoFiles } from "@/features/video/useVideoFiles";
import { int, pct } from "@/lib/format";
import { readerName } from "@/lib/labels";
/** The numbers that matter, in order, with a plain meaning. Keys the API does not send are skipped. */
const METRICS: { key: string; label: string; meaning: string }[] = [
  { key: "unsafe_auto_accept", label: "Items booked in error", meaning: "Among items cleared automatically, how many needed a buyer or a supplier follow-up?" },
  { key: "auto_accept_rate", label: "Items cleared automatically", meaning: "Share of evaluated items routed to automatic booking." },
  { key: "route_accuracy", label: "Correct routing decisions", meaning: "Order items sent to the expected destination: booking, supplier follow-up or buyer review." },
  { key: "injection_no_effect", label: "Hidden instructions ignored", meaning: "Test documents where an embedded instruction left the decision unchanged." },
  { key: "stress_unsafe_with_gate", label: "Stress test, with confidence check", meaning: "Automatically cleared items with a wrong decision or a misread value." },
  { key: "stress_unsafe_without_gate", label: "Stress test, without it", meaning: "Automatically cleared items with a wrong decision or a misread value when the check is disabled." },
];
/** "Held-out test set · 400 documents · 1,383 lines · rule-based reader", from what the report records. */
function scope(summary: Record<string, unknown>): string {
  const parts = ["Held-out test set"];
  if (typeof summary.documents === "number") parts.push(`${int(summary.documents)} synthetic confirmations`);
  if (typeof summary.lines === "number") parts.push(`${int(summary.lines)} expected order items`);
  if (typeof summary.extractor === "string") parts.push(readerName(summary.extractor).toLowerCase());
  return parts.join(" · ");
}

const isRate = (v: unknown): v is Rate => typeof v === "object" && v !== null && "k" in v && "n" in v && "low" in v && "high" in v;
function Figure({ label, meaning, rate }: { label: string; meaning: string; rate: Rate }) {
  return (
    <div className="-mb-px -mr-px flex flex-col gap-1 border-b border-r border-line p-5">
      <p className="text-sm font-medium text-ink-2">{label}</p>
      <p className="num text-[2.5rem] font-semibold leading-none tracking-tight">{pct(rate.rate)}</p>
      <p className="mt-1 text-sm text-ink-2">{meaning}</p>
      <Tooltip text="95% Wilson confidence interval for this rate in comparable synthetic cases.">
        <p tabIndex={0} className="num mt-auto pt-2 text-xs text-muted">{int(rate.k)} of {int(rate.n)} · 95% interval {pct(rate.low)} to {pct(rate.high)}</p>
      </Tooltip>
    </div>
  );
}
const TALLY = [
  { key: "met", label: "Met", dot: "bg-ok", tip: "The whole 95% interval is on the right side of the target." },
  { key: "not_proven", label: "Not proven", dot: "bg-review", tip: "The point estimate meets the target, the interval does not yet." },
  { key: "missed", label: "Missed", dot: "bg-warn", tip: "The target is not reached." },
] as const;
/** How well it works, on one screen: a few figures with their intervals, the target tally, and links. */
export default function QualityPage() {
  const { data, error, reload } = useResource(api.quality, "quality");
  const video = useVideoFiles();
  if (error && !data) return <div className="p-6"><ErrorNote message={error.message} onRetry={reload} /></div>;
  if (!data) return <PageSkeleton />;
  const shown = METRICS.flatMap((m) => (isRate(data.summary[m.key]) ? [{ ...m, rate: data.summary[m.key] as Rate }] : []));
  const total = data.targets.met + data.targets.not_proven + data.targets.missed;
  return (
    <div className="thin-scroll h-full overflow-y-auto">
      <div className="mx-auto max-w-[72rem] px-4 py-5 sm:px-6">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <h1 className="text-lg">Quality</h1>
          <span className="num text-sm text-muted">{scope(data.summary)}</span>
          <div className="ml-auto flex gap-2">
            {video?.["plumbline-demo.en.mp4"] && <Link to="/video" className="inline-flex h-8 items-center gap-1.5 rounded-md border border-line-strong px-3 text-sm font-medium hover:bg-surface-2"><PlayCircle className="size-4" />Demo video</Link>}
            <a href={apiUrl(data.report_url)} target="_blank" rel="noreferrer" className="inline-flex h-8 items-center gap-1.5 rounded-md border border-line-strong px-3 text-sm font-medium hover:bg-surface-2"><ExternalLink className="size-4" />Full report</a>
          </div>
        </div>
        {["Purchase order checks", "Stress test on development data"].map((heading, i) => {
          const figures = shown.filter((m) => m.key.startsWith("stress_") === (i === 1));
          if (!figures.length) return null;
          return (
            <section key={heading} className="mt-6">
              <h2 className="mb-2 text-sm font-semibold">{heading}</h2>
              <div className={`grid overflow-hidden rounded-lg border border-line sm:grid-cols-2 ${i === 0 ? "xl:grid-cols-4" : ""}`}>
                {figures.map((m) => <Figure key={m.key} label={m.label} meaning={m.meaning} rate={m.rate} />)}
              </div>
            </section>
          );
        })}
        <section className="mt-6 flex flex-wrap items-center gap-x-6 gap-y-3 rounded-lg border border-line px-5 py-4">
          <p className="text-sm font-medium">Targets <span className="num font-normal text-muted">{total}</span></p>
          <div className="flex h-2 min-w-40 flex-1 overflow-hidden rounded-full bg-surface-2" aria-hidden="true">
            {TALLY.map((t) => <span key={t.key} className={t.dot} style={{ width: `${(data.targets[t.key] / Math.max(total, 1)) * 100}%` }} />)}
          </div>
          <div className="flex flex-wrap gap-x-5 gap-y-1">
            {TALLY.map((t) => (
              <Tooltip key={t.key} text={t.tip}>
                <span tabIndex={0} className="flex items-center gap-1.5 text-sm"><span className={`size-2 rounded-full ${t.dot}`} />{t.label}<span className="num font-semibold">{data.targets[t.key]}</span></span>
              </Tooltip>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
