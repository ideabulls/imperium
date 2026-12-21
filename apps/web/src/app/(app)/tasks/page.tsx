"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { ErrorNote } from "@/components/form";
import { TaskRow } from "@/components/task-row";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import type { Task } from "@/lib/tasks";

type Column = {
  owner_id: string | null;
  owner_name: string;
  open: number;
  load: number;
  capacity: number | null;
  overdue: number;
  blocked: number;
  awaiting_ack: number;
  done_awaiting_verify: number;
  tasks: Task[];
};
type Ledger = {
  user_id: string;
  full_name: string;
  assigned: number;
  acknowledged_on_time: number;
  acknowledged_late: number;
  awaiting_ack_overdue: number;
  pushed_back: number;
  done: number;
  done_on_time: number;
  done_late: number;
  open_overdue: number;
  blocked_now: number;
  slips: number;
};

function MyTasks() {
  const [show, setShow] = useState<"open" | "done" | "closed">("open");
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setTasks(null);
    api.get<Task[]>(`/tasks?state=${show}`).then(setTasks).catch((e: Error) => setError(e.message));
  }, [show]);
  const tab = (k: typeof show, label: string) => (
    <button onClick={() => setShow(k)} className={`rounded-md px-3 py-1.5 text-sm ${show === k ? "bg-brand text-brand-ink" : "border border-line"}`}>
      {label}
    </button>
  );
  return (
    <>
      <div className="mb-3 flex gap-2">{tab("open", "Open")}{tab("done", "Awaiting verification")}{tab("closed", "Closed")}</div>
      <ErrorNote message={error} />
      <Card title="My tasks">
        {!tasks ? <Empty>Loading…</Empty> : tasks.length === 0 ? <Empty>Nothing here.</Empty> : (
          <ul className="divide-y divide-line">{tasks.map((t) => <TaskRow key={t.id} t={t} />)}</ul>
        )}
      </Card>
    </>
  );
}

function Board({ readOnly }: { readOnly: boolean }) {
  const [cols, setCols] = useState<Column[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<Column[]>("/tasks/board").then(setCols).catch((e: Error) => setError(e.message));
  }, []);
  if (error) return <ErrorNote message={error} />;
  if (!cols) return <Empty>Loading…</Empty>;
  if (cols.length === 0) return <Empty>No staff accounts yet. Add them under People.</Empty>;
  const maxLoad = Math.max(12, ...cols.map((c) => c.load));
  return (
    <div className="flex flex-col gap-4">
      {readOnly ? <p className="text-sm text-muted">Coordinator view: you can see everyone&apos;s tasks; only Bimad changes them.</p> : null}
      {cols.map((c) => (
        <Card key={c.owner_id ?? "none"} title={c.owner_name}>
          <div className="mb-2 flex items-center gap-2 text-xs text-muted" title="Load: small task 1, medium 3, large 8, size not set 2. Capacity comes from the person's profile.">
            <span className={`w-24 ${c.capacity && c.load > c.capacity ? "font-medium text-risk" : ""}`}>
              Load {c.load}{c.capacity ? ` / ${c.capacity}` : ""}
            </span>
            <div className="h-2 flex-1 overflow-hidden rounded bg-line">
              <div className={`h-full ${
                c.capacity
                  ? c.load > c.capacity ? "bg-risk" : c.load > 0.8 * c.capacity ? "bg-warn" : "bg-ok"
                  : c.load > 16 ? "bg-risk" : c.load > 10 ? "bg-warn" : "bg-ok"
              }`} style={{ width: `${Math.min(100, (100 * c.load) / (c.capacity ?? maxLoad))}%` }} />
            </div>
            {c.capacity && c.load > c.capacity ? <span className="text-risk">over capacity</span> : null}
          </div>
          <p className="mb-1 flex flex-wrap gap-3 text-xs text-muted">
            <span>{c.open} open</span>
            {c.awaiting_ack ? <span>{c.awaiting_ack} not acknowledged</span> : null}
            {c.overdue ? <span className="text-risk">{c.overdue} overdue</span> : null}
            {c.blocked ? <span className="text-risk">{c.blocked} blocked</span> : null}
            {c.done_awaiting_verify ? <span className="text-ok">{c.done_awaiting_verify} to verify</span> : null}
          </p>
          {c.tasks.length === 0 ? <Empty>No open tasks.</Empty> : (
            <ul className="divide-y divide-line">{c.tasks.map((t) => <TaskRow key={t.id} t={t} />)}</ul>
          )}
        </Card>
      ))}
    </div>
  );
}

function LedgerView() {
  const [rows, setRows] = useState<Ledger[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<Ledger[]>("/tasks/ledger?days=30").then(setRows).catch((e: Error) => setError(e.message));
  }, []);
  if (error) return <ErrorNote message={error} />;
  if (!rows) return <Empty>Loading…</Empty>;
  const cell = "px-2 py-2 text-right tabular-nums";
  return (
    <Card title="Accountability, last 30 days">
      <p className="mb-2 text-xs text-muted">Facts per person on tasks assigned in the period. Not a ranking.</p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-xs text-muted">
            <tr>
              <th className="px-2 py-1 text-left">Person</th>
              <th className={cell}>Given</th>
              <th className={cell}>Ack on time</th>
              <th className={cell}>Ack late</th>
              <th className={cell}>Pushed back</th>
              <th className={cell}>Done on time</th>
              <th className={cell}>Done late</th>
              <th className={cell}>Overdue now</th>
              <th className={cell}>Blocked now</th>
              <th className={cell}>Date moves</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((r) => (
              <tr key={r.user_id}>
                <td className="px-2 py-2 font-medium">{r.full_name}</td>
                <td className={cell}>{r.assigned}</td>
                <td className={cell}>{r.acknowledged_on_time}</td>
                <td className={cell}>{r.acknowledged_late + r.awaiting_ack_overdue}</td>
                <td className={cell}>{r.pushed_back}</td>
                <td className={cell}>{r.done_on_time}</td>
                <td className={cell}>{r.done_late}</td>
                <td className={`${cell} ${r.open_overdue ? "text-risk" : ""}`}>{r.open_overdue}</td>
                <td className={cell}>{r.blocked_now}</td>
                <td className={cell}>{r.slips}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

export default function TasksPage() {
  const me = useMe();
  const founder = me?.role === "founder";
  const [view, setView] = useState<"mine" | "board" | "ledger">(founder ? "board" : "mine");
  const tabs: [typeof view, string][] = founder
    ? [["board", "Team board"], ["ledger", "Accountability"]]
    : me?.is_coordinator
      ? [["mine", "My tasks"], ["board", "Team board"]]
      : [];
  return (
    <>
      <div className="flex items-start justify-between">
        <PageTitle sub={founder ? "Assign, follow and verify work." : "Acknowledge new tasks within 2 working hours."}>Tasks</PageTitle>
        {founder ? <Link href="/tasks/new" className="rounded-md bg-brand px-3 py-2 text-sm font-medium text-brand-ink">New task</Link> : null}
      </div>
      {tabs.length ? (
        <div className="mb-4 flex gap-2">
          {tabs.map(([k, label]) => (
            <button key={k} onClick={() => setView(k)} className={`rounded-md px-3 py-1.5 text-sm ${view === k ? "bg-ink text-surface" : "border border-line"}`}>
              {label}
            </button>
          ))}
        </div>
      ) : null}
      {view === "mine" ? <MyTasks /> : view === "board" ? <Board readOnly={!founder} /> : <LedgerView />}
    </>
  );
}
