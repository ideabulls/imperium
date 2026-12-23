"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Ring } from "@/components/charts";
import { DailyLogForm } from "@/components/daily-log";
import { Button, ErrorNote, inputClass } from "@/components/form";
import { Icon } from "@/components/icons";
import { TaskRow } from "@/components/task-row";
import { Badge, Card, Empty, PageSkeleton } from "@/components/ui";
import { api } from "@/lib/api";
import type { MyToday } from "@/lib/dailylog";
import { fmtDay, fmtTime, type Task } from "@/lib/tasks";

type Item = { id: string; kind: string; hat_name: string | null; prompt: string; answer_type: string; choices: string[] | null; answer: { value: unknown } | null };
type Today = {
  day: string;
  status: "open" | "submitted" | "missed" | "none";
  reason: string | null;
  late: boolean;
  submitted_at: string | null;
  items: Item[];
  founder_away_until: string | null;
};
type SheetItem = { id: string; kind: string; text: string; task_id: string | null; task_number: number | null; initiative_number?: number | null };
type Sheet = { id: string; day: string; status: string; released_at: string | null; read_at: string | null; items: SheetItem[] };
type Action = { task_id: string; number: number; title: string; owner_name: string | null; state: string; due_on: string | null };
type Meeting = { id: string; title: string; held_on: string; kind: string; counterpart: string | null; actions: Action[] };

const REASON: Record<string, string> = {
  weekend: "No check-in at the weekend.",
  holiday: "Today is a holiday. No check-in.",
  leave: "You are on leave today. Your areas' questions go to your backup.",
  day_off: "Today is not on your working schedule. No check-in.",
  founder: "Check-ins are for staff. Your overview is on Radar.",
};
const LABEL: Record<string, string> = {
  follow_up: "Follow-up", week_start: "Week start", mid_week: "Mid-week", week_close: "Week close", standing: "Every day",
};
const CLOSED = new Set(["done", "verified", "cancelled"]);

function greeting() {
  const h = Number(new Date().toLocaleString("en-GB", { timeZone: "Africa/Lagos", hour: "2-digit", hour12: false }));
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

function Question({ item, n, disabled, onSaved }: { item: Item; n: number; disabled: boolean; onSaved: (id: string, answered: boolean) => void }) {
  const [value, setValue] = useState(String(item.answer?.value ?? ""));
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  async function save(next: string = value) {
    if (next === String(item.answer?.value ?? "") && state !== "error") return;
    setState("saving");
    try {
      const answer = item.answer_type === "number" && next !== "" ? Number(next) : next;
      await api.put(`/checkins/today/items/${item.id}`, { answer });
      item.answer = next.trim() ? { value: answer } : null;
      setState("saved");
      onSaved(item.id, !!next.trim());
    } catch {
      setState("error");
    }
  }
  const options = item.answer_type === "yes_no" ? ["Yes", "No"] : item.answer_type === "choice" ? item.choices ?? [] : null;
  const followUp = item.kind === "follow_up";
  const answered = !!item.answer;
  return (
    <li
      className={`relative rounded-2xl border p-4 transition-colors ${
        followUp ? "border-ai/30 bg-ai/[0.04]" : answered ? "border-ok/25 bg-surface" : "border-line/80 bg-surface"
      }`}
    >
      <div className="mb-2 flex items-center gap-2">
        <span
          className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
            answered ? "bg-ok-fill text-white" : "bg-raised text-muted"
          }`}
          aria-hidden="true"
        >
          {answered ? <Icon name="check" size={13} strokeWidth={2.75} /> : n}
        </span>
        {followUp ? (
          <Badge tone="ai">Follow-up from Bimad</Badge>
        ) : (
          <span className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">{item.hat_name ?? LABEL[item.kind] ?? ""}</span>
        )}
        <span className="ml-auto h-4 text-xs" aria-live="polite">
          {state === "saving" ? <span className="text-muted">Saving…</span> : state === "saved" ? <span className="animate-pop inline-flex items-center gap-1 font-medium text-ok"><Icon name="check" size={12} strokeWidth={2.5} />Saved</span> : state === "error" ? <span className="font-medium text-risk">Not saved. Try again.</span> : null}
        </span>
      </div>
      <label className="mb-3 block text-[15px] font-semibold leading-snug text-ink" htmlFor={item.id}>{item.prompt}</label>
      {options ? (
        <div className="flex flex-wrap gap-2">
          {options.map((o) => (
            <button
              key={o}
              type="button"
              disabled={disabled}
              aria-pressed={value === o}
              onClick={() => { setValue(o); void save(o); }}
              className={`min-h-11 min-w-[4.5rem] rounded-xl border px-4 py-2 text-sm font-semibold transition-all active:scale-[0.98] disabled:opacity-60 ${
                value === o ? "border-brand bg-brand text-brand-ink shadow-[0_6px_16px_-8px_rgb(52_88_232/0.8)]" : "border-line bg-surface text-ink hover:border-brand/40 hover:bg-brand/5"
              }`}
            >
              {o}
            </button>
          ))}
        </div>
      ) : item.answer_type === "number" || item.answer_type === "money" || item.answer_type === "date" ? (
        <input id={item.id} type={item.answer_type === "date" ? "date" : "number"} inputMode={item.answer_type === "date" ? undefined : "decimal"} value={value} disabled={disabled}
          onChange={(e) => { setValue(e.target.value); setState("idle"); }} onBlur={() => save()} className={`${inputClass} w-full text-sm sm:w-56`} />
      ) : (
        <textarea id={item.id} rows={2} value={value} disabled={disabled}
          onChange={(e) => { setValue(e.target.value); setState("idle"); }} onBlur={() => save()} className={`${inputClass} w-full text-sm`} />
      )}
    </li>
  );
}

export default function TodayPage() {
  const me = useMe();
  const [t, setT] = useState<Today | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [lateReason, setLateReason] = useState<string | null>(null); // null until asked
  const [justSubmitted, setJustSubmitted] = useState(false);
  const [log, setLog] = useState<MyToday | null>(null);
  const [answered, setAnswered] = useState<Set<string>>(new Set());
  const [sheet, setSheet] = useState<Sheet | null | undefined>(undefined);
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [meetings, setMeetings] = useState<Meeting[] | null>(null);
  const load = useCallback(() => {
    api.get<Today>("/checkins/today").then((x) => {
      setT(x);
      setAnswered(new Set(x.items.filter((i) => i.answer).map((i) => i.id)));
    }).catch((e: Error) => setError(e.message));
  }, []);
  const loadLog = useCallback(() => {
    api.get<MyToday>("/daily-log/today").then(setLog).catch(() => null);
  }, []);
  useEffect(loadLog, [loadLog]);
  useEffect(load, [load]);
  useEffect(() => {
    api.get<{ sheet: Sheet | null }>("/instructions/today").then((r) => setSheet(r.sheet)).catch(() => setSheet(null));
    api.get<Task[]>("/tasks?state=open").then(setTasks).catch(() => setTasks([]));
    api.get<Meeting[]>("/meetings?limit=5").then(setMeetings).catch(() => setMeetings([]));
  }, []);

  async function submit() {
    const hhmm = new Date().toLocaleString("en-GB", { timeZone: "Africa/Lagos", hour: "2-digit", minute: "2-digit", hour12: false });
    if (hhmm > "10:30" && !lateReason?.trim()) {
      setLateReason(lateReason ?? "");
      setTimeout(() => document.getElementById("late-reason")?.focus(), 0);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const x = await api.post<Today>("/checkins/today/submit", { late_reason: lateReason?.trim() || null });
      setT(x);
      setJustSubmitted(true);
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }
  const onSaved = useCallback((id: string, isAnswered: boolean) => {
    setAnswered((s) => {
      const n = new Set(s);
      if (isAnswered) n.add(id);
      else n.delete(id);
      return n;
    });
  }, []);

  if (!t) return error ? <ErrorNote message={error} /> : <PageSkeleton />;
  const dayLabel = new Date(t.day + "T12:00:00").toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
  const total = t.items.length;
  const done = answered.size;
  const followUps = t.items.filter((i) => i.kind === "follow_up");
  const followUpsOpen = followUps.filter((i) => !answered.has(i.id)).length;
  const sortedTasks = [...(tasks ?? [])].sort((a, b) => Number(b.overdue) - Number(a.overdue) || (a.due_on ?? "9999").localeCompare(b.due_on ?? "9999"));
  const myActions = (meetings ?? []).flatMap((m) => m.actions.filter((a) => a.owner_name === me?.full_name && !CLOSED.has(a.state)).map((a) => ({ ...a, meeting: m.title })));
  const logState = !log ? null : log.today.log ? (log.today.log.status === "missed" ? "Missed" : "Written") : log.today.needed ? "Due 18:00" : "Not needed";
  const ciTone = t.status === "submitted" ? "ok" : t.status === "missed" ? "risk" : "brand";

  return (
    <div className="flex flex-col gap-5">
      {/* Greeting and progress */}
      <section className="bg-executive relative overflow-hidden rounded-3xl p-5 text-white shadow-lift ring-1 ring-white/10 md:p-7">
        <span className="bg-imperium absolute inset-x-0 top-0 h-[3px]" aria-hidden="true" />
        <div className="pointer-events-none absolute -right-16 -top-20 h-60 w-60 rounded-full bg-[#7956f3]/25 blur-3xl" aria-hidden="true" />
        <p className="relative text-xs font-semibold uppercase tracking-[0.14em] text-white/60">{dayLabel}</p>
        <h1 className="relative mt-1 font-display text-2xl font-bold md:text-3xl">
          {greeting()}{me ? `, ${me.full_name.split(" ")[0]}` : ""}
        </h1>
        <div className="relative mt-4 flex flex-wrap items-center gap-4">
          {t.status !== "none" ? (
            <div className="flex items-center gap-3">
              <Ring pct={total ? (100 * done) / total : 0} tone={ciTone} size={56} stroke={6} label={`Check-in ${done} of ${total} answered`}>
                <span className="text-xs font-bold tabular-nums">{done}/{total}</span>
              </Ring>
              <div>
                <p className="text-sm font-semibold">Check-in</p>
                <p className="text-xs text-white/65">
                  {t.status === "submitted" ? `Submitted${t.late ? " (late)" : ""}` : t.status === "missed" ? "Missed" : "Due 10:30 WAT"}
                </p>
              </div>
            </div>
          ) : null}
          {logState ? (
            <div className="flex items-center gap-3 border-white/15 sm:border-l sm:pl-4">
              <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/10 ring-1 ring-white/15">
                <Icon name={logState === "Written" ? "check" : "notebook"} size={18} />
              </span>
              <div>
                <p className="text-sm font-semibold">Daily Log</p>
                <p className="text-xs text-white/65">{logState === "Due 18:00" ? "15:00 to 18:00 WAT" : logState}</p>
              </div>
            </div>
          ) : null}
          {followUps.length ? (
            <div className="flex items-center gap-3 border-white/15 sm:border-l sm:pl-4">
              <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/10 ring-1 ring-white/15">
                <Icon name="context" size={18} />
              </span>
              <div>
                <p className="text-sm font-semibold">{followUpsOpen ? `${followUpsOpen} follow-up${followUpsOpen === 1 ? "" : "s"} to answer` : "Follow-ups answered"}</p>
                <p className="text-xs text-white/65">From Bimad, in your check-in</p>
              </div>
            </div>
          ) : null}
        </div>
      </section>

      <ErrorNote message={error} />

      {/* Briefing questions */}
      {t.status === "none" ? (
        <Card title="Check-in" icon="sunrise"><Empty>{REASON[t.reason ?? ""] ?? "No check-in today."}</Empty></Card>
      ) : (
        <section aria-labelledby="checkin-title">
          <div className="mb-3 flex items-end justify-between gap-3">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-brand">Today&apos;s briefing questions</p>
              <h2 id="checkin-title" className="font-display text-lg font-bold text-ink">
                {t.status === "submitted" ? `Submitted${t.late ? " (late)" : ""}` : t.status === "missed" ? "Missed" : `${done} of ${total} answered`}
              </h2>
            </div>
            <span className="text-xs text-muted">Answers save as you go</span>
          </div>
          {t.status === "submitted" ? (
            <p className={`mb-3 flex items-start gap-2.5 rounded-xl border border-ok/25 bg-ok/10 px-4 py-3 text-sm text-ink ${justSubmitted ? "animate-pop" : ""}`}>
              <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-ok-fill text-white"><Icon name="check" size={12} strokeWidth={3} /></span>
              Thank you. You can still correct an answer today. Your Daily Instructions arrive after Bimad&apos;s review.
            </p>
          ) : null}
          <ul className="flex flex-col gap-3">
            {t.items.map((i, n) => <Question key={i.id} item={i} n={n + 1} disabled={t.status === "missed"} onSaved={onSaved} />)}
          </ul>
          {t.status === "open" && lateReason !== null ? (
            <div className="mt-3 rounded-2xl border border-warn/40 bg-warn/10 p-4">
              <label htmlFor="late-reason" className="mb-2 block text-[15px] font-semibold text-ink">It is after 10:30. What held you up?</label>
              <textarea id="late-reason" rows={2} maxLength={1000} value={lateReason} onChange={(e) => setLateReason(e.target.value)} className={`${inputClass} w-full text-sm`} />
              <p className="mt-1 text-xs text-muted">Bimad sees your answer. Then press Submit.</p>
            </div>
          ) : null}
          {t.status === "open" ? (
            <div className="sticky bottom-[76px] z-20 mt-3 md:bottom-4">
              <Button className="h-12 w-full text-[15px] shadow-pop" onClick={submit} disabled={busy}>
                {busy ? "Submitting…" : (
                  <>
                    <Icon name="check" size={18} strokeWidth={2.25} />
                    Submit check-in · {done} of {total} answered
                  </>
                )}
              </Button>
            </div>
          ) : null}
        </section>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        {/* My instructions */}
        <Card
          title="My instructions"
          icon="clipboard"
          tone={sheet && !sheet.read_at ? "brand" : "default"}
          action={<Link href="/instructions" className="font-medium text-brand hover:underline">{sheet && !sheet.read_at ? "Read and confirm" : "Open"}</Link>}
        >
          {sheet === undefined ? <div className="skeleton h-16" /> : !sheet ? (
            <Empty>Not released yet. They arrive by 11:30 WAT after Bimad&apos;s review. Carry on with your open tasks and weekly commitments.</Empty>
          ) : (
            <>
              <p className="mb-2 flex flex-wrap items-center gap-2 text-xs text-muted">
                Released {fmtTime(sheet.released_at)}
                {sheet.read_at ? <Badge tone="ok">Read</Badge> : <Badge tone="brand">Not confirmed yet</Badge>}
              </p>
              <ol className="flex flex-col gap-2">
                {sheet.items.slice(0, 4).map((i, n) => (
                  <li key={i.id} className="flex gap-2.5 text-sm text-ink">
                    <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-brand/10 text-[11px] font-bold text-brand">{n + 1}</span>
                    {i.task_id ? <Link className="hover:underline" href={`/tasks/${i.task_id}`}>{i.text}</Link> : <span>{i.text}</span>}
                  </li>
                ))}
              </ol>
              {sheet.items.length > 4 ? <p className="mt-2 text-xs text-muted">{sheet.items.length - 4} more on the Instructions page.</p> : null}
            </>
          )}
        </Card>

        {/* My tasks */}
        <Card title="My tasks" icon="tasks" action={<Link href="/tasks" className="font-medium text-brand hover:underline">All tasks</Link>}>
          {tasks === null ? <div className="skeleton h-16" /> : sortedTasks.length === 0 ? (
            <Empty>No open tasks.</Empty>
          ) : (
            <>
              <ul>{sortedTasks.slice(0, 4).map((x) => <TaskRow key={x.id} t={x} />)}</ul>
              {sortedTasks.length > 4 ? <p className="mt-1 text-xs text-muted">{sortedTasks.length - 4} more open.</p> : null}
            </>
          )}
        </Card>

        {/* Meetings */}
        <Card title="Meetings" icon="meetings" action={<Link href="/meetings" className="font-medium text-brand hover:underline">Meetings</Link>}>
          {meetings === null ? <div className="skeleton h-16" /> : (
            <div className="flex flex-col gap-3">
              {myActions.length ? (
                <div>
                  <p className="mb-1.5 text-xs font-semibold uppercase tracking-[0.1em] text-muted">My open action items</p>
                  <ul className="flex flex-col gap-1.5">
                    {myActions.slice(0, 4).map((a) => (
                      <li key={a.task_id}>
                        <Link href={`/tasks/${a.task_id}`} className="flex items-center justify-between gap-2 rounded-lg bg-raised/60 px-3 py-2 text-sm hover:bg-raised">
                          <span className="min-w-0"><span className="text-muted">#{a.number}</span> {a.title}<span className="block truncate text-xs text-muted">From {a.meeting}</span></span>
                          <span className="shrink-0 text-xs text-muted">{fmtDay(a.due_on)}</span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {meetings.length ? (
                <div>
                  <p className="mb-1.5 text-xs font-semibold uppercase tracking-[0.1em] text-muted">Recent meetings</p>
                  <ul className="flex flex-col divide-y divide-line/70 text-sm">
                    {meetings.slice(0, 3).map((m) => (
                      <li key={m.id} className="flex items-center justify-between gap-2 py-2">
                        <span className="min-w-0 truncate font-medium text-ink">{m.title}{m.counterpart ? <span className="font-normal text-muted"> · {m.counterpart}</span> : null}</span>
                        <span className="shrink-0 text-xs text-muted">{fmtDay(m.held_on)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                <Empty>No meetings recorded yet.</Empty>
              )}
            </div>
          )}
        </Card>

        {/* Share */}
        <Link
          href="/context"
          className="ai-edge group flex flex-col justify-between gap-4 rounded-2xl p-5 shadow-card transition-transform hover:-translate-y-0.5"
        >
          <span className="flex items-center gap-3">
            <span className="bg-imperium flex h-11 w-11 items-center justify-center rounded-xl text-white"><Icon name="share" size={20} /></span>
            <span>
              <span className="block font-display text-lg font-bold text-ink">Share an experience</span>
              <span className="text-sm text-muted">What happened, what you heard, an idea or a worry</span>
            </span>
          </span>
          <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand">
            Open Company Context
            <Icon name="arrowRight" size={16} className="transition-transform group-hover:translate-x-0.5" />
          </span>
        </Link>
      </div>

      {log?.previous ? (
        <DailyLogForm key={`p${log.previous.day}`} slot={log.previous} tasks={log.tasks} title="Missed Daily Log (write it late today)"
          onSaved={() => { loadLog(); }} />
      ) : null}
      {log?.today.needed ? (
        <DailyLogForm key={`t${log.today.day}-${log.today.editable}`} slot={log.today} tasks={log.tasks} title="Daily Log · due 18:00 WAT"
          onSaved={() => { loadLog(); }} />
      ) : null}
    </div>
  );
}
