import { BarChart3, Files, Inbox, LayoutDashboard, Moon, Package, Plus, Search, Sun, WifiOff } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { announceChange, api } from "@/api/client";
import { onLive, startLive, useLiveState } from "@/api/live";
import type { ApiStatus } from "@/api/types";
import { useResource } from "@/api/useResource";
import { AgentPanel, AgentSwitch, OverviewContext, useOverviewResource } from "@/features/overview/AgentPanel";
import { cx, int } from "@/lib/format";
import { docPath } from "@/lib/labels";
import { useTheme } from "@/lib/useTheme";
import { Logo } from "./Logo";
import { SearchPalette } from "./SearchPalette";
import { toast, Toaster } from "./Toaster";
import { IconButton, Kbd, Tooltip } from "./ui";

interface NavEntry { to: string; label: string; short: string; icon: typeof Inbox; match: (p: string) => boolean }
const NAV: NavEntry[] = [
  { to: "/", label: "Overview", short: "Overview", icon: LayoutDashboard, match: (p) => p === "/" },
  { to: "/review", label: "Needs you", short: "Needs you", icon: Inbox, match: (p) => p.startsWith("/review") },
  { to: "/documents", label: "All documents", short: "Documents", icon: Files, match: (p) => p.startsWith("/documents") },
  { to: "/orders", label: "Orders", short: "Orders", icon: Package, match: (p) => p.startsWith("/orders") },
  { to: "/quality", label: "Quality", short: "Quality", icon: BarChart3, match: (p) => p === "/quality" || p === "/video" },
];
/** Only documents received this recently toast as new; an older one changing status stays quiet. */
const NEW_WITHIN_MS = 5 * 60 * 1000;

/** Exceptions waiting for a person: the "Needs you" badge. */
function useLocalNeedsYouCount(local: boolean): number | null {
  const { data } = useResource(() => local ? api.documents({ limit: 1 }) : Promise.resolve(null),
    local ? "needs-you-local" : "needs-you-hosted", local ? 30000 : undefined);
  return data ? data.counts.needs_review ?? 0 : null;
}

function NavItem({ entry, active, badge }: { entry: NavEntry; active: boolean; badge?: number | null }) {
  return (
    <NavLink to={entry.to} aria-current={active ? "page" : undefined}
      className={cx("flex h-8 items-center gap-2.5 rounded-md px-2.5 text-sm transition", active ? "bg-bg font-medium text-ink shadow-[0_0_0_1px_var(--line)]" : "text-ink-2 hover:bg-surface-2 hover:text-ink")}>
      <entry.icon className={cx("size-4", active ? "text-brand" : "text-muted")} aria-hidden="true" />
      {entry.label}
      {!!badge && <span className="num ml-auto rounded-sm bg-review-soft px-1.5 text-2xs font-semibold leading-4 text-review" aria-label={`${badge} waiting`}>{int(badge)}</span>}
    </NavLink>
  );
}

function ReaderDot({ data }: { data: ApiStatus | null }) {
  if (!data) return null;
  const label = data.model_ready ? "AI models" : "Offline reader";
  return (
    <Tooltip text={`${data.reader} · v${data.version}`} side="bottom">
      <span tabIndex={0} className="hidden h-7 items-center gap-2 rounded-md px-2 text-xs text-muted sm:flex">{label}</span>
    </Tooltip>
  );
}

/** A quiet pill while the live stream is down (the API restarting); nothing when all is well. */
function LivePill() {
  const live = useLiveState();
  if (live !== "retrying") return null;
  return (
    <span role="status" className="fade-in flex h-6 items-center gap-1.5 rounded-full border border-line bg-canvas px-2.5 text-xs text-ink-2">
      <WifiOff className="size-3 text-muted" aria-hidden="true" />Reconnecting…
    </span>
  );
}

function ThemeButton() {
  const [theme, toggle] = useTheme();
  return <IconButton label={theme === "dark" ? "Light theme" : "Dark theme"} onClick={toggle}>{theme === "dark" ? <Sun /> : <Moon />}</IconButton>;
}

/** ⌘K or Ctrl+K anywhere opens the search palette. */
function useSearchShortcut(open: () => void) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); open(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
}

/** Start the live stream and toast every new exception once: "New: Hartwig Verbindungstechnik needs you". */
function useLiveToasts(enabled: boolean) {
  const navigate = useNavigate();
  const told = useRef(new Set<string>());
  useEffect(() => {
    if (!enabled) return;
    startLive();
    return onLive((e) => {
      if (e.kind !== "document" || e.doc.status !== "needs_review" || told.current.has(e.doc.id)) return;
      if (Date.now() - new Date(e.doc.received_at).getTime() > NEW_WITHIN_MS) return;
      told.current.add(e.doc.id);
      const path = docPath(e.doc.id, e.doc.status);
      toast(`New: ${e.doc.supplier ?? "a supplier"} needs you`, { info: true, action: { label: "Open", run: () => navigate(path) } });
    });
  }, [enabled, navigate]);
}

export function Shell({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  const { data: status } = useResource(api.status, "status");
  const local = status !== null && status.live_events !== false;
  const overview = useOverviewResource(local);
  const localNeedsYou = useLocalNeedsYouCount(local);
  const needsYou = local ? localNeedsYou : overview.data?.last_24h.needs_review ?? null;
  const [searching, setSearching] = useState(false);
  useSearchShortcut(() => setSearching(true));
  useLiveToasts(local);
  useEffect(() => {
    if (local) return;
    const refreshWhenVisible = () => { if (!document.hidden) announceChange(); };
    document.addEventListener("visibilitychange", refreshWhenVisible);
    return () => document.removeEventListener("visibilitychange", refreshWhenVisible);
  }, [local]);
  const mac = /Mac|iP/.test(navigator.platform);
  return (
    <div className="flex h-dvh overflow-hidden">
      <aside className="hidden w-[220px] shrink-0 flex-col border-r border-line bg-canvas px-3 pb-3 md:flex">
        <NavLink to="/" className="flex h-13 items-center gap-2 px-1.5" aria-label="Plumbline overview">
          <Logo size={22} />
          <span className="text-md font-semibold tracking-tight">Plumbline</span>
        </NavLink>
        <AgentPanel overview={overview} />
        <nav aria-label="Main" className="flex flex-col gap-0.5">
          {NAV.map((n) => <NavItem key={n.to} entry={n} active={n.match(pathname)} badge={n.to === "/review" ? needsYou : undefined} />)}
        </nav>
        <div className="mt-auto flex items-center gap-1.5">
          <NavLink to="/upload" className={cx("flex h-8 flex-1 items-center gap-2 rounded-md border px-2.5 text-xs font-medium transition", pathname.startsWith("/upload") ? "border-brand bg-brand-soft text-brand" : "border-line bg-bg text-ink hover:border-line-strong")}>
            <Plus className="size-3.5" aria-hidden="true" />Add document
          </NavLink>
          <ThemeButton />
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col bg-bg">
        <header className="flex h-13 shrink-0 items-center gap-2 border-b border-line px-3 sm:px-4">
          <NavLink to="/" className="md:hidden" aria-label="Plumbline overview"><Logo size={22} /></NavLink>
          <button type="button" onClick={() => setSearching(true)}
            className="flex h-8 min-w-0 flex-1 max-w-[26rem] items-center gap-2 rounded-md border border-line bg-canvas px-2.5 text-sm text-muted transition hover:border-line-strong">
            <Search className="size-4 shrink-0" aria-hidden="true" />
            <span className="flex-1 truncate text-left">Search documents, orders, suppliers</span>
            <span className="hidden gap-0.5 sm:flex"><Kbd>{mac ? "⌘" : "Ctrl"}</Kbd><Kbd>K</Kbd></span>
          </button>
          <div className="ml-auto flex shrink-0 items-center gap-1.5">
            {local && <LivePill />}
            <ReaderDot data={status} />
            <span className="md:hidden"><AgentSwitch overview={overview} compact /></span>
            <span className="md:hidden"><ThemeButton /></span>
          </div>
        </header>
        <main id="main" className="min-h-0 flex-1 overflow-hidden pb-14 md:pb-0">
          <OverviewContext value={overview}>{children}</OverviewContext>
        </main>
      </div>
      <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-40 grid h-14 grid-cols-5 border-t border-line bg-bg md:hidden">
        {NAV.map((n) => (
          <NavLink key={n.to} to={n.to} className={cx("relative flex flex-col items-center justify-center gap-0.5 text-2xs", n.match(pathname) ? "font-medium text-brand" : "text-muted")}>
            <n.icon className="size-5" aria-hidden="true" />
            {n.short}
            {n.to === "/review" && !!needsYou && <span className="num absolute left-[calc(50%+6px)] top-1.5 rounded-full bg-review px-1 text-2xs leading-4 text-bg">{needsYou}</span>}
          </NavLink>
        ))}
      </nav>
      {searching && <SearchPalette onClose={() => setSearching(false)} />}
      <Toaster />
    </div>
  );
}
