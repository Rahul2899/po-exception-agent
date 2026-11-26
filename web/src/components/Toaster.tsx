import { CircleAlert, CircleCheck, Inbox, X } from "lucide-react";
import { useEffect, useState } from "react";
import { cx } from "@/lib/format";

interface ToastAction { label: string; run: () => void }
interface ToastOptions { error?: boolean; info?: boolean; action?: ToastAction }
interface Toast extends ToastOptions { id: number; text: string }

let next = 1;
const listeners = new Set<(t: Toast) => void>();

/** Show a short message at the bottom of the screen, optionally with one action (Undo, Open). */
export function toast(text: string, opts: ToastOptions = {}) {
  const t = { id: next++, text, ...opts };
  for (const l of listeners) l(t);
}

const LIFETIME_MS = 6000;

export function Toaster() {
  const [toasts, setToasts] = useState<Toast[]>([]);
  useEffect(() => {
    const add = (t: Toast) => {
      setToasts((all) => [...all.slice(-2), t]);
      window.setTimeout(() => setToasts((all) => all.filter((x) => x.id !== t.id)), LIFETIME_MS);
    };
    listeners.add(add);
    return () => { listeners.delete(add); };
  }, []);
  const close = (id: number) => setToasts((all) => all.filter((x) => x.id !== id));
  return (
    <div aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-16 z-[80] flex flex-col items-center gap-2 px-3 md:bottom-5">
      {toasts.map((t) => (
        <div key={t.id} role="status" className="rise-in pointer-events-auto flex max-w-[min(30rem,100%)] items-center gap-3 rounded-lg bg-ink py-2 pl-3 pr-2 text-sm text-bg shadow-pop">
          {t.error ? <CircleAlert className="size-4 shrink-0 text-warn" aria-hidden="true" />
            : t.info ? <Inbox className="size-4 shrink-0 text-review" aria-hidden="true" />
            : <CircleCheck className="size-4 shrink-0 text-ok" aria-hidden="true" />}
          <span className="min-w-0 flex-1">{t.text}</span>
          {t.action && (
            <button type="button" onClick={() => { t.action?.run(); close(t.id); }} className="rounded-sm px-2 py-0.5 font-medium text-bg underline-offset-2 hover:underline">{t.action.label}</button>
          )}
          <button type="button" aria-label="Dismiss" onClick={() => close(t.id)} className={cx("grid size-6 place-items-center rounded-sm opacity-60 hover:opacity-100")}><X className="size-3.5" /></button>
        </div>
      ))}
    </div>
  );
}
