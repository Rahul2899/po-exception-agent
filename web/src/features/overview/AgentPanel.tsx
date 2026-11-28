import { Mail, Pause, Play, Send, Server, type LucideIcon } from "lucide-react";
import { createContext, useContext, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { announceChange, api } from "@/api/client";
import type { Connector, Overview } from "@/api/types";
import { useResource, type Resource } from "@/api/useResource";
import { toast } from "@/components/Toaster";
import { Tooltip } from "@/components/ui";
import { ago, cx, when } from "@/lib/format";
import { docPath } from "@/lib/labels";

export const OverviewContext = createContext<Resource<Overview> | null>(null);

/** Share the shell's overview with the dashboard. */
export function useOverview(): Resource<Overview> {
  const overview = useContext(OverviewContext);
  if (!overview) throw new Error("Overview requires the Plumbline shell.");
  return overview;
}

/** Poll only the local backend, where the mailbox can change independently. */
export const useOverviewResource = (local: boolean) => useResource(api.overview, "overview", local ? 30000 : undefined);

/** Re-render every `ms` so relative times ("2 min ago") move on their own. */
export function useNow(ms = 30000): number {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), ms);
    return () => window.clearInterval(timer);
  }, [ms]);
  return now;
}

const KIND: Record<string, { icon: LucideIcon; label: string }> = {
  mailbox: { icon: Mail, label: "Mailbox" },
  erp: { icon: Server, label: "ERP" },
  outbox: { icon: Send, label: "Outbox" },
};

function ConnectorRow({ connector, now }: { connector: Connector; now: number }) {
  const kind = KIND[connector.kind] ?? { icon: Server, label: connector.name };
  const on = connector.status === "connected";
  const last = connector.last_event_at;
  return (
    <li className="flex h-6 items-center gap-2 text-xs">
      <kind.icon className="size-3.5 shrink-0 text-muted" aria-hidden="true" />
      <span className="min-w-0 flex-1 truncate text-ink-2" title={connector.name}>{kind.label}</span>
      <Tooltip text={last ? `${connector.name} · ${when(last)}` : connector.name}>
        <span tabIndex={0} className="num flex items-center gap-1.5 text-2xs text-muted">
          {last ? ago(last, now) : "no events"}
          <span className={cx("size-1.5 rounded-full", on ? "bg-ok" : "bg-line-strong")} role="img" aria-label={on ? "Connected" : "Paused"} />
        </span>
      </Tooltip>
    </li>
  );
}

/** The agent's state and a pause/resume switch for the demo feed (POST /api/feed). */
export function AgentSwitch({ overview, compact = false }: { overview: Resource<Overview>; compact?: boolean }) {
  const { data, reload, setData } = overview;
  const [busy, setBusy] = useState(false);
  const running = data?.feed.running ?? false;
  const toggle = async () => {
    if (!data) return;
    setBusy(true);
    try {
      const res = await api.setFeed(!running);
      setData({ ...data, feed: { ...data.feed, running: res.running } });
      reload();
    } catch (e) {
      toast((e as Error).message, { error: true });
    }
    setBusy(false);
  };
  const label = !data ? "Feed" : running ? "Live feed on" : "Auto-feed off";
  return (
    <button type="button" onClick={() => void toggle()} disabled={!data || busy} aria-pressed={running}
      title={running ? "Pause simulated incoming supplier emails" : "Start simulated incoming supplier emails"}
      className={cx("group flex h-8 items-center gap-2 rounded-md border border-line bg-bg px-2.5 text-sm transition hover:border-line-strong disabled:opacity-60", compact ? "" : "w-full")}>
      <span className={cx("size-2 shrink-0 rounded-full", running ? "live-dot bg-ok" : "bg-line-strong")} aria-hidden="true" />
      <span className={cx("truncate font-medium", compact && "hidden sm:inline")}>{label}</span>
      <span className="ml-auto grid size-5 place-items-center rounded-sm text-muted group-hover:text-ink" aria-hidden="true">
        {running ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
      </span>
    </button>
  );
}

/** Sidebar block: the agent switch and the connectors it works through, each with its last event. */
export function AgentPanel({ overview }: { overview: Resource<Overview> }) {
  const now = useNow();
  const navigate = useNavigate();
  const running = overview.data?.feed.running ?? false;
  const intervalMs = Math.max(10, overview.data?.feed.interval_s ?? 20) * 1000;

  useEffect(() => {
    if (!running) return;
    const tick = async () => {
      if (document.hidden) return;
      try {
        const res = await api.feedTick();
        if (!res.running) {
          announceChange();
          if (res.capped) toast(`Demo feed paused after ${res.capped} documents.`, { info: true });
          return;
        }
        if (res.document) {
          announceChange();
          const d = res.document;
          toast(`New: ${d.supplier ?? "Supplier"} — ${d.title}`, {
            info: true,
            action: { label: "Open", run: () => navigate(docPath(d.id, d.status)) },
          });
        }
      } catch {
        // Local Python backend streams live arrivals over SSE directly; ignore 404.
      }
    };
    const timer = window.setInterval(() => void tick(), intervalMs);
    return () => window.clearInterval(timer);
  }, [running, intervalMs, navigate]);

  return (
    <section aria-label="Agent" className="mb-4 mt-1">
      <AgentSwitch overview={overview} />
      <ul className="mt-2 px-1">
        {overview.data?.connectors.map((c) => <ConnectorRow key={c.kind + c.name} connector={c} now={now} />)}
      </ul>
    </section>
  );
}
