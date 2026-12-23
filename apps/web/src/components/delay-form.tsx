"use client";

import { useState } from "react";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Card } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDay, type TaskDetail, type TaskEvent } from "@/lib/tasks";

const label = "flex flex-col gap-1 text-sm font-medium";

function firstFreeDay(due: string) {
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
  if (due < today) return today;
  const d = new Date(`${due}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
}

// The owner: why the task is late, and what happens next.
export function DelayForm({ task, onSaved, onClose }: { task: TaskDetail; onSaved: (t: TaskDetail) => void; onClose: () => void }) {
  const [f, setF] = useState({ reason: "", progress: "", revised_due_on: "", assistance: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onSaved(await api.post<TaskDetail>(`/tasks/${task.id}/delay`, { ...f, assistance: f.assistance.trim() || null }));
    } catch (x) {
      setError((x as Error).message);
      setBusy(false);
    }
  }
  return (
    <Card title="Explain the delay" icon="flag" tone="brand">
      <form className="flex flex-col gap-3" onSubmit={save}>
        <p className="text-sm text-muted">Due {fmtDay(task.due_on)}. Bimad sees your answers and decides on the new date.</p>
        <label className={label}>What is the reason?
          <textarea rows={2} required minLength={3} maxLength={1000} value={f.reason} onChange={set("reason")} className={fieldClass} />
        </label>
        <label className={label}>Where does it stand now?
          <textarea rows={2} required minLength={3} maxLength={1000} value={f.progress} onChange={set("progress")} className={fieldClass} />
        </label>
        <label className={label}>New date you can keep
          <input type="date" required min={firstFreeDay(task.due_on ?? "")} value={f.revised_due_on} onChange={set("revised_due_on")} className={fieldClass} />
        </label>
        <label className={label}>What help do you need? (optional)
          <textarea rows={2} maxLength={1000} value={f.assistance} onChange={set("assistance")} className={fieldClass} />
        </label>
        <ErrorNote message={error} />
        <div className="flex gap-2">
          <Button type="submit" disabled={busy}>{busy ? "Sending…" : "Send to Bimad"}</Button>
          <Button type="button" variant="plain" onClick={onClose}>Back</Button>
        </div>
      </form>
    </Card>
  );
}

// What the owner asked for; Bimad accepts the date or says what is expected instead.
export function DelayAnswer({ task, event, founder, onSaved }: { task: TaskDetail; event: TaskEvent; founder: boolean; onSaved: (t: TaskDetail) => void }) {
  const [declining, setDeclining] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const d = event.data ?? {};
  async function decide(accept: boolean) {
    setBusy(true);
    setError(null);
    try {
      onSaved(await api.post<TaskDetail>(`/tasks/${task.id}/delay/decide`, { accept, note: note.trim() || null }));
    } catch (x) {
      setError((x as Error).message);
    }
    setBusy(false);
  }
  const rows: [string, string][] = [
    ["Reason", d.reason ?? ""],
    ["Progress", d.progress ?? ""],
    ["New date asked for", fmtDay(d.revised_due_on ?? null)],
    ["Help needed", d.assistance || "None"],
  ];
  return (
    <Card title={founder ? "New date to decide" : "Waiting for Bimad's decision"} icon="flag" tone={founder ? "brand" : "default"}>
      <dl className="flex flex-col gap-2 text-sm">
        {rows.map(([k, v]) => (
          <div key={k}><dt className="text-xs text-muted">{k}</dt><dd className="whitespace-pre-line">{v}</dd></div>
        ))}
      </dl>
      <ErrorNote message={error} />
      {founder ? (
        declining ? (
          <form className="mt-3 flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); void decide(false); }}>
            <label className={label}>What do you expect instead?
              <textarea rows={2} required maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} className={fieldClass} />
            </label>
            <div className="flex gap-2">
              <Button type="submit" disabled={busy}>Send answer</Button>
              <Button type="button" variant="plain" onClick={() => { setDeclining(false); setNote(""); }}>Back</Button>
            </div>
          </form>
        ) : (
          <div className="mt-3 flex flex-wrap gap-2">
            <Button disabled={busy} onClick={() => decide(true)}>Accept {fmtDay(d.revised_due_on ?? null)}</Button>
            <Button variant="plain" disabled={busy} onClick={() => setDeclining(true)}>Not this date</Button>
          </div>
        )
      ) : null}
    </Card>
  );
}
