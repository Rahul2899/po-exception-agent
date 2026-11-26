import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import type { Action, DocumentSummary } from "@/api/types";

const typing = (t: EventTarget | null) => t instanceof HTMLElement && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName));
const ACTION_KEYS: Record<string, Action> = { e: "accept", r: "reject" };
const STEP: Record<string, number> = { j: 1, k: -1 };

/**
 * Mail-style keys for a document list: j/k move, Enter opens, e approves, r rejects.
 * On wide screens moving also opens, so the detail pane follows. Returns the highlighted document id.
 */
export function useListKeys(docs: DocumentSummary[], openId: string | undefined, base: string, search: string, act: (d: DocumentSummary, a: Action) => void) {
  const [cursor, setCursor] = useState<string | undefined>(openId);
  const navigate = useNavigate();
  useEffect(() => setCursor(openId), [openId]);

  useEffect(() => {
    const open = (id: string) => navigate(`${base}/d/${encodeURIComponent(id)}${search}`);
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || typing(e.target) || document.querySelector('[role="dialog"]')) return;
      const at = docs.findIndex((d) => d.id === cursor);
      const key = e.key.toLowerCase();
      if (STEP[key] && docs.length) {
        const next = docs[Math.min(docs.length - 1, Math.max(0, at + STEP[key]))];
        if (matchMedia("(min-width: 1024px)").matches) open(next.id);
        else setCursor(next.id);
      } else if (e.key === "Enter" && at >= 0 && !(e.target instanceof HTMLAnchorElement || e.target instanceof HTMLButtonElement)) {
        open(docs[at].id);
      } else if (ACTION_KEYS[key] && at >= 0) {
        act(docs[at], ACTION_KEYS[key]);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [docs, cursor, base, search, navigate, act]);

  return cursor;
}
