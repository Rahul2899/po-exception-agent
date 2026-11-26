import type { Quote } from "@/api/types";

export interface Segment { text: string; quote?: Quote }

const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
/** Whitespace-insensitive pattern for a quote, mirroring how verify.py searches. */
const pattern = (q: string) => escapeRe(q.trim()).split(/\s+/).join("\\s+");

/** Cut a text into plain and highlighted segments. Longer quotes win; each claims its first free occurrence. */
export function segment(text: string, quotes: Quote[]): Segment[] {
  const hits: { start: number; end: number; quote: Quote }[] = [];
  for (const q of [...quotes].sort((a, b) => b.text.length - a.text.length)) {
    if (!q.text.trim()) continue;
    for (const m of text.matchAll(new RegExp(pattern(q.text), "g"))) {
      const start = m.index;
      const end = start + m[0].length;
      if (hits.some((h) => start < h.end && end > h.start)) continue;
      hits.push({ start, end, quote: q });
      break;
    }
  }
  hits.sort((a, b) => a.start - b.start);
  const out: Segment[] = [];
  let at = 0;
  for (const h of hits) {
    if (h.start > at) out.push({ text: text.slice(at, h.start) });
    out.push({ text: text.slice(h.start, h.end), quote: h.quote });
    at = h.end;
  }
  if (at < text.length) out.push({ text: text.slice(at) });
  return out;
}

/** The key that ties a change, a box and a quote together. */
export const focusKey = (line: number | null, field: string) => `${line ?? "-"}:${field}`;
