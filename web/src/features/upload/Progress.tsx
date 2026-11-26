import { ArrowRight, CircleCheck, FileUp } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { announceChange, followDocument } from "@/api/client";
import type { DocumentSummary, Stage } from "@/api/types";
import { Button, ErrorNote, StatusPill } from "@/components/ui";
import { cx, ms, itemWording } from "@/lib/format";
import { fillStages, StageList } from "@/features/document/Stages";
import { docPath } from "@/lib/labels";
const OPEN_AFTER_MS = 1200;
/** Stage updates replace the earlier report of the same stage. */
const merge = (all: Stage[], s: Stage) => [...all.filter((x) => x.name !== s.name), s];
/** The stream reports finished stages only, so the first one not reported yet is the one running now. */
function withRunning(stages: Stage[]): Stage[] {
  const next = fillStages(stages).find((s) => s.status === "pending");
  return next ? [...stages, { ...next, status: "running" }] : stages;
}

/** Live progress of one document over the event stream; opens the result when it is done. */
export function Progress({ id }: { id: string }) {
  const label = (useLocation().state as { label?: string } | null)?.label ?? "the confirmation";
  const [stages, setStages] = useState<Stage[]>([]);
  const [done, setDone] = useState<DocumentSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();
  useEffect(() => followDocument(id, {
    stage: (s) => setStages((all) => merge(all, s)),
    done: (d) => { setDone(d); announceChange(); },
    error: setError,
  }), [id]);
  useEffect(() => {
    if (!done) return;
    const timer = window.setTimeout(() => navigate(docPath(id, done.status), { replace: true }), OPEN_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [done, id, navigate]);
  const total = stages.reduce((sum, s) => sum + (s.ms ?? 0), 0);
  const finished = stages.filter((s) => s.status !== "running" && s.status !== "pending").length;
  return (
    <div className="thin-scroll h-full overflow-y-auto">
      <div className="mx-auto max-w-[40rem] px-4 py-8 sm:px-6">
        <div className="flex items-center gap-3">
          <span className="grid size-9 shrink-0 place-items-center rounded-lg border border-line bg-canvas text-muted">
            {done ? <CircleCheck className="tick size-5 text-ok" /> : <FileUp className="size-4" />}
          </span>
          <div className="min-w-0 flex-1">
            <h1 className="truncate text-md">{done ? "Checked" : error ? "Stopped" : "Checking"} {label}</h1>
            <p className="num text-xs text-muted">{done ? `${done.supplier ?? "Unknown supplier"} · ${itemWording(done.title)}` : `${finished} of 8 steps${total ? ` · ${ms(total)}` : ""}`}</p>
          </div>
          {done && <StatusPill status={done.status} />}
        </div>
        <div className="mt-5 h-1 overflow-hidden rounded-full bg-surface-2" aria-hidden="true">
          <div className={cx("h-full rounded-full transition-[width] duration-500", error ? "bg-warn" : done ? "bg-ok" : "bg-brand")} style={{ width: `${done ? 100 : (finished / 8) * 100}%` }} />
        </div>
        <div className="mt-3 rounded-lg border border-line px-4 py-1" aria-live="polite">
          <StageList stages={done || error ? stages : withRunning(stages)} />
        </div>
        {error && <div className="mt-4"><ErrorNote message={error} /></div>}
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <Button onClick={() => navigate("/upload")}>Add another</Button>
          {(done || error) && <Link to={docPath(id, done?.status)} className="inline-flex h-8 items-center gap-1.5 rounded-md bg-brand px-3 text-sm font-medium text-bg hover:brightness-110">Open<ArrowRight className="size-4" /></Link>}
        </div>
      </div>
    </div>
  );
}
