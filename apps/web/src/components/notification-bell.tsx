"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

type Item = { id: string; kind: string; record_type: string | null; record_id: string | null; title: string; read_at: string | null; created_at: string };
type Inbox = { unread: number; items: Item[] };

function href(n: Item, founder: boolean) {
  if (n.record_type === "task" && n.record_id) return `/tasks/${n.record_id}`;
  if (n.record_type === "brief") return "/brief";
  if (n.record_type === "initiative" && n.record_id) return `/strategy?id=${n.record_id}`;
  if (n.record_type === "queue") return "/queue";
  if (n.record_type === "hub_post" && n.record_id) return `/context#${n.record_id}`;
  if (n.kind === "brief.ready") return "/brief";
  if (n.record_type === "escalation") return "/escalations";
  if (n.record_type === "instructions") return "/instructions";
  if (n.record_type === "followup") return "/queue?tab=followups";
  if (n.record_type === "checkin") return founder && n.record_id ? `/checkins/${n.record_id}` : "/today";
  return "#";
}

// In-app notifications; refreshed every minute and on each page change.
export function NotificationBell({ founder, align = "right" }: { founder: boolean; align?: "left" | "right" }) {
  const path = usePathname();
  const [inbox, setInbox] = useState<Inbox | null>(null);
  const [open, setOpen] = useState(false);
  const load = useCallback(() => {
    api.get<Inbox>("/notifications").then(setInbox).catch(() => null);
  }, []);
  useEffect(() => {
    load();
    const t = setInterval(load, 60_000);
    return () => clearInterval(t);
  }, [load, path]);
  useEffect(() => setOpen(false), [path]);

  async function readAll() {
    await api.post("/notifications/read", {}).catch(() => null);
    load();
  }

  const unread = inbox?.unread ?? 0;
  return (
    <div className="relative">
      <button onClick={() => setOpen((o) => !o)} aria-label={`Notifications, ${unread} unread`} className="relative rounded-md border border-line px-2 py-1 text-sm">
        Alerts
        {unread ? <span className="ml-1 rounded-full bg-risk px-1.5 text-xs font-semibold text-white">{unread}</span> : null}
      </button>
      {open ? (
        <div className={`absolute ${align === "left" ? "left-0" : "right-0"} z-20 mt-2 w-80 max-w-[90vw] rounded-lg border border-line bg-surface p-2 shadow-lg`}>
          <div className="mb-1 flex items-center justify-between px-1">
            <span className="text-sm font-semibold">Notifications</span>
            {unread ? <button onClick={readAll} className="text-xs text-brand underline">Mark all read</button> : null}
          </div>
          {!inbox || inbox.items.length === 0 ? (
            <p className="p-2 text-sm text-muted">Nothing yet.</p>
          ) : (
            <ul className="max-h-96 divide-y divide-line overflow-y-auto">
              {inbox.items.map((n) => (
                <li key={n.id}>
                  <Link
                    href={href(n, founder)}
                    onClick={() => void api.post("/notifications/read", { ids: [n.id] }).catch(() => null)}
                    className={`block px-2 py-2 text-sm hover:bg-canvas ${n.read_at ? "text-muted" : "font-medium"}`}
                  >
                    {n.title}
                    <span className="block text-xs font-normal text-muted">
                      {new Date(n.created_at).toLocaleString("en-GB", { timeZone: "Africa/Lagos", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </div>
  );
}
