"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Attach } from "@/components/daily-log";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Icon } from "@/components/icons";
import { Shifts } from "@/components/task-proposal";
import { Badge, Card, Empty, Loading, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { byUrgency, type MyPlan, type MyTask } from "@/lib/plan-tasks";
import { fmtDay, fmtTime, STATE_LABEL } from "@/lib/tasks";

function Urgent({ plan, onSent }: { plan: MyPlan; onSent: (p: MyPlan) => void }) {
  const [open, setOpen] = useState(false);
  const [what, setWhat] = useState("");
  const [on, setOn] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!open) return <Button variant="plain" className="self-start" onClick={() => setOpen(true)}><Icon name="alert" size={16} />Something urgent came up</Button>;
  return (
    <Card title="Something urgent came up" icon="alert" tone="brand">
      <form className="flex flex-col gap-3 text-sm" onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true); setError(null);
        try {
          onSent(await api.post<MyPlan>("/my-plan/urgent", { what, happens_on: on || null }));
          setOpen(false); setWhat(""); setOn("");
        } catch (err) { setError((err as Error).message); }
        setBusy(false);
      }}>
        <label className="flex flex-col gap-1 font-medium text-ink">What happened, and why can it not wait?
          <textarea required minLength={5} maxLength={1000} rows={3} value={what} onChange={(e) => setWhat(e.target.value)} className={fieldClass} placeholder="For example: a large prospect wants to meet on Thursday morning." />
        </label>
        <label className="flex w-48 flex-col gap-1 font-medium text-ink">When? (optional)<input type="date" min={plan.today} value={on} onChange={(e) => setOn(e.target.value)} className={fieldClass} /></label>
        <p className="text-muted">Imperium suggests to Bimad which of your tasks can move. Your plan changes when Bimad approves.</p>
        <ErrorNote message={error} />
        <div className="flex gap-2"><Button type="submit" disabled={busy}>{busy ? "Sending…" : "Send to Bimad"}</Button><Button type="button" variant="plain" onClick={() => setOpen(false)}>Cancel</Button></div>
      </form>
    </Card>
  );
}

function TaskCard({ t, today, own, onChange }: { t: MyTask; today: string; own: boolean; onChange: () => void }) {
  const [mode, setMode] = useState<"view" | "progress" | "help" | "file">("view");
  const [pct, setPct] = useState(t.progress_pct);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const over = ["done", "verified"].includes(t.state);
  const working = ["acknowledged", "in_progress", "blocked"].includes(t.state);
  const urgent = t.priority === "urgent" || t.priority === "high";
  async function act(action: string, extra: Record<string, unknown> = {}) {
    setBusy(true); setError(null);
    try { await api.post(`/tasks/${t.id}/actions`, { action, ...extra }); setMode("view"); setNote(""); onChange(); } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }
  const facts: [string, string | null][] = [
    ["Done means", t.definition_of_done], ["Measured by", t.kpi ? `${t.kpi}${t.kpi_target ? `: ${t.kpi_target}` : ""}` : null], ["Needs", t.needs],
  ];
  return (
    <li className={`rounded-2xl border bg-surface/95 p-4 shadow-card md:p-5 ${t.priority === "urgent" && !over ? "border-risk/50" : "border-line/80"}`}>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <h3 className="min-w-0 flex-1 basis-56 font-display text-base font-semibold leading-snug text-ink">
          <Link href={`/tasks/${t.id}`} className="hover:text-brand">{t.title}</Link>
        </h3>
        <p className={`text-sm ${t.overdue ? "font-semibold text-risk" : "text-muted"}`}>{t.overdue ? "Overdue: " : t.starts_on && t.starts_on > today ? `${fmtDay(t.starts_on)} to ` : "Due "}{fmtDay(t.due_on)}</p>
      </div>
      <p className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-muted">
        {urgent && !over ? <Badge tone="risk" dot={false}>{t.priority}</Badge> : null}
        <Badge tone={over ? "ok" : t.state === "blocked" ? "risk" : "brand"}>{STATE_LABEL[t.state] ?? t.state}</Badge>
        {t.country ? <span>{t.country}, {t.division}</span> : null}
        {t.files ? <span>{t.files} file{t.files === 1 ? "" : "s"}</span> : null}
      </p>
      {t.supports ? <p className="mt-2 flex items-start gap-2 text-sm text-ink"><Icon name="target" size={16} className="mt-0.5 text-brand" />{t.supports}</p> : null}
      {t.moved && !over ? (
        <div className="mt-3 rounded-xl border border-warn/30 bg-warn/[0.07] px-3 py-2.5">
          <p className="mb-1 text-sm font-semibold text-ink">{"priority" in t.moved.after && Object.keys(t.moved.after).length === 1 ? "New priority" : Object.keys(t.moved.after).length ? "Moved" : "Handed to you"} on {fmtTime(t.moved.on)}</p>
          <Shifts before={t.moved.before} after={t.moved.after} />
          {t.moved.reason ? <p className="mt-1 text-sm text-ink">{t.moved.reason}</p> : null}
        </div>
      ) : null}
      {over ? null : (
        <>
          <dl className="mt-3 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
            {facts.filter(([, v]) => v).map(([k, v]) => <div key={k}><dt className="text-xs font-semibold text-muted">{k}</dt><dd className="text-ink">{v}</dd></div>)}
          </dl>
          <div className="mt-3 flex items-center gap-3">
            <div className="h-2 flex-1 overflow-hidden rounded-full bg-raised" role="progressbar" aria-label="Progress" aria-valuenow={t.progress_pct} aria-valuemin={0} aria-valuemax={100}><div className="h-full rounded-full bg-brand" style={{ width: `${t.progress_pct}%` }} /></div>
            <span className="text-sm tabular-nums text-muted">{t.progress_pct}%</span>
          </div>
          {own ? (
            <div className="mt-3 flex flex-wrap gap-2">
              {t.state === "assigned" ? <Button disabled={busy} onClick={() => act("acknowledge")}>Acknowledge</Button> : null}
              {working ? <Button variant="plain" onClick={() => setMode(mode === "progress" ? "view" : "progress")}>Update progress</Button> : null}
              <Button variant="plain" onClick={() => setMode(mode === "help" ? "view" : "help")}>Ask for help</Button>
              {working ? <Button variant="plain" onClick={() => setMode(mode === "file" ? "view" : "file")}>Add evidence</Button> : null}
              <Link href={`/tasks/${t.id}`} className="inline-flex min-h-10 items-center rounded-lg px-3 text-sm font-semibold text-brand hover:underline">{working ? "Finish or report a problem" : "Open the task"}</Link>
            </div>
          ) : null}
        </>
      )}
      {mode === "progress" ? (
        <form className="animate-enter mt-3 flex flex-col gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); void act("progress", { progress_pct: pct, note: note || null }); }}>
          <label className="flex flex-col gap-1 font-medium text-ink">Progress: {pct}%<input type="range" min={0} max={100} step={5} value={pct} onChange={(e) => setPct(Number(e.target.value))} className="h-8 accent-brand" /></label>
          <input aria-label="What is done so far?" maxLength={2000} placeholder="What is done so far? (optional)" value={note} onChange={(e) => setNote(e.target.value)} className={fieldClass} />
          <Button type="submit" disabled={busy} className="self-start">Save progress</Button>
        </form>
      ) : null}
      {mode === "help" ? (
        <form className="animate-enter mt-3 flex flex-col gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); void act("support", { note }); }}>
          <label className="flex flex-col gap-1 font-medium text-ink">What do you need, and from whom?<textarea required rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} className={fieldClass} /></label>
          <Button type="submit" disabled={busy} className="self-start">Send to Bimad</Button>
        </form>
      ) : null}
      {mode === "file" ? <div className="mt-3"><Attach day={today} taskId={t.id} onAdded={() => { setMode("view"); onChange(); }} /></div> : null}
      <div className="mt-2 empty:hidden"><ErrorNote message={error} /></div>
    </li>
  );
}

export default function MyPlanPage() {
  const me = useMe();
  const [plan, setPlan] = useState<MyPlan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [who, setWho] = useState<string | null>(null);
  const load = useCallback(() => {
    const id = new URLSearchParams(window.location.search).get("person");
    setWho(id);
    api.get<MyPlan>(`/my-plan${id ? `?user_id=${id}` : ""}`).then(setPlan).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  if (!plan || !me) return error ? <ErrorNote message={error} /> : <Loading />;
  const own = !who || who === me.id;

  const soon = new Date(`${plan.today}T12:00:00Z`);
  soon.setUTCDate(soon.getUTCDate() + 6);
  const week = soon.toISOString().slice(0, 10);
  const open = plan.tasks.filter((t) => !["done", "verified"].includes(t.state)).sort(byUrgency);
  // Urgent work is always on top, also when it starts later.
  const now = (t: MyTask) => t.priority === "urgent" || !t.starts_on || t.starts_on <= week;
  const groups: [string, string, MyTask[]][] = [
    ["Now", "Nothing to do right now.", open.filter(now)],
    ["Coming up", "", open.filter((t) => !now(t))],
    ["Finished", "", plan.tasks.filter((t) => ["done", "verified"].includes(t.state)).reverse()],
  ];
  return (
    <>
      <PageTitle eyebrow="My day" sub="Your approved work, the most urgent first.">{own ? "My Plan" : `Plan of ${plan.name}`}</PageTitle>
      <div className="flex flex-col gap-5">
        {own && me.role !== "founder" ? <Urgent plan={plan} onSent={setPlan} /> : null}
        {plan.reports.length ? (
          <Card title="What you reported" icon="alert">
            <ul className="flex flex-col gap-2 text-sm">
              {plan.reports.slice(0, 3).map((r) => (
                <li key={r.id} className="flex flex-wrap items-center justify-between gap-2"><span className="min-w-0 flex-1 basis-56 text-ink">{r.what}</span><Badge tone={r.state === "decided" ? "ok" : "warn"}>{r.state === "decided" ? "Bimad decided" : "With Bimad"}</Badge></li>
              ))}
            </ul>
          </Card>
        ) : null}
        <ErrorNote message={error} />
        {groups.map(([name, none, tasks]) => tasks.length || none ? (
          <section key={name} aria-label={name}>
            <h2 className="mb-2.5 font-display text-lg font-semibold text-ink">{name}{tasks.length ? <span className="ml-2 text-sm font-normal text-muted">{tasks.length}</span> : null}</h2>
            {tasks.length ? <ul className="flex flex-col gap-3">{tasks.map((t) => <TaskCard key={`${t.id}${t.progress_pct}`} t={t} today={plan.today} own={own} onChange={load} />)}</ul> : <Empty>{none}</Empty>}
          </section>
        ) : null)}
      </div>
    </>
  );
}
