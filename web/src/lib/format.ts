export const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

const nf = new Intl.NumberFormat("en-US");
export const int = (n: number) => nf.format(n);

/** 0.0049 -> "0.49%", 0.8125 -> "81.3%": tiny rates keep two decimals so they stay visible. */
export function pct(x: number): string {
  const v = x * 100;
  const digits = v > 0 && v < 1 ? 2 : 1;
  return `${v.toFixed(digits).replace(/\.0+$/, "")}%`;
}

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });
const dayYear = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });
const stamp = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });

/** "just now", "12 min ago", "2 h ago", "3 d ago"; older or future times as a date. */
export function ago(iso: string, now = Date.now()): string {
  const t = new Date(iso).getTime();
  const s = (now - t) / 1000;
  if (Number.isNaN(t)) return "";
  // A few seconds "in the future" is clock lag between server and this page's ticking `now`, not a future event.
  if (s < -300 || s > 7 * 86400) return (new Date(t).getFullYear() === new Date(now).getFullYear() ? day : dayYear).format(t);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

/** Full date and time, for tooltips and the activity log. */
export const when = (iso: string) => stamp.format(new Date(iso));

/** An order date "2027-03-02" as "2 Mar 2027". */
export const date = (iso: string) => dayYear.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`));

export const ms = (n: number | null) => (n === null ? "" : n < 1000 ? `${Math.round(n)} ms` : `${(n / 1000).toFixed(1)} s`);

export const plural = (n: number, one: string, many = `${one}s`) => `${int(n)} ${n === 1 ? one : many}`;
const hm = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });
/** "09:41" for a time today, "25 Nov" for an earlier day: the feed's time column. */
export function clock(iso: string, now = Date.now()): string {
  const t = new Date(iso);
  return t.toDateString() === new Date(now).toDateString() ? hm.format(t) : day.format(t);
}

/** Older records use “line” for an order item. Apply only to generated summaries, never source evidence. */
export const itemWording = (text: string) => text.replace(/\b([Ll])ine(s?)\b/g, (_, initial: string, plural: string) =>
  `${initial === "L" ? "Item" : "item"}${plural}`);
