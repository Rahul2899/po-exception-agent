import { Bot, Clock, User } from "lucide-react";
import type { DocumentDetail } from "@/api/types";
import { Tooltip } from "@/components/ui";
import { cx } from "@/lib/format";
import { useGate } from "@/api/useGate";
import { AGENT_DONE } from "@/lib/labels";

/** The document's confidence: the API's own figure, else the lowest line (a document is as sure as its weakest line). */
export function docConfidence(doc: DocumentDetail): number | null {
  if (typeof doc.confidence === "number") return doc.confidence;
  return doc.lines.length ? Math.min(...doc.lines.map((l) => l.confidence)) : null;
}

/** A small bar from 0 to 1 with the gate (from the API) marked: at or right of the mark the agent may act alone. */
export function ConfidenceMeter({ value }: { value: number }) {
  const gate = useGate();
  const sure = gate !== null && value >= gate;
  return (
    <Tooltip text={`Confidence ${value.toFixed(2)}.${gate !== null ? ` Automatic booking requires at least ${gate.toFixed(2)} and a match within the purchasing rules.` : ""}`}>
      <span tabIndex={0} className="flex items-center gap-2" role="meter" aria-valuemin={0} aria-valuemax={1} aria-valuenow={value} aria-label="Confidence">
        <span className="relative h-1.5 w-16 rounded-full bg-surface-2">
          <span className={cx("absolute inset-y-0 left-0 rounded-full", sure ? "bg-ok" : "bg-review")} style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }} />
          {gate !== null && <span className="absolute -top-1 h-3.5 w-0.5 -translate-x-1/2 rounded-full bg-ink shadow-[0_0_0_1.5px_var(--bg)]" style={{ left: `${gate * 100}%` }} aria-hidden="true" />}
        </span>
        <span className="num mono text-xs text-ink">Confidence {value.toFixed(2)}</span>
      </span>
    </Tooltip>
  );
}

/** Who has the document: the agent (it booked or asked on its own), a person, or nobody yet ("Waiting for you"). */
function handler(doc: DocumentDetail): { label: string; icon: typeof Bot; cls: string } | null {
  if (doc.status === "processing") return null;
  if (doc.status === "needs_review" || doc.status === "failed") return { label: "Waiting for you", icon: Clock, cls: "text-review" };
  const agent = doc.handled_by ? doc.handled_by === "agent" : AGENT_DONE.has(doc.status);
  return agent ? { label: "Handled by the agent", icon: Bot, cls: "text-ink-2" } : { label: "Handled by a person", icon: User, cls: "text-ink-2" };
}

export function HandledBy({ doc }: { doc: DocumentDetail }) {
  const who = handler(doc);
  const confidence = docConfidence(doc);
  if (!who) return null;
  return (
    <span className="flex shrink-0 items-center gap-3 text-xs">
      <span className={cx("flex items-center gap-1.5 font-medium", who.cls)}><who.icon className="size-3.5" aria-hidden="true" />{who.label}</span>
      {confidence !== null && <ConfidenceMeter value={confidence} />}
    </span>
  );
}
