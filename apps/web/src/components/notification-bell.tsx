"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { Icon } from "./icons";

type Item = { id: string; kind: string; record_type: string | null; record_id: string | null; title: string; read_at: string | null; created_at: string };
type Inbox = { unread: number; items: Item[] };

function href(n: Item, founder: boolean) {
  if (n.record_type === "task" && n.record_id) return `/tasks/${n.record_id}`;
  if (n.record_type === "brief") return "/brief";
  if (n.record_type === "initiative" && n.record_id) return `/strategy?id=${n.record_id}`;
  if (n.record_type === "strategy") return "/strategy";
  if (n.record_type === "plan") return n.record_id ? `/planning?plan=${n.record_id}` : "/planning";
  if (n.record_type === "task_proposal") return `/planning?tasks=${n.record_id}`;
  if (n.record_type === "my_plan") return "/my-plan";
  if (n.record_type === "queue") return "/queue";
  if (n.record_type === "hub_post" && n.record_id) return `/context#${n.record_id}`;
  if (n.kind === "brief.ready") return "/brief";
  if (n.record_type === "weekly_report") return "/report";
  if (n.record_type === "ideas") return "/context?kind=idea";
  if (n.record_type === "learning_report") return "/report?tab=learning";
  if (n.record_type === "founder_record") return "/brain?tab=knowledge&section=open_questions";
  if (n.record_type === "memory_test") return "/brain?tab=test";
  if (n.record_type === "escalation") return "/escalations";
  if (n.record_type === "instructions" || n.record_type === "special_instruction") return "/instructions";
  if (n.record_type === "email") return "/settings#email";
  if (n.record_type === "followup") return "/queue?tab=followups";
  if (n.record_type === "checkin") return founder && n.record_id ? `/checkins/${n.record_id}` : "/today";
  return "#";
}

const lagosDay = (d: Date) => d.toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });

// In-app notifications; refreshed every minute and on each page change.
export function NotificationBell({ founder, align = "right", tone = "light" }: { founder: boolean; align?: "left" | "right"; tone?: "light" | "dark" }) {
  const path = usePathname();
  const [inbox, setInbox] = useState<Inbox | null>(null);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const load = useCallback(() => {
    api.get<Inbox>("/notifications").then(setInbox).catch(() => null);
  }, []);
  useEffect(() => {
    load();
    const t = setInterval(load, 60_000);
    return () => clearInterval(t);
  }, [load, path]);
  useEffect(() => setOpen(false), [path]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    const onClick = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("mousedown", onClick);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("mousedown", onClick);
    };
  }, [open]);

  async function readAll() {
    await api.post("/notifications/read", {}).catch(() => null);
    load();
  }

  const unread = inbox?.unread ?? 0;
  const today = lagosDay(new Date());
  const items = inbox?.items ?? [];
  const sections: [string, Item[]][] = [
    ["Today", items.filter((n) => lagosDay(new Date(n.created_at)) === today)],
    ["Earlier", items.filter((n) => lagosDay(new Date(n.created_at)) !== today)],
  ];
  const button =
    tone === "dark"
      ? "text-white/70 hover:bg-white/10 hover:text-white"
      : "border border-line bg-surface text-muted shadow-card hover:text-ink";

  return (
    <div ref={box} className="relative">
      <button
        onClick={() => setOpen((o) => !o)}
        aria-label={`Notifications, ${unread} unread`}
        aria-expanded={open}
        className={`relative flex h-9 w-9 items-center justify-center rounded-lg transition-colors ${button}`}
      >
        <Icon name="bell" size={18} />
        {unread ? (
          <span
            key={unread}
            className={`animate-pop absolute -right-1.5 -top-1.5 min-w-[18px] rounded-full bg-risk-fill px-1 text-center text-[11px] font-semibold leading-[18px] text-on-fill ring-2 ${
              tone === "dark" ? "ring-navy" : "ring-surface"
            }`}
          >
            {unread > 99 ? "99+" : unread}
          </span>
        ) : null}
      </button>
      {open ? (
        <div
          className={`absolute ${align === "left" ? "left-0" : "right-0"} z-50 mt-2 w-[22rem] max-w-[calc(100vw-2rem)] animate-enter overflow-hidden rounded-2xl border border-line bg-surface text-ink shadow-pop`}
        >
          <div className="flex items-center justify-between border-b border-line px-4 py-3">
            <span className="font-display text-sm font-semibold">Notifications</span>
            {unread ? (
              <button onClick={readAll} className="text-xs font-medium text-brand hover:underline">
                Mark all read
              </button>
            ) : null}
          </div>
          {!inbox || items.length === 0 ? (
            <p className="flex flex-col items-center gap-2 px-4 py-8 text-sm text-muted">
              <Icon name="bell" size={22} />
              Nothing yet.
            </p>
          ) : (
            <div className="max-h-[26rem] overflow-y-auto p-2">
              {sections.map(([label, list]) =>
                list.length ? (
                  <div key={label} className="mb-1">
                    <p className="px-2 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">{label}</p>
                    <ul>
                      {list.map((n) => (
                        <li key={n.id}>
                          <Link
                            href={href(n, founder)}
                            onClick={() => void api.post("/notifications/read", { ids: [n.id] }).catch(() => null)}
                            className="flex gap-3 rounded-xl px-2 py-2.5 text-sm transition-colors hover:bg-raised"
                          >
                            <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${n.read_at ? "bg-line" : "bg-brand"}`} aria-hidden="true" />
                            <span className="min-w-0">
                              <span className={`block ${n.read_at ? "text-muted" : "font-medium text-ink"}`}>{n.title}</span>
                              <span className="block text-xs text-muted">
                                {new Date(n.created_at).toLocaleString("en-GB", { timeZone: "Africa/Lagos", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
                              </span>
                            </span>
                          </Link>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null,
              )}
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
