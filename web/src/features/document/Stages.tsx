import { Check, Circle, Loader2, Minus, TriangleAlert, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Stage } from "@/api/types";
import { Tooltip } from "@/components/ui";
import { cx, ms, itemWording } from "@/lib/format";
import { STAGE_LABEL, STAGES } from "@/lib/labels";

const MARK: Record<Stage["status"], { icon: typeof Check; cls: string; label: string }> = {
  pending: { icon: Circle, cls: "text-line-strong", label: "Waiting" },
  running: { icon: Loader2, cls: "text-brand animate-spin", label: "Running" },
  ok: { icon: Check, cls: "text-ok", label: "Passed" },
  warn: { icon: TriangleAlert, cls: "text-review", label: "Passed with a warning" },
  fail: { icon: X, cls: "text-warn", label: "Failed" },
  skipped: { icon: Minus, cls: "text-muted", label: "Skipped" },
};
const RING: Record<Stage["status"], string> = {
  pending: "border-line bg-bg", running: "border-brand bg-brand-soft", ok: "border-ok/40 bg-ok-soft",
  warn: "border-review/40 bg-review-soft", fail: "border-warn/40 bg-warn-soft", skipped: "border-line bg-surface-2",
};

/** All eight stages in pipeline order, filling the ones not reported yet as pending. */
export function fillStages(stages: Stage[]): Stage[] {
  return STAGES.map((name) => stages.find((s) => s.name === name) ?? { name, status: "pending", summary: "", ms: null });
}

/** The eight checks as a vertical list that ticks through while a document is read. */
export function StageList({ stages }: { stages: Stage[] }) {
  return (
    <ol className="divide-y divide-line">
      {fillStages(stages).map((s) => {
        const m = MARK[s.status];
        return (
          <li key={s.name} className="flex items-center gap-3 py-2">
            <span key={s.status} className={cx("grid size-6 shrink-0 place-items-center rounded-full border", RING[s.status], s.status !== "pending" && "tick")}>
              <m.icon className={cx("size-3.5", m.cls)} aria-label={m.label} />
            </span>
            <span className={cx("w-24 shrink-0 font-medium", s.status === "pending" && "text-muted")}>{STAGE_LABEL[s.name]}</span>
            <span className="min-w-0 flex-1 truncate text-ink-2" title={itemWording(s.summary)}>{itemWording(s.summary)}</span>
            <span className="num shrink-0 text-xs text-muted">{ms(s.ms)}</span>
          </li>
        );
      })}
    </ol>
  );
}

/** "How it was checked": a slim horizontal stepper; each step opens a small popover with its summary. */
export function Stepper({ stages }: { stages: Stage[] }) {
  const [open, setOpen] = useState<number | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (open === null) return;
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !ref.current?.contains(e.target as Node)) setOpen(null);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", close); };
  }, [open]);
  const all = fillStages(stages);
  return (
    <div ref={ref} className="relative">
      <ol className="flex items-start">
        {all.map((s, i) => {
          const m = MARK[s.status];
          return (
            <li key={s.name} className="relative flex flex-1 flex-col items-center">
              {i > 0 && <span className="absolute left-[calc(-50%+16px)] right-[calc(50%+16px)] top-3 h-px bg-line-strong" aria-hidden="true" />}
              <Tooltip text={STAGE_LABEL[s.name]}><button type="button" onClick={() => setOpen(open === i ? null : i)} aria-expanded={open === i} aria-label={`${STAGE_LABEL[s.name]}: ${m.label}`}
                className={cx("relative grid size-6 place-items-center rounded-full border transition hover:scale-110", RING[s.status], open === i && "ring-2 ring-brand/40")}>
                <m.icon className={cx("size-3.5", m.cls)} aria-hidden="true" />
              </button></Tooltip>
            </li>
          );
        })}
      </ol>
      <StepperSummary stages={all} />
      {open !== null && (
        <div role="dialog" aria-label={STAGE_LABEL[all[open].name]} className="pop-in absolute inset-x-0 top-9 z-20 rounded-lg border border-line bg-bg p-3 shadow-pop">
          <p className="flex items-center gap-2 font-medium">
            {STAGE_LABEL[all[open].name]}
            <span className={cx("text-xs font-normal", MARK[all[open].status].cls.replace("animate-spin", ""))}>{MARK[all[open].status].label}</span>
            <span className="num ml-auto text-xs font-normal text-muted">{ms(all[open].ms)}</span>
          </p>
          <p className="mt-1 text-ink-2">{itemWording(all[open].summary) || "No details recorded."}</p>
        </div>
      )}
    </div>
  );
}

/** One line under the stepper: how many checks passed, which ones warned, and the total time. */
function StepperSummary({ stages }: { stages: Stage[] }) {
  const flagged = stages.filter((s) => s.status === "warn" || s.status === "fail");
  const passed = stages.filter((s) => s.status === "ok").length;
  const total = stages.reduce((sum, s) => sum + (s.ms ?? 0), 0);
  return (
    <p className="num mt-2 flex flex-wrap gap-x-3 text-xs text-ink-2">
      <span>{passed} of {stages.length} passed</span>
      {flagged.map((s) => <span key={s.name} className={MARK[s.status].cls}>{STAGE_LABEL[s.name]}: {MARK[s.status].label.toLowerCase()}</span>)}
      {total > 0 && <span className="ml-auto text-muted">{ms(total)}</span>}
    </p>
  );
}
