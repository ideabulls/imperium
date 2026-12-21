"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Card, Empty, PageTitle, Tabs, Loading } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDay, STATE_LABEL } from "@/lib/tasks";

type Decision = { id: string; title: string; decision: string; reason: string | null; decided_on: string; status: string; meeting_id: string | null; meeting_title: string | null; revisit_on: string | null; created_by_name: string | null; reversed_reason: string | null };
type Action = { task_id: string; number: number; title: string; owner_name: string | null; state: string; due_on: string | null };
type Meeting = { id: string; title: string; held_on: string; kind: string; counterpart: string | null; attendees: string[]; summary: string | null; created_by_name: string | null; decisions: Decision[]; actions: Action[] };
type Person = { id: string; full_name: string; role: string };
type Objective = { id: string; title: string };

const field = fieldClass;
const KIND: Record<string, string> = { internal: "Internal", client: "Client", vendor: "Vendor", government: "Government", other: "Other" };
const DSTATUS: Record<string, [string, string]> = {
  active: ["In force", "text-ok"],
  proposed: ["Waiting for Bimad", "text-warn"],
  reversed: ["Reversed", "text-risk"],
  rejected: ["Not confirmed", "text-muted"],
};

function DecisionItem({ d, founder, onChange }: { d: Decision; founder: boolean; onChange: () => void }) {
  const [reversing, setReversing] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [label, tone] = DSTATUS[d.status] ?? [d.status, ""];
  async function act(a: string, body?: object) {
    try { await api.post(`/decisions/${d.id}/${a}`, body); onChange(); } catch (e) { setError((e as Error).message); }
  }
  return (
    <li className="py-3 text-sm">
      <p className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-medium">{d.title}</span>
        <span className={`text-xs font-semibold ${tone}`}>{label}</span>
      </p>
      <p>{d.decision}</p>
      {d.reason ? <p className="text-muted">Why: {d.reason}</p> : null}
      <p className="text-xs text-muted">
        {fmtDay(d.decided_on)}{d.created_by_name ? ` · by ${d.created_by_name}` : ""}{d.meeting_title ? ` · from “${d.meeting_title}”` : ""}{d.revisit_on ? ` · revisit ${fmtDay(d.revisit_on)}` : ""}
      </p>
      {d.reversed_reason ? <p className="text-xs text-risk">Reversed: {d.reversed_reason}</p> : null}
      <ErrorNote message={error} />
      {founder && d.status === "proposed" ? (
        <div className="mt-2 flex gap-2">
          <Button variant="plain" onClick={() => act("confirm")}>Confirm</Button>
          <Button variant="plain" onClick={() => act("reject")}>Don&apos;t confirm</Button>
        </div>
      ) : null}
      {founder && d.status === "active" ? (
        reversing ? (
          <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); act("reverse", { reason }); }}>
            <input aria-label="Why it is reversed" required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why it is reversed" className={`${field} flex-1`} />
            <Button type="submit" variant="plain">Reverse</Button>
          </form>
        ) : <button onClick={() => setReversing(true)} className="mt-1 text-xs text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">Reverse this decision</button>
      ) : null}
    </li>
  );
}

function MeetingCard({ m, founder, onChange }: { m: Meeting; founder: boolean; onChange: () => void }) {
  return (
    <Card title={m.title}>
      <p className="mb-2 text-xs text-muted">
        {fmtDay(m.held_on)} · {KIND[m.kind] ?? m.kind}{m.counterpart ? ` with ${m.counterpart}` : ""} · {m.attendees.join(", ")}
      </p>
      {m.summary ? <p className="mb-2 whitespace-pre-line text-sm">{m.summary}</p> : null}
      {m.decisions.length ? (
        <>
          <h3 className="mt-2 text-xs font-semibold uppercase text-muted">Decisions</h3>
          <ul className="divide-y divide-line">{m.decisions.map((d) => <DecisionItem key={d.id} d={d} founder={founder} onChange={onChange} />)}</ul>
        </>
      ) : null}
      {m.actions.length ? (
        <>
          <h3 className="mt-2 text-xs font-semibold uppercase text-muted">Actions</h3>
          <ul className="divide-y divide-line text-sm">
            {m.actions.map((a) => (
              <li key={a.task_id} className="flex flex-wrap justify-between gap-2 py-2">
                <Link href={`/tasks/${a.task_id}`} className="underline">#{a.number} {a.title}</Link>
                <span className="text-xs text-muted">{a.owner_name ?? "no owner"} · {a.due_on ? `due ${fmtDay(a.due_on)} · ` : ""}{STATE_LABEL[a.state] ?? a.state}</span>
              </li>
            ))}
          </ul>
          {founder && m.actions.some((a) => a.state === "suggested") ? (
            <p className="mt-1 text-xs text-muted">Suggested actions become real tasks when you approve them on the task page.</p>
          ) : null}
        </>
      ) : null}
    </Card>
  );
}

type Line = { title: string; owner_id: string; due_on: string };
type DLine = { title: string; decision: string; reason: string };

function CloseMeeting({ onSaved, onCancel }: { onSaved: () => void; onCancel: () => void }) {
  const me = useMe();
  const [people, setPeople] = useState<Person[]>([]);
  const [objectives, setObjectives] = useState<Objective[]>([]);
  const [attendees, setAttendees] = useState<string[]>([]);
  const [actions, setActions] = useState<Line[]>([{ title: "", owner_id: "", due_on: "" }]);
  const [decisions, setDecisions] = useState<DLine[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.get<Person[]>("/users/directory").then((p) => setPeople(p.filter((x) => x.id !== me?.id))).catch(() => null);
    api.get<Objective[]>("/objectives").then(setObjectives).catch(() => null);
  }, [me?.id]);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const s = (k: string) => String(f.get(k) ?? "").trim() || null;
    setBusy(true);
    setError(null);
    try {
      await api.post("/meetings", {
        title: s("title"), held_on: s("held_on"), kind: s("kind") ?? "internal", counterpart: s("counterpart"),
        summary: s("summary"), objective_id: s("objective_id"), attendee_ids: attendees,
        actions: actions.filter((a) => a.title.trim()).map((a) => ({ title: a.title.trim(), owner_id: a.owner_id || null, due_on: a.due_on || null })),
        decisions: decisions.filter((d) => d.title.trim() && d.decision.trim()).map((d) => ({ title: d.title.trim(), decision: d.decision.trim(), reason: d.reason.trim() || null })),
      });
      onSaved();
    } catch (err) { setError((err as Error).message); }
    setBusy(false);
  }

  return (
    <Card title="Close a meeting (about 3 minutes)">
      <form onSubmit={submit} className="flex flex-col gap-3">
        <ErrorNote message={error} />
        <input aria-label="What was the meeting?" name="title" required minLength={3} maxLength={200} placeholder="What was the meeting? e.g. Client visit: Lagos State ICT" className={field} />
        <div className="grid gap-3 sm:grid-cols-3">
          <input type="date" name="held_on" className={field} aria-label="Date (today if empty)" />
          <select aria-label="Meeting type" name="kind" defaultValue="internal" className={field}>
            {Object.entries(KIND).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <input aria-label="With whom" name="counterpart" maxLength={200} placeholder="With whom (company or person)" className={field} />
        </div>
        <fieldset className="text-sm">
          <legend className="mb-1 font-medium">Who else was there</legend>
          <div className="flex flex-wrap gap-3">
            {people.map((p) => (
              <label key={p.id} className="flex items-center gap-1">
                <input type="checkbox" checked={attendees.includes(p.id)} onChange={(e) => setAttendees((a) => (e.target.checked ? [...a, p.id] : a.filter((x) => x !== p.id)))} />
                {p.full_name}
              </label>
            ))}
          </div>
        </fieldset>
        <textarea aria-label="What happened, in a few lines" name="summary" rows={3} maxLength={4000} placeholder="What happened, in a few lines" className={field} />
        <select aria-label="Objective" name="objective_id" defaultValue="" className={field}>
          <option value="">Serves objective: none</option>
          {objectives.map((o) => <option key={o.id} value={o.id}>{o.title}</option>)}
        </select>

        <div className="text-sm">
          <p className="mb-1 font-medium">Actions agreed</p>
          <p className="mb-2 text-xs text-muted">Each action becomes a suggested task. It starts once Bimad approves it.</p>
          {actions.map((a, i) => (
            <div key={i} className="mb-2 grid gap-2 sm:grid-cols-[1fr_10rem_9rem]">
              <input aria-label="What needs doing" value={a.title} onChange={(e) => setActions((x) => x.map((y, j) => (j === i ? { ...y, title: e.target.value } : y)))} placeholder="What needs doing" className={field} />
              <select aria-label="Action owner" value={a.owner_id} onChange={(e) => setActions((x) => x.map((y, j) => (j === i ? { ...y, owner_id: e.target.value } : y)))} className={field}>
                <option value="">Owner</option>
                <option value={me?.id ?? ""}>Me</option>
                {people.filter((p) => p.role !== "founder").map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
              </select>
              <input type="date" aria-label="Action due date" value={a.due_on} onChange={(e) => setActions((x) => x.map((y, j) => (j === i ? { ...y, due_on: e.target.value } : y)))} className={field} />
            </div>
          ))}
          <button type="button" onClick={() => setActions((x) => [...x, { title: "", owner_id: "", due_on: "" }])} className="text-xs text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">Add another action</button>
        </div>

        <div className="text-sm">
          <p className="mb-1 font-medium">Decisions made</p>
          {me?.role !== "founder" ? <p className="mb-2 text-xs text-muted">Decisions go to Bimad to confirm before they count.</p> : null}
          {decisions.map((d, i) => (
            <div key={i} className="mb-2 flex flex-col gap-2 rounded-md border border-line p-2">
              <input aria-label="Short name" value={d.title} onChange={(e) => setDecisions((x) => x.map((y, j) => (j === i ? { ...y, title: e.target.value } : y)))} placeholder="Short name, e.g. Offer a 2-week pilot" className={field} />
              <input aria-label="What was decided" value={d.decision} onChange={(e) => setDecisions((x) => x.map((y, j) => (j === i ? { ...y, decision: e.target.value } : y)))} placeholder="What was decided" className={field} />
              <input aria-label="Why" value={d.reason} onChange={(e) => setDecisions((x) => x.map((y, j) => (j === i ? { ...y, reason: e.target.value } : y)))} placeholder="Why (optional)" className={field} />
            </div>
          ))}
          <button type="button" onClick={() => setDecisions((x) => [...x, { title: "", decision: "", reason: "" }])} className="text-xs text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">Add a decision</button>
        </div>

        <div className="flex gap-2">
          <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save meeting"}</Button>
          <Button type="button" variant="plain" onClick={onCancel}>Cancel</Button>
        </div>
      </form>
    </Card>
  );
}

function DecisionLog({ founder }: { founder: boolean }) {
  const [status, setStatus] = useState("active");
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<Decision[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const load = useCallback(() => {
    const p = new URLSearchParams({ status });
    if (q.trim()) p.set("q", q.trim());
    api.get<Decision[]>(`/decisions?${p}`).then(setRows).catch((e: Error) => setError(e.message));
  }, [status, q]);
  useEffect(load, [load]);
  return (
    <>
      <div className="mb-3 flex flex-wrap gap-2">
        <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)} className={field}>
          <option value="active">In force</option>
          <option value="proposed">Waiting for Bimad</option>
          <option value="all">All</option>
        </select>
        <input aria-label="Search decisions" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search decisions" className={`${field} flex-1`} />
        {founder && !adding ? <Button variant="plain" onClick={() => setAdding(true)}>Log a decision</Button> : null}
      </div>
      {adding ? (
        <div className="mb-3">
          <Card title="Log a decision">
            <form className="flex flex-col gap-2" onSubmit={async (e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              try {
                await api.post("/decisions", {
                  title: f.get("title"), decision: f.get("decision"),
                  reason: String(f.get("reason") ?? "").trim() || null, revisit_on: f.get("revisit_on") || null,
                });
                setAdding(false);
                load();
              } catch (err) { setError((err as Error).message); }
            }}>
              <input aria-label="Short name" name="title" required minLength={3} placeholder="Short name" className={field} />
              <textarea aria-label="What was decided" name="decision" required minLength={3} rows={2} placeholder="What was decided" className={field} />
              <input aria-label="Why" name="reason" placeholder="Why (optional)" className={field} />
              <label className="flex items-center gap-2 text-sm text-muted">Revisit on <input type="date" name="revisit_on" className={field} /></label>
              <div className="flex gap-2"><Button type="submit">Save</Button><Button type="button" variant="plain" onClick={() => setAdding(false)}>Cancel</Button></div>
            </form>
          </Card>
        </div>
      ) : null}
      <ErrorNote message={error} />
      {!rows ? <Loading /> : rows.length === 0 ? <Empty>No decisions here yet.</Empty> : (
        <Card title="Decision Log">
          <ul className="divide-y divide-line">{rows.map((d) => <DecisionItem key={d.id} d={d} founder={founder} onChange={load} />)}</ul>
        </Card>
      )}
    </>
  );
}

export default function MeetingsPage() {
  const me = useMe();
  const founder = me?.role === "founder";
  const [tab, setTab] = useState<"meetings" | "decisions">("meetings");
  const [rows, setRows] = useState<Meeting[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [closing, setClosing] = useState(false);
  const load = useCallback(() => {
    api.get<Meeting[]>("/meetings").then(setRows).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  return (
    <>
      <PageTitle sub="Record what was said, decided and agreed, so nothing is lost after a meeting.">Meetings and decisions</PageTitle>
      <div className="mb-4"><Tabs label="Meetings sections" value={tab} onChange={setTab} items={[["meetings", "Meetings"], ["decisions", "Decision Log"]]} /></div>
      {tab === "decisions" ? <DecisionLog founder={founder} /> : (
        <>
          {closing ? (
            <div className="mb-4"><CloseMeeting onSaved={() => { setClosing(false); load(); }} onCancel={() => setClosing(false)} /></div>
          ) : <div className="mb-4"><Button onClick={() => setClosing(true)}>Close a meeting</Button></div>}
          <ErrorNote message={error} />
          {!rows ? <Loading /> : rows.length === 0 ? <Empty>No meetings recorded yet.</Empty> : (
            <div className="flex flex-col gap-4">{rows.map((m) => <MeetingCard key={m.id} m={m} founder={founder} onChange={load} />)}</div>
          )}
        </>
      )}
    </>
  );
}
