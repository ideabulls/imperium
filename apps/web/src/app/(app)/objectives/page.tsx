"use client";

import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Bar, Ring, type Signal } from "@/components/charts";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Card, Empty, PageTitle, Loading } from "@/components/ui";
import { api } from "@/lib/api";

type KR = { id: string; title: string; start_value: number; target_value: number | null; current_value: number | null; unit: string | null; status: string; note: string | null; progress: number | null };
type Objective = { id: string; quarter: string; title: string; description: string | null; owner_id: string | null; owner_name: string | null; status: string; key_results: KR[]; tasks_open: number; tasks_done: number; commitments: number; decisions: number };
type Person = { id: string; full_name: string; role: string };

const field = fieldClass;
const KR_SIGNAL: Record<string, Signal> = { on_track: "ok", at_risk: "warn", off_track: "risk", done: "ok" };
const KR_STATUS: Record<string, [string, string]> = {
  on_track: ["On track", "text-ok"],
  at_risk: ["At risk", "text-warn"],
  off_track: ["Off track", "text-risk"],
  done: ["Done", "text-ok"],
};

function quarterNow() {
  const d = new Date(new Date().toLocaleString("en-US", { timeZone: "Africa/Lagos" }));
  return `${d.getFullYear()}-Q${Math.floor(d.getMonth() / 3) + 1}`;
}

function KRRow({ k, canUpdate, onSaved }: { k: KR; canUpdate: boolean; onSaved: (o: Objective) => void }) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [label, tone] = KR_STATUS[k.status] ?? [k.status, ""];
  return (
    <li className="py-2 text-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-medium">{k.title}</span>
        <span className={`text-xs font-semibold ${tone}`}>{label}</span>
      </div>
      <div className="mt-1 flex items-center gap-2 text-xs text-muted">
        <span className="tabular-nums">
          {k.current_value ?? "—"}{k.target_value !== null ? ` of ${k.target_value}` : ""} {k.unit ?? ""}
        </span>
        {k.progress !== null ? (
          <div className="flex-1"><Bar pct={k.progress} tone={KR_SIGNAL[k.status] ?? "brand"} className="h-2" label={`${k.title}: ${Math.round(k.progress)}%`} /></div>
        ) : null}
      </div>
      {k.note ? <p className="mt-1 text-xs text-muted">{k.note}</p> : null}
      {canUpdate ? (
        open ? (
          <form className="mt-2 flex flex-wrap gap-2" onSubmit={async (e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            const v = String(f.get("current_value") ?? "").trim();
            try {
              onSaved(await api.patch<Objective>(`/objectives/key-results/${k.id}`, {
                current_value: v === "" ? null : Number(v),
                status: f.get("status"),
                note: String(f.get("note") ?? "").trim() || null,
              }));
              setOpen(false);
            } catch (err) { setError((err as Error).message); }
          }}>
            <input aria-label="Value now" name="current_value" type="number" step="any" defaultValue={k.current_value ?? ""} placeholder="Now" className={`${field} w-24`} />
            <select aria-label="Key result status" name="status" defaultValue={k.status} className={field}>
              {Object.entries(KR_STATUS).map(([v, [l]]) => <option key={v} value={v}>{l}</option>)}
            </select>
            <input aria-label="Short note" name="note" defaultValue={k.note ?? ""} placeholder="Short note" maxLength={500} className={`${field} flex-1`} />
            <Button type="submit" variant="plain">Save</Button>
            <ErrorNote message={error} />
          </form>
        ) : <button onClick={() => setOpen(true)} className="mt-1 text-xs font-semibold text-brand hover:underline">Update</button>
      ) : null}
    </li>
  );
}

function ObjectiveCard({ o, founder, meId, onSaved, people }: { o: Objective; founder: boolean; meId: string; onSaved: (o: Objective) => void; people: Person[] }) {
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const canUpdate = founder || o.owner_id === meId;
  const measured = o.key_results.filter((k) => k.progress !== null);
  const avg = measured.length ? measured.reduce((t, k) => t + (k.progress ?? 0), 0) / measured.length : null;
  return (
    <Card title={o.title} icon="flag" tone="brand" action={avg !== null ? <Ring pct={avg} size={44} label={`${o.title}: ${Math.round(avg)}% average progress`}><span className="text-[11px] font-semibold tabular-nums text-ink">{Math.round(avg)}%</span></Ring> : undefined}>
      <p className="mb-2 flex flex-wrap gap-3 text-xs text-muted">
        <span>Owner: {o.owner_name ?? "not set"}</span>
        <span>{o.tasks_open} open tasks · {o.tasks_done} done</span>
        {o.decisions ? <span>{o.decisions} decisions</span> : null}
        {o.status !== "active" ? <span className="font-semibold">{o.status}</span> : null}
      </p>
      {o.description ? <p className="mb-2 text-sm">{o.description}</p> : null}
      {o.key_results.length === 0 ? <Empty>No key results yet.</Empty> : (
        <ul className="divide-y divide-line/60">{o.key_results.map((k) => <KRRow key={k.id} k={k} canUpdate={canUpdate} onSaved={onSaved} />)}</ul>
      )}
      <ErrorNote message={error} />
      {founder ? (
        <div className="mt-3 flex flex-wrap gap-3 text-xs">
          {adding ? (
            <form className="flex w-full flex-wrap gap-2" onSubmit={async (e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              const n = (k: string) => { const v = String(f.get(k) ?? "").trim(); return v === "" ? null : Number(v); };
              try {
                onSaved(await api.post<Objective>(`/objectives/${o.id}/key-results`, {
                  title: f.get("title"), start_value: n("start_value") ?? 0, target_value: n("target_value"),
                  unit: String(f.get("unit") ?? "").trim() || null,
                }));
                setAdding(false);
              } catch (err) { setError((err as Error).message); }
            }}>
              <input aria-label="Key result" name="title" required minLength={3} placeholder="Key result, e.g. Signed contracts" className={`${field} flex-1`} />
              <input aria-label="Start value" name="start_value" type="number" step="any" placeholder="From" className={`${field} w-20`} />
              <input aria-label="Target value" name="target_value" type="number" step="any" placeholder="To" className={`${field} w-20`} />
              <input aria-label="Unit" name="unit" placeholder="Unit" maxLength={20} className={`${field} w-24`} />
              <Button type="submit" variant="plain">Add</Button>
            </form>
          ) : <button onClick={() => setAdding(true)} className="font-semibold text-brand hover:underline">Add key result</button>}
          {editing ? (
            <form className="flex w-full flex-wrap gap-2" onSubmit={async (e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              try {
                onSaved(await api.patch<Objective>(`/objectives/${o.id}`, {
                  title: f.get("title"), owner_id: f.get("owner_id") || null, status: f.get("status"),
                }));
                setEditing(false);
              } catch (err) { setError((err as Error).message); }
            }}>
              <input aria-label="Objective title" name="title" defaultValue={o.title} required minLength={3} className={`${field} flex-1`} />
              <select aria-label="Owner" name="owner_id" defaultValue={o.owner_id ?? ""} className={field}>
                <option value="">No owner</option>
                {people.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
              </select>
              <select aria-label="Objective status" name="status" defaultValue={o.status} className={field}>
                <option value="active">Active</option>
                <option value="done">Done</option>
                <option value="dropped">Dropped</option>
              </select>
              <Button type="submit" variant="plain">Save</Button>
            </form>
          ) : <button onClick={() => setEditing(true)} className="font-semibold text-brand hover:underline">Edit objective</button>}
        </div>
      ) : null}
    </Card>
  );
}

export default function ObjectivesPage() {
  const me = useMe();
  const founder = me?.role === "founder";
  const [quarter, setQuarter] = useState(quarterNow());
  const [rows, setRows] = useState<Objective[] | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.get<Objective[]>(`/objectives?quarter=${quarter}`).then(setRows).catch((e: Error) => setError(e.message));
  }, [quarter]);
  useEffect(load, [load]);
  useEffect(() => {
    if (founder) api.get<Person[]>("/users/directory").then((p) => setPeople(p.filter((x) => x.role !== "founder"))).catch(() => null);
  }, [founder]);

  function replace(o: Objective) {
    setRows((r) => (r ?? []).map((x) => (x.id === o.id ? o : x)));
  }

  return (
    <>
      <PageTitle eyebrow="Executive" sub="What the company is trying to achieve this quarter. Tasks and weekly commitments link to these.">Objectives</PageTitle>
      <div className="mb-4 flex items-center gap-2 text-sm">
        <label className="text-muted" htmlFor="q">Quarter</label>
        <input id="q" value={quarter} onChange={(e) => setQuarter(e.target.value.toUpperCase())} pattern="[0-9]{4}-Q[1-4]" className={`${field} w-28`} />
      </div>
      <ErrorNote message={error} />
      {founder ? <NewObjective quarter={quarter} people={people} onCreated={(o) => setRows((r) => [...(r ?? []), o])} /> : null}
      {!rows ? <Loading /> : rows.length === 0 ? <Empty>No objectives for {quarter} yet.</Empty> : (
        <div className="flex flex-col gap-4">
          {rows.map((o) => <ObjectiveCard key={o.id} o={o} founder={founder} meId={me?.id ?? ""} onSaved={replace} people={people} />)}
        </div>
      )}
    </>
  );
}

function NewObjective({ quarter, people, onCreated }: { quarter: string; people: Person[]; onCreated: (o: Objective) => void }) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!open) return <div className="mb-4"><Button onClick={() => setOpen(true)}>New objective</Button></div>;
  return (
    <div className="mb-4">
      <Card title={`New objective for ${quarter}`}>
        <form className="flex flex-col gap-3" onSubmit={async (e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          try {
            onCreated(await api.post<Objective>("/objectives", {
              title: f.get("title"), description: String(f.get("description") ?? "").trim() || null,
              owner_id: f.get("owner_id") || null, quarter,
            }));
            setOpen(false);
          } catch (err) { setError((err as Error).message); }
        }}>
          <ErrorNote message={error} />
          <input aria-label="Objective title" name="title" required minLength={3} maxLength={200} placeholder="e.g. Win 3 new government clients" className={field} />
          <textarea aria-label="Why it matters" name="description" rows={2} maxLength={2000} placeholder="Why it matters (optional)" className={field} />
          <select aria-label="Owner" name="owner_id" className={field} defaultValue="">
            <option value="">Owner: not set</option>
            {people.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
          </select>
          <p className="text-xs text-muted">Keep to 5 objectives a quarter. Add key results after saving.</p>
          <div className="flex gap-2"><Button type="submit">Save</Button><Button type="button" variant="plain" onClick={() => setOpen(false)}>Cancel</Button></div>
        </form>
      </Card>
    </div>
  );
}
