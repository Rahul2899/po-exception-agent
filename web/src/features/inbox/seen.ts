import type { DocumentSummary } from "@/api/types";

const KEY = "plumbline-seen";

function read(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(KEY) ?? "[]") as string[]);
  } catch {
    return new Set(); // private mode or a damaged value: everything new counts as unread
  }
}

/** A new exception stays "unread" until a person opens it; what the agent settled needs no attention. */
export const isUnread = (d: DocumentSummary) => d.source !== "seed" && d.status === "needs_review" && !read().has(d.id);

export function markSeen(id: string) {
  const seen = read();
  if (seen.has(id)) return;
  seen.add(id);
  try { localStorage.setItem(KEY, JSON.stringify([...seen])); } catch { /* not persisted in private mode */ }
}
