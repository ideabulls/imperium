"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ErrorNote } from "@/components/form";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDay } from "@/lib/tasks";

type Radar = {
  day: string;
  working_day: boolean;
  checkins: { submitted: number; late: number; expected: number };
  instructions: { released: number; read: number; drafts: number };
  tasks: { open: number; overdue: number; blocked: number; pushed_back: number; to_verify: number; verified_7d: number };
  escalations: Record<string, number>;
  top_escalations: { id: string; level: number; title: string; person: string | null; record_type: string | null; record_id: string | null }[];
  queue_pending: number;
  brief_status: string | null;
  brief_headline: string | null;
  commitments: { done: number; open: number; total: number; people: number };
  ai: { spent: number; cap: number };
  away_today: string[];
};
type Row = { user_id: string; full_name: string; checkin_id: string | null; status: string; late: boolean; answered: number; questions: number };

const STATUS: Record<string, string> = { submitted: "Submitted", open: "Not yet", missed: "Missed", none: "No check-in" };

function Stat({ label, value, href, tone }: { label: string; value: string | number; href?: string; tone?: string }) {
  const body = (
    <div className="rounded-xl border border-line bg-surface p-3">
      <p className={`text-2xl font-semibold tabular-nums ${tone ?? ""}`}>{value}</p>
      <p className="text-xs text-muted">{label}</p>
    </div>
  );
  return href ? <Link href={href}>{body}</Link> : body;
}

export default function RadarPage() {
  const [r, setR] = useState<Radar | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<Radar>("/radar").then(setR).catch((e: Error) => setError(e.message));
    api.get<Row[]>("/checkins/overview").then(setRows).catch(() => null);
  }, []);
  if (!r) return <ErrorNote message={error} />;
  const esc = (l: number) => r.escalations[`L${l}`] ?? 0;
  const high = esc(2) + esc(3);
  return (
    <>
      <PageTitle sub={`${fmtDay(r.day)}${r.working_day ? "" : " · not a working day"}`}>Company Radar</PageTitle>
      <div className="flex flex-col gap-4">
        {r.brief_headline || r.brief_status ? (
          <Link href="/brief" className="bg-executive rounded-2xl p-5 text-white shadow-lift">
            <p className="text-xs uppercase tracking-wide opacity-70">Chairman Brief{r.brief_status === "reviewed" ? " · reviewed" : ""}</p>
            <p className="font-semibold">{r.brief_headline ?? "Open today's brief"}</p>
          </Link>
        ) : null}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Stat label="Check-ins received" value={`${r.checkins.submitted}/${r.checkins.expected}`} tone={r.checkins.submitted < r.checkins.expected ? "text-warn" : "text-ok"} />
          <Stat label="Waiting in the Queue" value={r.queue_pending} href="/queue" tone={r.queue_pending ? "text-brand" : ""} />
          <Stat label="Instructions read" value={`${r.instructions.read}/${r.instructions.released}`} href="/instructions" />
          <Stat label="Escalations at L2–L3" value={high} href="/escalations" tone={high ? "text-risk" : ""} />
          <Stat label="Open tasks" value={r.tasks.open} href="/tasks" />
          <Stat label="Overdue" value={r.tasks.overdue} href="/tasks" tone={r.tasks.overdue ? "text-risk" : ""} />
          <Stat label="Blocked" value={r.tasks.blocked} href="/tasks" tone={r.tasks.blocked ? "text-risk" : ""} />
          <Stat label="Done, to verify" value={r.tasks.to_verify} href="/tasks" tone={r.tasks.to_verify ? "text-brand" : ""} />
        </div>
        {r.top_escalations.length ? (
          <Card title="Needs you (L2 and L3)">
            <ul className="divide-y divide-line text-sm">
              {r.top_escalations.map((e) => (
                <li key={e.id} className="py-2">
                  <span className={`mr-2 rounded px-1.5 py-0.5 text-xs font-semibold ${e.level >= 3 ? "bg-risk text-on-fill" : "bg-risk/10 text-risk"}`}>L{e.level}</span>
                  {e.record_type === "task" && e.record_id ? <Link className="underline" href={`/tasks/${e.record_id}`}>{e.title}</Link> : e.title}
                </li>
              ))}
            </ul>
          </Card>
        ) : null}
        <Card title={`Check-ins today · ${r.checkins.submitted} of ${r.checkins.expected}`}>
          {rows.length === 0 ? <Empty>No staff accounts yet. Add them under People.</Empty> : (
            <ul className="divide-y divide-line text-sm">
              {rows.map((x) => (
                <li key={x.user_id} className="flex items-center justify-between py-2">
                  <span className="font-medium">{x.full_name}</span>
                  <span className={x.status === "submitted" ? "text-ok" : x.status === "missed" ? "text-risk" : "text-muted"}>
                    {STATUS[x.status]}{x.late ? " (late)" : ""}
                    {x.checkin_id && x.status !== "none" ? <> · <Link className="text-brand underline" href={`/checkins/${x.checkin_id}`}>{x.answered}/{x.questions}</Link></> : null}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <div className="grid gap-4 sm:grid-cols-2">
          {r.commitments.total ? (
            <Card title="This week's commitments">
              <p className="text-sm">{r.commitments.done} of {r.commitments.total} done · {r.commitments.people} people set them</p>
              <Link href="/week" className="text-sm text-brand underline">See the team week</Link>
            </Card>
          ) : null}
          {r.away_today.length ? (
            <Card title="Away today"><p className="text-sm">{r.away_today.join(", ")}</p></Card>
          ) : null}
          <Card title="AI this month">
            <p className="text-sm">USD {r.ai.spent.toFixed(2)} of {r.ai.cap.toFixed(0)}</p>
            <div className="mt-2 h-1.5 rounded bg-line"><div className="h-1.5 rounded bg-brand" style={{ width: `${Math.min(100, (100 * r.ai.spent) / r.ai.cap)}%` }} /></div>
          </Card>
        </div>
      </div>
    </>
  );
}
