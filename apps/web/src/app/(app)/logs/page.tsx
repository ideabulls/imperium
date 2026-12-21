"use client";

import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { FileList, Outcomes } from "@/components/daily-log";
import { Button, ErrorNote } from "@/components/form";
import { Card, Empty, PageTitle, Loading } from "@/components/ui";
import { api } from "@/lib/api";
import { BLOCKER_LABEL, type DailyLog, STATUS_LABEL, dayLabel } from "@/lib/dailylog";

type Row = {
  user_id: string;
  full_name: string;
  working: boolean;
  log_id: string | null;
  status: string;
  blocker_status: string | null;
  week_on_time: number;
  week_late: number;
  week_missed: number;
};

const TONE: Record<string, string> = { on_time: "text-ok", late: "text-warn", missed: "text-risk", pending: "text-muted", not_working: "text-muted" };

function Entry({ log, founder, onChange }: { log: DailyLog; founder: boolean; onChange: (l: DailyLog) => void }) {
  const [reply, setReply] = useState(log.founder_reply ?? "");
  const [error, setError] = useState<string | null>(null);
  async function act(fn: () => Promise<DailyLog>) {
    setError(null);
    try {
      onChange(await fn());
    } catch (e) {
      setError((e as Error).message);
    }
  }
  const rows: [string, string | null][] = [
    ["Done", log.did],
    ["Blocked", log.blocked],
    ["Needs", log.need],
    ["Learned", log.learned],
    ["Other", log.notes],
  ];
  return (
    <li className="flex flex-col gap-2 py-4">
      <div className="flex flex-wrap items-baseline gap-2">
        {founder ? <span className="font-semibold">{log.full_name}</span> : null}
        <span className="text-sm text-muted">{dayLabel(log.day)}</span>
        <span className={`text-xs font-medium uppercase ${TONE[log.status]}`}>{STATUS_LABEL[log.status]}</span>
        {BLOCKER_LABEL[log.blocker_status] ? <span className="text-xs text-muted">· {BLOCKER_LABEL[log.blocker_status]}</span> : null}
      </div>
      {log.status === "missed" ? (
        <p className="text-sm text-muted">No log was written.</p>
      ) : (
        <dl className="grid grid-cols-[5.5rem_1fr] gap-x-3 gap-y-1 text-sm">
          {rows.filter(([, v]) => v).map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-muted">{k}</dt>
              <dd className="whitespace-pre-wrap">{v}</dd>
            </div>
          ))}
        </dl>
      )}
      <FileList files={log.files} />
      {founder ? (
        <>
          {log.outcomes.length ? <Outcomes log={{ ...log, founder_reply: null, blocker_status: "none" }} /> : null}
          {log.status !== "missed" ? (
            <div className="flex flex-col gap-2 sm:flex-row">
              <input aria-label="Short reply"
                className="flex-1 rounded-md border border-line bg-surface px-3 py-2 text-sm"
                placeholder="Short reply, e.g. Good catch, I'll call the client"
                value={reply}
                maxLength={2000}
                onChange={(e) => setReply(e.target.value)}
              />
              <Button variant="plain" disabled={!reply.trim() || reply === log.founder_reply}
                onClick={() => act(() => api.put<DailyLog>(`/daily-log/${log.id}/reply`, { text: reply }))}>
                Reply
              </Button>
            </div>
          ) : null}
          <div className="flex flex-wrap gap-2">
            {log.learned && !log.sent_to_curator_at ? (
              <Button variant="plain" onClick={() => act(() => api.post<DailyLog>(`/daily-log/${log.id}/send-to-curator`))}>
                Send learning to curator
              </Button>
            ) : null}
            {log.sent_to_curator_at ? <span className="text-xs text-muted">Learning sent to the curator.</span> : null}
            {log.blocker_status === "open" || log.blocker_status === "picked_up" ? (
              <Button variant="plain" onClick={() => act(() => api.post<DailyLog>(`/daily-log/${log.id}/clear`))}>
                Mark blocker cleared
              </Button>
            ) : null}
          </div>
        </>
      ) : (
        <>
          <Outcomes log={log} />
          {log.blocker_status === "open" || log.blocker_status === "picked_up" ? (
            <Button variant="plain" onClick={() => act(() => api.post<DailyLog>(`/daily-log/${log.id}/clear`))}>
              My blocker is cleared
            </Button>
          ) : null}
        </>
      )}
      <ErrorNote message={error} />
    </li>
  );
}

function FounderView() {
  const today = new Date().toISOString().slice(0, 10);
  const [day, setDay] = useState(today);
  const [person, setPerson] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [logs, setLogs] = useState<DailyLog[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<Row[]>(`/daily-log/overview?day=${day}`).then(setRows).catch((e: Error) => setError(e.message));
    const q = new URLSearchParams({ to_day: day });
    if (person) q.set("user_id", person);
    api.get<DailyLog[]>(`/daily-log?${q}`).then(setLogs).catch((e: Error) => setError(e.message));
  }, [day, person]);
  useEffect(load, [load]);
  return (
    <>
      <PageTitle sub="Private to each author and you. Imperium reads them in the 10:30 analysis and the Friday report.">Daily Logs</PageTitle>
      <div className="flex flex-col gap-4">
        <ErrorNote message={error} />
        <Card title="By person">
          <label className="mb-3 flex items-center gap-2 text-sm">
            Day
            <input type="date" value={day} onChange={(e) => setDay(e.target.value)} className="rounded-md border border-line bg-surface px-2 py-1 text-sm" />
          </label>
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase text-muted">
              <tr><th className="py-1">Person</th><th>That day</th><th>This week (on time / late / missed)</th><th /></tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rows.map((r) => (
                <tr key={r.user_id}>
                  <td className="py-2 font-medium">{r.full_name}</td>
                  <td className={TONE[r.status]}>{STATUS_LABEL[r.status]}{r.blocker_status === "open" ? " · blocker" : ""}</td>
                  <td className="tabular-nums">{r.week_on_time} / {r.week_late} / {r.week_missed}</td>
                  <td className="text-right">
                    <button type="button" className="text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand" onClick={() => setPerson(person === r.user_id ? "" : r.user_id)}>
                      {person === r.user_id ? "Show all" : "Only this person"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        <Card title="Last 14 days">
          {logs === null ? <Loading /> : logs.length === 0 ? <Empty>No logs yet.</Empty> : (
            <ul className="divide-y divide-line">
              {logs.map((l) => (
                <Entry key={l.id} log={l} founder onChange={(n) => setLogs(logs.map((x) => (x.id === n.id ? n : x)))} />
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}

function StaffView() {
  const [logs, setLogs] = useState<DailyLog[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<DailyLog[]>("/daily-log/mine?limit=60").then(setLogs).catch((e: Error) => setError(e.message));
  }, []);
  const written = logs?.filter((l) => l.status !== "missed").length ?? 0;
  return (
    <>
      <PageTitle sub="Only you and Bimad can read your logs. Write today's log on the Today screen.">My Daily Logs</PageTitle>
      <ErrorNote message={error} />
      <Card title={logs ? `${written} of ${logs.length} written` : "History"}>
        {logs === null ? <Loading /> : logs.length === 0 ? <Empty>No logs yet.</Empty> : (
          <ul className="divide-y divide-line">
            {logs.map((l) => (
              <Entry key={l.id} log={l} founder={false} onChange={(n) => setLogs(logs.map((x) => (x.id === n.id ? n : x)))} />
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}

export default function LogsPage() {
  const me = useMe();
  if (!me) return null;
  return me.role === "founder" ? <FounderView /> : <StaffView />;
}
