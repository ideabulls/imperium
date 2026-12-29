"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { FileList } from "@/components/daily-log";
import { DelayAnswer, DelayForm } from "@/components/delay-form";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { TaskForm } from "@/components/task-form";
import { Card, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import type { LogFile } from "@/lib/dailylog";
import { EVENT_LABEL, fmtDay, fmtTime, openProposal, STATE_LABEL, STATE_TONE, type TaskDetail } from "@/lib/tasks";

type Person = { id: string; full_name: string };
type Pending = { action: string; label: string; field: "note" | "proof"; prompt: string; danger?: boolean };

const field = fieldClass;
const HELPED: [string, string][] = [["yes", "Yes, it helped"], ["no", "No"], ["too_early", "Too early to say"]];

export default function TaskPage() {
  const { id } = useParams<{ id: string }>();
  const me = useMe();
  const [t, setT] = useState<TaskDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [text, setText] = useState("");
  const [blocker, setBlocker] = useState("");
  const [people, setPeople] = useState<Person[]>([]);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [delaying, setDelaying] = useState(false);

  const [files, setFiles] = useState<LogFile[]>([]);

  const load = useCallback(() => {
    api.get<LogFile[]>(`/daily-log/task/${id}/files`).then(setFiles).catch(() => null);
    api.get<TaskDetail>(`/tasks/${id}`).then(setT).catch((e: Error) => setError(e.message));
  }, [id]);
  useEffect(load, [load]);
  // The link in an overdue email opens the form at once.
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("answer") === "delay") setDelaying(true);
  }, []);
  useEffect(() => {
    api.get<Person[]>("/users/directory").then(setPeople).catch(() => null);
  }, []);

  if (!t || !me) return <ErrorNote message={error} />;
  const founder = me.role === "founder";
  const owner = t.owner_id === me.id;
  const s = t.state;

  async function run(action: string, extra: Record<string, unknown> = {}) {
    setBusy(true);
    setError(null);
    try {
      setT(await api.post<TaskDetail>(`/tasks/${id}/actions`, { action, ...extra }));
      setPending(null);
      setText("");
      setBlocker("");
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }

  const canExplain = owner && !!t.due_on && ["assigned", "acknowledged", "in_progress", "blocked"].includes(s);
  const proposal = ["assigned", "acknowledged", "in_progress", "blocked"].includes(s) && (owner || founder) ? openProposal(t) : null;

  const quick: { action: string; label: string }[] = [];
  const asks: Pending[] = [];
  if (owner) {
    if (s === "assigned") quick.push({ action: "acknowledge", label: "Acknowledge" });
    if (s === "acknowledged") quick.push({ action: "start", label: "Start" });
    if (s === "blocked") quick.push({ action: "unblock", label: "Unblocked, continue" });
    if (["acknowledged", "in_progress", "blocked"].includes(s))
      asks.push({ action: "done", label: "Mark done", field: "proof", prompt: "What was done, and where is the proof? (link, file name, who confirmed)" });
    if (["acknowledged", "in_progress"].includes(s))
      asks.push({ action: "block", label: "I'm blocked", field: "note", prompt: "What is blocking you?" });
    if (["assigned", "acknowledged"].includes(s))
      asks.push({ action: "push_back", label: "Push back", field: "note", prompt: "Why can't you take this as written? Suggest a change." });
  }
  if (founder) {
    if (s === "done" && !t.from_recommendation) quick.push({ action: "verify", label: "Verify" });
    if (s === "done") asks.push({ action: "reopen", label: "Reopen", field: "note", prompt: "What is missing?" });
    if (s === "blocked") quick.push({ action: "unblock", label: "Mark unblocked" });
    if (!["verified", "cancelled"].includes(s))
      asks.push({ action: "cancel", label: "Cancel task", field: "note", prompt: "Why is it cancelled?", danger: true });
  }
  if (founder || owner || t.blocked_by_user_id === me.id)
    asks.push({ action: "comment", label: "Comment", field: "note", prompt: "Comment" });

  const facts: [string, string][] = [
    ["Owner", t.owner_name ?? "Not assigned"],
    ["Area", t.hat_name ?? "—"],
    ["Objective", t.objective_title ?? "—"],
    ["Due", `${fmtDay(t.due_on)}${t.slip_count ? ` (moved ${t.slip_count}×, first ${fmtDay(t.original_due_on)})` : ""}`],
    ["Priority", t.priority],
  ];
  const planned: [string, string | null][] = [
    ["Serves", t.supports], ["Starts", t.starts_on ? fmtDay(t.starts_on) : null], ["Market", t.country ? `${t.country}, ${t.division}` : null],
    ["Measured by", t.kpi ? `${t.kpi}${t.kpi_target ? `: ${t.kpi_target}` : ""}` : null], ["Needs", t.needs], ["Progress", t.progress_pct ? `${t.progress_pct}%` : null],
  ];
  for (const [k, v] of planned) if (v) facts.push([k, v]);
  if (t.helped) facts.push(["Recommendation helped", HELPED.find(([v]) => v === t.helped)?.[1] ?? t.helped]);
  if (s === "assigned" && t.ack_due_at) facts.push(["Acknowledge by", fmtTime(t.ack_due_at)]);

  return (
    <>
      <PageTitle sub={`Task #${t.number}`}>{t.title}</PageTitle>
      <div className="flex flex-col gap-4">
        <ErrorNote message={error} />
        {t.initiative_id ? (
          <Link href={`/strategy?id=${t.initiative_id}`} className="text-sm text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">Part of strategy S-{t.initiative_number}</Link>
        ) : null}
        {proposal ? <DelayAnswer task={t} event={proposal} founder={founder} onSaved={setT} /> : null}
        {canExplain && delaying && !proposal ? <DelayForm task={t} onSaved={(x) => { setT(x); setDelaying(false); }} onClose={() => setDelaying(false)} /> : null}
        <Card title="Status">
          <p className="mb-3 flex flex-wrap items-center gap-2 text-sm">
            <span className={`rounded px-2 py-0.5 font-medium ${STATE_TONE[s] ?? "bg-brand/10 text-brand"}`}>{STATE_LABEL[s] ?? s}</span>
            {t.overdue ? <span className="font-medium text-risk">Overdue</span> : null}
            {t.ack_overdue ? <span className="font-medium text-risk">Acknowledgement late</span> : null}
          </p>
          {s === "pushed_back" && t.pushback_reason ? <p className="mb-2 text-sm"><span className="font-medium">Pushed back:</span> {t.pushback_reason}{founder ? " Edit the task to re-send it." : ""}</p> : null}
          {s === "blocked" ? <p className="mb-2 text-sm"><span className="font-medium">Blocked:</span> {t.blocked_reason}{t.blocked_by_name ? ` (waiting on ${t.blocked_by_name})` : ""}</p> : null}
          {t.proof ? <p className="mb-2 text-sm"><span className="font-medium">Proof:</span> {t.proof}</p> : null}
          {t.closed_reason ? <p className="mb-2 text-sm"><span className="font-medium">Reason:</span> {t.closed_reason}</p> : null}
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
            {facts.map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-muted">{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
          {t.definition_of_done ? <p className="mt-3 text-sm"><span className="font-medium">Done means:</span> {t.definition_of_done}</p> : null}
          {t.description ? <p className="mt-2 whitespace-pre-line text-sm">{t.description}</p> : null}

          {founder && t.from_recommendation && (s === "done" || (s === "verified" && (!t.helped || t.helped === "too_early"))) ? (
            <div className="mt-4 rounded-xl border border-ai/20 bg-ai/[0.04] p-3">
              <p className="text-sm font-medium text-ink">{s === "done" ? "Verify: did Imperium's recommendation help?" : "Did Imperium's recommendation help in the end?"}</p>
              <p className="mb-2 text-xs text-muted">This judges the recommendation, not the person. Only you see the answer.</p>
              <div className="flex flex-wrap gap-2">
                {HELPED.filter(([v]) => s === "done" || v !== "too_early").map(([v, label]) => (
                  <Button key={v} variant="plain" disabled={busy} onClick={() => run(s === "done" ? "verify" : "rate", { helped: v })}>{label}</Button>
                ))}
              </div>
            </div>
          ) : null}
          {quick.length || asks.length || canExplain ? (
            <div className="mt-4 flex flex-wrap gap-2">
              {quick.map((q) => <Button key={q.action} disabled={busy} onClick={() => run(q.action)}>{q.label}</Button>)}
              {asks.map((a) => (
                <Button key={a.action} variant={a.danger ? "danger" : "plain"} disabled={busy} onClick={() => { setPending(a); setText(""); }}>
                  {a.label}
                </Button>
              ))}
              {canExplain && !delaying && !proposal ? <Button variant="plain" onClick={() => setDelaying(true)}>{t.overdue ? "Explain the delay" : "Ask for a new date"}</Button> : null}
              {founder && !["verified", "cancelled"].includes(s) ? (
                <Button variant="plain" onClick={() => setEditing((x) => !x)}>{editing ? "Close edit" : "Edit"}</Button>
              ) : null}
            </div>
          ) : null}

          {pending ? (
            <form className="mt-3 flex flex-col gap-2" onSubmit={(e) => {
              e.preventDefault();
              const extra: Record<string, unknown> = { [pending.field]: text };
              if (pending.action === "block" && blocker) extra.blocked_by_user_id = blocker;
              void run(pending.action, extra);
            }}>
              <label className="text-sm font-medium" htmlFor="ask">{pending.prompt}</label>
              <textarea id="ask" rows={3} required value={text} onChange={(e) => setText(e.target.value)} className={field} />
              {pending.action === "block" ? (
                <label className="flex flex-col gap-1 text-sm font-medium">
                  Waiting on (optional)
                  <select value={blocker} onChange={(e) => setBlocker(e.target.value)} className={field}>
                    <option value="">Nobody in the company</option>
                    {people.filter((p) => p.id !== me.id).map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
                  </select>
                </label>
              ) : null}
              <div className="flex gap-2">
                <Button type="submit" disabled={busy} variant={pending.danger ? "danger" : "primary"}>{pending.label}</Button>
                <Button type="button" variant="plain" onClick={() => setPending(null)}>Back</Button>
              </div>
            </form>
          ) : null}
        </Card>

        {editing && founder ? (
          <Card title="Edit task">
            <TaskForm task={t} submitLabel={s === "pushed_back" ? "Save and re-send" : "Save changes"} onSaved={() => { setEditing(false); load(); }} />
          </Card>
        ) : null}

        {files.length ? <Card title="Evidence"><FileList files={files} onRemoved={load} /></Card> : null}

        <Card title="History">
          <ol className="flex flex-col gap-2 text-sm">
            {t.events.map((e) => (
              <li key={e.id}>
                <span className="text-xs text-muted">{fmtTime(e.created_at)}</span>
                <p><span className="font-medium">{e.actor_name ?? "Imperium"}</span> {EVENT_LABEL[e.kind] ?? e.kind}{typeof e.data?.progress_pct === "number" ? ` to ${e.data.progress_pct}%` : ""}</p>
                {e.note ? <p className="whitespace-pre-line text-muted">{e.note}</p> : null}
              </li>
            ))}
          </ol>
        </Card>
      </div>
    </>
  );
}
