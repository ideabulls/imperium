"use client";

import { useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/form";
import { api } from "@/lib/api";
import type { Task } from "@/lib/tasks";

type Person = { id: string; full_name: string; role: string };
type Hat = { id: string; name: string; owner_id: string | null };
type Objective = { id: string; title: string };

const field = "rounded-md border border-line bg-surface px-3 py-2 text-sm";

export function TaskForm({ task, onSaved, submitLabel }: { task?: Task; onSaved: (t: Task) => void; submitLabel: string }) {
  const [people, setPeople] = useState<Person[]>([]);
  const [hats, setHats] = useState<Hat[]>([]);
  const [objectives, setObjectives] = useState<Objective[]>([]);
  const [hatId, setHatId] = useState(task?.hat_id ?? "");
  const [ownerId, setOwnerId] = useState(task?.owner_id ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.get<Person[]>("/users/directory").then((p) => setPeople(p.filter((x) => x.role !== "founder"))).catch(() => null);
    api.get<Hat[]>("/hats").then(setHats).catch(() => null);
    api.get<Objective[]>("/objectives").then(setObjectives).catch(() => null);
  }, []);

  function pickHat(id: string) {
    setHatId(id);
    const owner = hats.find((h) => h.id === id)?.owner_id;
    if (owner && !ownerId) setOwnerId(owner);
  }

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const s = (k: string) => {
      const v = String(f.get(k) ?? "").trim();
      return v === "" ? null : v;
    };
    const body: Record<string, unknown> = {
      title: s("title"),
      description: s("description"),
      definition_of_done: s("definition_of_done"),
      hat_id: hatId || null,
      priority: s("priority") ?? "normal",
      effort_size: s("effort_size"),
      due_on: s("due_on"),
      objective_id: s("objective_id"),
    };
    if (ownerId) body.owner_id = ownerId;
    setBusy(true);
    setError(null);
    try {
      onSaved(task ? await api.patch<Task>(`/tasks/${task.id}`, body) : await api.post<Task>("/tasks", body));
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(false);
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3">
      <ErrorNote message={error} />
      <label className="flex flex-col gap-1 text-sm font-medium">
        What needs doing
        <input name="title" required minLength={3} maxLength={200} defaultValue={task?.title} className={field} />
      </label>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="flex flex-col gap-1 text-sm font-medium">
          Area
          <select value={hatId} onChange={(e) => pickHat(e.target.value)} className={field}>
            <option value="">None</option>
            {hats.map((h) => <option key={h.id} value={h.id}>{h.name}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium">
          Owner
          <select value={ownerId} onChange={(e) => setOwnerId(e.target.value)} className={field}>
            <option value="">Not assigned yet</option>
            {people.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium">
          Due date
          <input type="date" name="due_on" defaultValue={task?.due_on ?? ""} className={field} />
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium">
          Priority
          <select name="priority" defaultValue={task?.priority ?? "normal"} className={field}>
            <option value="low">Low</option>
            <option value="normal">Normal</option>
            <option value="high">High</option>
            <option value="urgent">Urgent</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium">
          Size
          <select name="effort_size" defaultValue={task?.effort_size ?? ""} className={field}>
            <option value="">Not set</option>
            <option value="small">Small (under 2 hours)</option>
            <option value="medium">Medium (about a day)</option>
            <option value="large">Large (several days)</option>
          </select>
        </label>
      </div>
      <label className="flex flex-col gap-1 text-sm font-medium">
        Serves objective
        <select name="objective_id" defaultValue={task?.objective_id ?? ""} className={field}>
          <option value="">None</option>
          {objectives.map((o) => <option key={o.id} value={o.id}>{o.title}</option>)}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-sm font-medium">
        Done means
        <input name="definition_of_done" maxLength={1000} defaultValue={task?.definition_of_done ?? ""} placeholder="e.g. Quote PDF sent and client replied" className={field} />
      </label>
      <label className="flex flex-col gap-1 text-sm font-medium">
        Details
        <textarea name="description" rows={3} maxLength={4000} defaultValue={task?.description ?? ""} className={field} />
      </label>
      <Button type="submit" disabled={busy}>{busy ? "Saving…" : submitLabel}</Button>
    </form>
  );
}
