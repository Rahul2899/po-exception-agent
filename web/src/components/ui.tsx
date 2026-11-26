import { FileQuestion, Loader2 } from "lucide-react";
import { Link } from "react-router-dom";
import { useId, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { Status } from "@/api/types";
import { cx } from "@/lib/format";
import { statusInfo, TONE, type Tone } from "@/lib/labels";

type Variant = "primary" | "secondary" | "ghost" | "danger";
const VARIANT: Record<Variant, string> = {
  primary: "bg-brand text-bg border-transparent hover:brightness-110 active:brightness-95",
  secondary: "bg-bg text-ink border-line-strong hover:bg-surface-2",
  ghost: "text-ink-2 border-transparent hover:bg-surface-2 hover:text-ink",
  danger: "bg-bg text-warn border-line-strong hover:bg-warn-soft",
};

export function Button({ variant = "secondary", busy, className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean }) {
  return (
    <button type="button" {...rest} disabled={rest.disabled || busy}
      className={cx("inline-flex h-8 shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-md border px-3 text-sm font-medium transition disabled:opacity-55 [&_svg]:size-4", VARIANT[variant], className)}>
      {busy && <Loader2 className="animate-spin" aria-hidden="true" />}
      {children}
    </button>
  );
}

export function IconButton({ label, className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <Tooltip text={label}>
      <button type="button" aria-label={label} {...rest}
        className={cx("grid size-8 place-items-center rounded-md text-ink-2 transition hover:bg-surface-2 hover:text-ink disabled:opacity-40 [&_svg]:size-4", className)}>
        {children}
      </button>
    </Tooltip>
  );
}

export function Pill({ tone, children, className }: { tone: Tone; children: ReactNode; className?: string }) {
  return <span className={cx("inline-flex h-5 items-center gap-1.5 whitespace-nowrap rounded-sm px-1.5 text-xs font-medium", TONE[tone].soft, className)}>{children}</span>;
}

/** A status as a coloured pill, with a spinner while the document is still being read. */
export function StatusPill({ status }: { status: Status }) {
  const s = statusInfo(status);
  return (
    <Pill tone={s.tone}>
      {status === "processing" ? <Loader2 className="size-3 animate-spin" aria-hidden="true" /> : <span className={cx("size-1.5 rounded-full", TONE[s.tone].dot)} />}
      {s.label}
    </Pill>
  );
}

/** Hover or keyboard focus shows a short label. Fixed position, so scroll containers never clip it. */
export function Tooltip({ text, children, side = "top" }: { text: ReactNode; children: ReactNode; side?: "top" | "bottom" | "right" }) {
  const id = useId();
  const [at, setAt] = useState<DOMRect | null>(null);
  const show = (e: { currentTarget: HTMLElement }) => setAt((e.currentTarget.firstElementChild ?? e.currentTarget).getBoundingClientRect());
  const hide = () => setAt(null);
  const style = at && {
    top: { left: at.left + at.width / 2, top: at.top - 6, transform: "translate(-50%, -100%)" },
    bottom: { left: at.left + at.width / 2, top: at.bottom + 6, transform: "translateX(-50%)" },
    right: { left: at.right + 8, top: at.top + at.height / 2, transform: "translateY(-50%)" },
  }[side];
  return (
    <span className="inline-flex" onMouseEnter={show} onMouseLeave={hide} onFocus={show} onBlur={hide} onKeyDown={(e) => e.key === "Escape" && hide()} aria-describedby={at ? id : undefined}>
      {children}
      {style && createPortal(
        <span id={id} role="tooltip" style={style}
          className="fade-in pointer-events-none fixed z-[70] w-max max-w-72 rounded-md bg-ink px-2 py-1 text-xs font-normal text-bg shadow-pop">
          {text}
        </span>, document.body)}
    </span>
  );
}

export const Kbd = ({ children }: { children: ReactNode }) => (
  <kbd className="inline-grid h-[18px] min-w-[18px] place-items-center rounded-sm border border-line-strong bg-bg px-1 font-sans text-2xs font-medium text-muted">{children}</kbd>
);

export const Skeleton = ({ className }: { className?: string }) => <div className={cx("animate-pulse rounded-sm bg-surface-2", className)} aria-hidden="true" />;

export function Empty({ icon, title, children, action }: { icon: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="fade-in flex flex-col items-center px-6 py-16 text-center">
      <div className="mb-4 grid size-11 place-items-center rounded-lg border border-line bg-bg text-muted [&_svg]:size-5">{icon}</div>
      <h2 className="text-md">{title}</h2>
      {children && <p className="mt-1 max-w-sm text-ink-2">{children}</p>}
      {action && <div className="mt-5 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-md border border-warn/30 bg-warn-soft px-3 py-2 text-sm text-warn">
      <span className="min-w-0 flex-1">{message}</span>
      {onRetry && <Button onClick={onRetry} className="h-7">Try again</Button>}
    </div>
  );
}

/** A page section title with optional count and trailing controls. */
export function SectionTitle({ children, count, right }: { children: ReactNode; count?: number; right?: ReactNode }) {
  return (
    <div className="mb-2 flex min-h-7 items-center gap-2">
      <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">{children}</h2>
      {count !== undefined && <span className="num rounded-sm bg-surface-2 px-1.5 text-2xs font-medium text-ink-2">{count}</span>}
      <div className="ml-auto flex items-center gap-1">{right}</div>
    </div>
  );
}
export function PageSkeleton() {
  return (
    <div className="space-y-3 p-6" role="status" aria-label="Loading">
      <Skeleton className="h-5 w-48" /><Skeleton className="h-3.5 w-80" /><Skeleton className="mt-6 h-40 w-full" />
    </div>
  );
}
export function NotFound({ what = "page" }: { what?: string }) {
  return (
    <Empty icon={<FileQuestion />} title={`This ${what} does not exist`} action={<Link to="/" className="link">Go to the overview</Link>}>
      The link may be old, or the item was removed.
    </Empty>
  );
}

export interface Segment { id: string; label: string; short?: string; count: number | undefined }

/** A row of filters with counts. With `short` labels, the long one shows once the container is 30rem wide. */
export function Segmented({ label, options, value, onChange, className }: { label: string; options: Segment[]; value: string; onChange: (id: string) => void; className?: string }) {
  return (
    <div role="tablist" aria-label={label} className={cx("thin-scroll flex overflow-x-auto rounded-md bg-surface-2 p-0.5", className)}>
      {options.map((o) => (
        <button key={o.id} role="tab" aria-selected={o.id === value} onClick={() => onChange(o.id)} title={o.label}
          className={cx("flex h-7 min-w-fit flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-[5px] px-2 text-xs transition", o.id === value ? "bg-bg font-medium text-ink shadow-[0_0_0_1px_var(--line),0_1px_2px_rgb(0_0_0/0.06)]" : "text-ink-2 hover:text-ink")}>
          {o.short ? <><span className="@[30rem]:hidden">{o.short}</span><span className="hidden @[30rem]:inline">{o.label}</span></> : o.label}
          <span className={cx("num text-2xs", o.id === value ? "text-ink-2" : "text-muted")}>{o.count ?? "–"}</span>
        </button>
      ))}
    </div>
  );
}
