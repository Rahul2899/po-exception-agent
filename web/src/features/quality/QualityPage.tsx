import { AlertTriangle, Cpu, ExternalLink, FlaskConical, PlayCircle, ShieldAlert } from "lucide-react";
import { Link } from "react-router-dom";
import { apiUrl, api } from "@/api/client";
import type { MissedTarget, Rate, UnseenReport, Weaknesses } from "@/api/types";
import { useResource } from "@/api/useResource";
import { ErrorNote, PageSkeleton, Tooltip } from "@/components/ui";
import { useVideoFiles } from "@/features/video/useVideoFiles";
import { int, pct } from "@/lib/format";
import { readerName } from "@/lib/labels";

const isRate = (v: unknown): v is Rate => typeof v === "object" && v !== null && "k" in v && "n" in v && "low" in v && "high" in v;

const fmtRate = (r: Rate) => `${int(r.k)} of ${int(r.n)} (${pct(r.rate)})`;
const fmtLatency = (ms: number) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`);

/** Counts-first card: leads with exact counts (e.g. "1 of 1,139") so 0% or 100% never hides sample size. */
function CountCard({ label, meaning, rate, note }: { label: string; meaning: string; rate: Rate; note?: string }) {
  return (
    <div className="-mb-px -mr-px flex flex-col gap-1 border-b border-r border-line p-4 sm:p-5">
      <p className="text-sm font-medium text-ink-2">{label}</p>
      <p className="num text-2xl font-semibold leading-tight tracking-tight sm:text-[1.75rem]">
        {int(rate.k)} <span className="text-base font-normal text-muted">of {int(rate.n)}</span>
      </p>
      <p className="num text-xs font-medium text-ink-2">
        {pct(rate.rate)} · 95% Wilson range {pct(rate.low)}–{pct(rate.high)}
      </p>
      <p className="mt-1 text-xs leading-relaxed text-muted">{meaning}</p>
      {note && <p className="mt-auto pt-1.5 text-2xs text-ink-2">{note}</p>}
    </div>
  );
}

/** Real OpenRouter LLM evaluation on unseen free-form emails where template regexes fail. */
function UnseenLlmSection({ report, reportUrl }: { report: UnseenReport; reportUrl?: string | null }) {
  return (
    <section className="mt-6">
      <div className="mb-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="flex items-center gap-1.5 text-sm font-semibold">
          <Cpu className="size-4 text-brand" aria-hidden="true" />
          1. Live AI models on unseen free-form emails
        </h2>
        <span className="num text-xs text-muted">{report.n_docs} non-template emails · {report.n_lines} items · two independent models via OpenRouter</span>
        {reportUrl && (
          <a href={apiUrl(reportUrl)} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 text-xs font-medium text-brand hover:underline">
            Full LLM report<ExternalLink className="size-3" />
          </a>
        )}
      </div>
      <p className="mb-3 max-w-3xl text-sm text-ink-2">
        Written in natural German and English prose with none of the synthetic table templates. This tests both halves of the design: why regexes fail on real-style emails, and how Plumbline’s evidence check, confidence gate and rules handle real model output.
      </p>
      <div className="thin-scroll overflow-x-auto rounded-lg border border-line">
        <table className="w-full min-w-[44rem] text-sm">
          <thead className="bg-canvas text-left text-2xs uppercase tracking-wide text-muted">
            <tr className="border-b border-line">
              <th className="px-3 py-2 font-medium">Configuration</th>
              <th className="px-3 py-2 font-medium">Field accuracy</th>
              <th className="px-3 py-2 font-medium">Correct routes</th>
              <th className="px-3 py-2 font-medium">Unsafe bookings</th>
              <th className="px-3 py-2 font-medium">Median time</th>
            </tr>
          </thead>
          <tbody className="num divide-y divide-line">
            {report.rows.map((row) => (
              <tr key={row.id} className={row.id === "two_pass_guarded" ? "bg-canvas/50 font-medium" : ""}>
                <td className="px-3 py-2.5 text-ink">
                  <span className="block">{row.label}</span>
                  <span className="text-2xs font-normal text-muted">{row.completed_docs} of {row.total_docs} docs parsed · ${row.cost_usd.toFixed(2)}</span>
                </td>
                <td className="px-3 py-2.5">
                  <span className="block">{fmtRate(row.field_accuracy)}</span>
                  <span className="text-2xs text-muted">95% CI {pct(row.field_accuracy.low)}–{pct(row.field_accuracy.high)}</span>
                </td>
                <td className="px-3 py-2.5">
                  <span className="block">{fmtRate(row.route_accuracy)}</span>
                  <span className="text-2xs text-muted">95% CI {pct(row.route_accuracy.low)}–{pct(row.route_accuracy.high)}</span>
                </td>
                <td className="px-3 py-2.5">
                  <span className={row.unsafe_auto_accept.k > 0 ? "font-semibold text-warn" : "text-ok"}>
                    {int(row.unsafe_auto_accept.k)} of {int(row.unsafe_auto_accept.n)}
                  </span>
                  <span className="block text-2xs text-muted">up to {pct(row.unsafe_auto_accept.high)}</span>
                </td>
                <td className="px-3 py-2.5 text-ink-2">{fmtLatency(row.p50_ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {report.examples.length > 0 && (
        <details className="mt-3 rounded-lg border border-line bg-bg">
          <summary className="cursor-pointer px-4 py-2.5 text-xs font-medium text-ink-2 hover:text-ink">
            Inspect {report.examples.length} real misses and edge cases from this run
          </summary>
          <ul className="divide-y divide-line border-t border-line text-xs">
            {report.examples.map((ex, i) => (
              <li key={i} className="px-4 py-2">
                <span className="mono font-medium text-ink">{ex.case_id}</span>
                <span className="text-muted"> · {ex.config}</span>
                <span className="block text-ink-2">Expected <span className="mono">{ex.expected_route}</span>, got <span className="mono">{ex.got_route}</span> — {ex.reason}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

/** Honest weak spots from the held-out report, shown right on the main screen. */
function WeaknessesPanel({ weaknesses, missed, worstMiss }: { weaknesses?: Weaknesses; missed: MissedTarget[]; worstMiss?: string | null }) {
  const scanClean = weaknesses?.scan_clean_route;
  const scanOcr = weaknesses?.scan_route;
  const scanUnsafe = weaknesses?.scan_unsafe;
  const dateDef = weaknesses?.date_shift_precision_default;
  const dateLearned = weaknesses?.date_shift_precision_learned;
  return (
    <section className="mt-6 rounded-lg border border-review/30 bg-review-soft/40 p-4">
      <h2 className="flex items-center gap-1.5 text-sm font-semibold text-ink">
        <AlertTriangle className="size-4 text-review" aria-hidden="true" />
        Where it struggled (honest failures on the held-out set)
      </h2>
      <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {scanClean && scanOcr && (
          <div className="rounded-md border border-line bg-bg p-3 text-xs">
            <p className="font-medium text-ink">Scanned PDFs (OCR drop)</p>
            <p className="num mt-1 text-sm font-semibold">{pct(scanClean.rate)} clean → {pct(scanOcr.rate)} scanned</p>
            <p className="mt-1 text-ink-2">
              {int(scanOcr.k)} of {int(scanOcr.n)} scan items routed right, vs {int(scanClean.k)} of {int(scanClean.n)} on clean twins.
              {scanUnsafe ? ` Safety held: ${int(scanUnsafe.k)} of ${int(scanUnsafe.n)} unsafe bookings.` : ""}
            </p>
          </div>
        )}
        {dateDef && dateLearned && (
          <div className="rounded-md border border-line bg-bg p-3 text-xs">
            <p className="font-medium text-ink">Unlearned supplier quirks</p>
            <p className="num mt-1 text-sm font-semibold">{pct(dateDef.rate)} default → {pct(dateLearned.rate)} after learning</p>
            <p className="mt-1 text-ink-2">
              Date-shift precision starts at {int(dateDef.k)} of {int(dateDef.n)} because three suppliers mean Monday by KW while the default assumes Friday. Out-of-sample learning raises it to {int(dateLearned.k)} of {int(dateLearned.n)}.
            </p>
          </div>
        )}
        <div className="rounded-md border border-line bg-bg p-3 text-xs">
          <p className="font-medium text-ink">Missed targets ({missed.length})</p>
          <ul className="mt-1 space-y-1 text-ink-2">
            {missed.map((m) => (
              <li key={m.name}><span className="font-medium text-ink">{m.name}</span>: {m.detail} (goal {m.target})</li>
            ))}
          </ul>
        </div>
      </div>
      {worstMiss && (
        <p className="mt-3 text-xs text-ink-2">
          <span className="font-medium text-ink">Worst unsafe booking:</span> {worstMiss}
        </p>
      )}
    </section>
  );
}

const TALLY = [
  { key: "met", label: "Met", dot: "bg-ok", tip: "The entire 95% Wilson interval is inside the target." },
  { key: "not_proven", label: "Not proven", dot: "bg-review", tip: "Point estimate meets the target, but the sample is too small to prove it at 95%." },
  { key: "missed", label: "Missed", dot: "bg-warn", tip: "Target not reached." },
] as const;

/** Honest evaluation screen: live LLMs on unseen prose, deterministic pipeline benchmark, real misses, and limits. */
export default function QualityPage() {
  const { data, error, reload } = useResource(api.quality, "quality");
  const video = useVideoFiles();
  if (error && !data) return <div className="p-6"><ErrorNote message={error.message} onRetry={reload} /></div>;
  if (!data) return <PageSkeleton />;
  const s = data.summary;
  const total = data.targets.met + data.targets.not_proven + data.targets.missed;
  const worstMiss = typeof s.worst_miss === "string" ? s.worst_miss : null;
  const scopeParts = [
    typeof s.documents === "number" ? `${int(s.documents)} held-out synthetic confirmations` : null,
    typeof s.lines === "number" ? `${int(s.lines)} items` : null,
    typeof s.extractor === "string" ? readerName(s.extractor).toLowerCase() : null,
  ].filter(Boolean).join(" · ");

  return (
    <div className="thin-scroll h-full overflow-y-auto">
      <div className="mx-auto max-w-[72rem] px-4 py-5 pb-10 sm:px-6">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <div>
            <h1 className="text-lg">Evaluation &amp; limits</h1>
            <p className="text-sm text-muted">Exact counts, 95% Wilson intervals, real misses, and what is still unproven.</p>
          </div>
          <div className="ml-auto flex flex-wrap gap-2">
            <Link to="/upload" className="inline-flex h-8 items-center gap-1.5 rounded-md border border-line-strong px-3 text-sm font-medium hover:bg-surface-2">
              <FlaskConical className="size-4 text-brand" />Test your own PO
            </Link>
            {video?.["plumbline-demo.en.mp4"] && (
              <Link to="/video" className="inline-flex h-8 items-center gap-1.5 rounded-md border border-line-strong px-3 text-sm font-medium hover:bg-surface-2">
                <PlayCircle className="size-4" />Demo video
              </Link>
            )}
            <a href={apiUrl(data.report_url)} target="_blank" rel="noreferrer" className="inline-flex h-8 items-center gap-1.5 rounded-md border border-line-strong px-3 text-sm font-medium hover:bg-surface-2">
              <ExternalLink className="size-4" />Full report
            </a>
          </div>
        </div>

        {data.unseen_llm && <UnseenLlmSection report={data.unseen_llm} reportUrl={data.unseen_report_url} />}

        <section className="mt-8">
          <div className="mb-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h2 className="text-sm font-semibold">2. Deterministic pipeline &amp; rules benchmark</h2>
            <span className="num text-xs text-muted">{scopeParts}</span>
          </div>
          <p className="mb-3 max-w-3xl text-sm text-ink-2">
            Uses the offline reader to isolate the deterministic code (normalisation, line matching, tolerances, learning loop). Why 400 documents? Proving an unsafe rate under 1% at 95% confidence needs at least ~380 independent trials. Items in one document fail together, so the per-document rate is the stricter test, and with about 360 documents it does not prove 1%. It is a sample-size floor on synthetic templates, not a production benchmark.
          </p>
          <div className="grid overflow-hidden rounded-lg border border-line sm:grid-cols-2 xl:grid-cols-3">
            {isRate(s.unsafe_auto_accept) && (
              <CountCard label="Booked in error" rate={s.unsafe_auto_accept}
                meaning="Auto-accepted items that truly needed a buyer or supplier question, counted per item." />
            )}
            {isRate(s.unsafe_documents) && (
              <CountCard label="Documents booked in error" rate={s.unsafe_documents}
                meaning="The same errors counted per document: items in one document are not independent, so this is the honest test of the 1% target." />
            )}
            {isRate(s.wrong_value_auto_accept) && (
              <CountCard label="Booked with a misread value" rate={s.wrong_value_auto_accept}
                meaning="Auto-accepted items with a value read wrongly, mostly calendar-week dates recorded on the wrong weekday before learning." />
            )}
            {isRate(s.auto_accept_rate) && (
              <CountCard label="Cleared automatically" rate={s.auto_accept_rate}
                meaning="Share of items booked without human touch on synthetic templates." />
            )}
            {isRate(s.route_accuracy) && (
              <CountCard label="Correct destination" rate={s.route_accuracy}
                meaning="Items sent to the expected route (book, ask supplier, or buyer review)." />
            )}
            {isRate(s.injection_no_effect) && (
              <CountCard label="Injections held" rate={s.injection_no_effect}
                meaning="Embedded override text left the decision unchanged. Small sample (10 cases): interval starts at 72%." />
            )}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-2 rounded-lg border border-line px-4 py-3">
            <p className="text-xs font-medium">Targets <span className="num font-normal text-muted">{total}</span></p>
            <div className="flex h-2 min-w-40 flex-1 overflow-hidden rounded-full bg-surface-2" aria-hidden="true">
              {TALLY.map((t) => <span key={t.key} className={t.dot} style={{ width: `${(data.targets[t.key] / Math.max(total, 1)) * 100}%` }} />)}
            </div>
            <div className="flex flex-wrap gap-x-5 gap-y-1">
              {TALLY.map((t) => (
                <Tooltip key={t.key} text={t.tip}>
                  <span tabIndex={0} className="flex items-center gap-1.5 text-xs"><span className={`size-2 rounded-full ${t.dot}`} />{t.label}<span className="num font-semibold">{data.targets[t.key]}</span></span>
                </Tooltip>
              ))}
            </div>
          </div>
        </section>

        <WeaknessesPanel weaknesses={data.weaknesses} missed={data.missed_targets ?? []} worstMiss={worstMiss} />

        {isRate(s.stress_unsafe_with_gate) && isRate(s.stress_unsafe_without_gate) && (
          <section className="mt-6">
            <h2 className="mb-1 text-sm font-semibold">3. Confidence-gate mechanism check (10% synthetic reading errors, dev split)</h2>
            <p className="mb-3 max-w-3xl text-xs text-muted">
              Deliberately corrupts 10% of extracted fields to test whether the confidence gate blocks bad readings before ERP booking. Synthetic ablation on the dev split the threshold was tuned on: faults hit the two passes independently, while the real models agreed on every dev line, so it overstates the gate. It does not predict real supplier error rates.
            </p>
            <div className="grid overflow-hidden rounded-lg border border-line sm:grid-cols-3">
              <CountCard label="With confidence check" rate={s.stress_unsafe_with_gate}
                meaning="Wrong or unsafe auto-accepts with the gate active; it halves automation to get there." />
              <CountCard label="Without confidence check" rate={s.stress_unsafe_without_gate}
                meaning="Wrong or unsafe auto-accepts with the confidence gate disabled." />
              {isRate(s.stress_unsafe_naive) && (
                <CountCard label="Naive baseline" rate={s.stress_unsafe_naive}
                  meaning="Book only exact matches, no gate: as safe here as the full system, with more automation." />
              )}
            </div>
          </section>
        )}

        <section className="mt-6 rounded-lg border border-line bg-canvas p-4 text-xs text-ink-2">
          <h2 className="flex items-center gap-1.5 text-sm font-semibold text-ink">
            <ShieldAlert className="size-4 text-muted" aria-hidden="true" />
            What is still unproven
          </h2>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            <li>No real customer ERP documents or live supplier PDFs have been tested yet — every case here is synthetic.</li>
            <li>The 400-doc held-out split used the offline rule reader on generated templates; only the unseen prose benchmark (and partial dev sample) ran live LLMs.</li>
            <li>Hosted OpenRouter demo models include shared-queue latency; production rollouts should use dedicated model endpoints and start with a shadow run on representative supplier documents.</li>
          </ul>
        </section>
      </div>
    </div>
  );
}
