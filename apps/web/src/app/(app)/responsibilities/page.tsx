"use client";

import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Card, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";

type Hat = { id: string; key: string; name: string; owner_id: string | null; owner_name: string | null; backup_id: string | null; backup_name: string | null; weight: "primary" | "secondary" | null };
type User = { id: string; full_name: string; status: string; role: string };

const field = fieldClass;

function QuestionsEditor({ initial, onSave, label }: { initial: string[]; onSave: (q: string[]) => Promise<void>; label: string }) {
  const [qs, setQs] = useState<string[]>([...initial, "", "", ""].slice(0, 3));
  return (
    <form className="flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); void onSave(qs.filter((q) => q.trim())); }}>
      <p className="text-xs text-muted">Check-in questions for this area (1 to 3). Imperium rotates them through the week.</p>
      {qs.map((q, i) => (
        <input key={i} aria-label={`Question ${i + 1}`} value={q} required={i === 0} minLength={5} maxLength={300} placeholder={`Question ${i + 1}${i ? " (optional)" : ""}`}
          onChange={(e) => setQs(qs.map((x, j) => (j === i ? e.target.value : x)))} className={field} />
      ))}
      <Button type="submit" variant="plain">{label}</Button>
    </form>
  );
}

function AreaTools({ h, onChange, onError }: { h: Hat; onChange: () => void; onError: (m: string) => void }) {
  const [open, setOpen] = useState(false);
  const [qs, setQs] = useState<string[] | null>(null);
  async function toggle() {
    if (!open && qs === null) setQs(await api.get<string[]>(`/hats/${h.id}/questions`).catch(() => []));
    setOpen(!open);
  }
  async function archive() {
    try {
      await api.patch(`/hats/${h.id}`, { archived: true });
      onChange();
    } catch (e) {
      onError((e as Error).message);
    }
  }
  return (
    <div className="sm:col-span-4">
      <button onClick={toggle} className="text-xs text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">{open ? "Close" : "Questions and settings"}</button>
      {open && qs ? (
        <div className="mt-2 flex flex-col gap-3 rounded-md bg-canvas p-3">
          <QuestionsEditor initial={qs} label="Save questions" onSave={async (q) => {
            try { setQs(await api.put<string[]>(`/hats/${h.id}/questions`, { questions: q })); setOpen(false); } catch (e) { onError((e as Error).message); }
          }} />
          <button onClick={archive} className="self-start text-xs text-risk underline">Remove this area</button>
        </div>
      ) : null}
    </div>
  );
}

function NewArea({ onCreated, onError }: { onCreated: () => void; onError: (m: string) => void }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  if (!open) return <Button variant="plain" onClick={() => setOpen(true)}>Add an area</Button>;
  return (
    <Card title="New area">
      <div className="flex flex-col gap-3">
        <input aria-label="Name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Name, e.g. Digital marketing" minLength={3} maxLength={80} className={field} />
        <QuestionsEditor initial={[]} label="Create area" onSave={async (questions) => {
          try {
            await api.post("/hats", { name, questions });
            setName("");
            setOpen(false);
            onCreated();
          } catch (e) {
            onError((e as Error).message);
          }
        }} />
      </div>
    </Card>
  );
}

export default function Responsibilities() {
  const [hats, setHats] = useState<Hat[]>([]);
  const [people, setPeople] = useState<User[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  const load = useCallback(() => {
    api.get<Hat[]>("/hats").then(setHats).catch((e: Error) => setError(e.message));
    api.get<User[]>("/users").then((u) => setPeople(u.filter((x) => x.status === "active"))).catch(() => null);
  }, []);
  useEffect(load, [load]);

  async function save(h: Hat, owner: string, backup: string, weight: string = h.weight ?? "primary") {
    setError(null);
    setSaved(null);
    if (!owner) return;
    try {
      await api.put(`/hats/${h.id}/assignment`, { owner_id: owner, backup_id: backup || null, weight });
      setSaved(h.name);
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const select = "rounded-md border border-line bg-surface px-2 py-1 text-sm";
  return (
    <>
      <PageTitle sub="One owner and one backup for each area. The backup answers its questions when the owner is away. Mark each area primary or secondary for its owner.">
        Responsibility areas
      </PageTitle>
      <ErrorNote message={error} />
      {saved ? <p className="mb-3 text-sm text-ok">Saved: {saved}</p> : null}
      <div className="mb-4"><NewArea onCreated={load} onError={setError} /></div>
      <Card title={`${hats.filter((h) => h.owner_id).length} of ${hats.length} assigned`}>
        <ul className="divide-y divide-line">
          {hats.map((h) => (
            <li key={h.id} className="grid gap-2 py-3 sm:grid-cols-[1fr_10rem_10rem_8rem] sm:items-center">
              <span className="font-medium">{h.name}</span>
              <label className="flex flex-col text-xs text-muted">
                Owner
                <select className={select} value={h.owner_id ?? ""} onChange={(e) => save(h, e.target.value, h.backup_id ?? "")}>
                  <option value="">Choose…</option>
                  {people.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
                </select>
              </label>
              <label className="flex flex-col text-xs text-muted">
                Backup
                <select className={select} value={h.backup_id ?? ""} disabled={!h.owner_id}
                  onChange={(e) => save(h, h.owner_id ?? "", e.target.value)}>
                  <option value="">None</option>
                  {people.filter((p) => p.id !== h.owner_id).map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
                </select>
              </label>
              <label className="flex flex-col text-xs text-muted">
                For the owner
                <select className={select} value={h.weight ?? "primary"} disabled={!h.owner_id}
                  onChange={(e) => save(h, h.owner_id ?? "", h.backup_id ?? "", e.target.value)}>
                  <option value="primary">Primary</option>
                  <option value="secondary">Secondary</option>
                </select>
              </label>
              <AreaTools h={h} onChange={load} onError={setError} />
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}
