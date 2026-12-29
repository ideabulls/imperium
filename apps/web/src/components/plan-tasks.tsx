"use client";

import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Icon } from "@/components/icons";
import { ProposalReview } from "@/components/task-proposal";
import { AiTag, Badge, Card, Empty, Loading, Tabs } from "@/components/ui";
import { api } from "@/lib/api";
import type { Proposal, ProposalRow } from "@/lib/plan-tasks";
import { periodMonths, type Member } from "@/lib/plans";
import { fmtDay, fmtTime } from "@/lib/tasks";

const QUARTERS = ["Q1", "Q2", "Q3", "Q4"] as const;
type Quarter = (typeof QUARTERS)[number];

// Opens one proposal and looks again every few seconds while Imperium writes.
function useProposal() {
  const [p, setP] = useState<Proposal | null>(null);
  const [error, setError] = useState<string | null>(null);
  const open = useCallback((id: string | null) => {
    if (!id) { setP(null); return Promise.resolve(); }
    return api.get<Proposal>(`/plan-tasks/${id}`).then((x) => { setP(x); setError(null); }).catch((e: Error) => setError(e.message));
  }, []);
  const working = !!p && (p.writing || p.status === "writing");
  const id = p?.id;
  useEffect(() => {
    if (!working || !id) return;
    const t = setInterval(() => void open(id), 4000);
    return () => clearInterval(t);
  }, [working, id, open]);
  return { p, setP, open, working, error, setError };
}

function Stopped({ p, onGo }: { p: Proposal; onGo: () => void }) {
  const [error, setError] = useState<string | null>(null);
  return (
    <Card title="Imperium stopped before it was finished" icon="alert" tone="risk">
      <p className="mb-3 text-sm text-ink">{p.error ?? "Writing was interrupted."}{p.still_to_write.length ? ` Still to write: ${p.still_to_write.join(", ")}.` : ""}</p>
      <div className="flex gap-2">
        <Button variant="ai" onClick={() => api.post(`/plan-tasks/${p.id}/continue`).then(onGo).catch((e: Error) => setError(e.message))}><Icon name="sparkle" size={16} />Continue</Button>
        {p.kind === "realign" ? <Button variant="plain" onClick={() => api.post(`/plan-tasks/${p.id}/close`).then(onGo).catch((e: Error) => setError(e.message))}>Close</Button> : null}
      </div>
      <div className="mt-2"><ErrorNote message={error} /></div>
    </Card>
  );
}

function Write({ period, team, again, onStarted }: { period: string; team: Member[]; again: boolean; onStarted: (id: string) => void }) {
  const staff = team.filter((m) => m.status === "active");
  const [open, setOpen] = useState(!again);
  const [out, setOut] = useState<Set<string>>(new Set());
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!open) return <Button variant="ai" className="self-start" onClick={() => setOpen(true)}><Icon name="sparkle" size={16} />Write new tasks for {period.slice(5)}</Button>;
  return (
    <Card title={`Write the tasks for ${period.slice(5)} ${period.slice(0, 4)}`} icon="sparkle" tone="ai">
      <form className="flex flex-col gap-3 text-sm" onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true); setError(null);
        try {
          onStarted((await api.post<{ id: string }>("/plan-tasks/quarter", { period, instructions: text || null, person_ids: staff.filter((m) => !out.has(m.user_id)).map((m) => m.user_id) })).id);
          setOpen(false);
        } catch (err) { setError((err as Error).message); }
        setBusy(false);
      }}>
        <p className="text-muted">Imperium reads your approved plan and writes tasks for one person after another. Staff see nothing until you approve.{again ? " Tasks you have not decided yet are replaced; approved ones stay." : ""}</p>
        <fieldset>
          <legend className="mb-1.5 font-medium text-ink">For whom</legend>
          <div className="flex flex-wrap gap-x-5 gap-y-2">
            {staff.map((m) => (
              <label key={m.user_id} className="inline-flex min-h-8 items-center gap-2 text-ink">
                <input type="checkbox" className="h-4 w-4 accent-brand" checked={!out.has(m.user_id)} onChange={() => { const n = new Set(out); if (!n.delete(m.user_id)) n.add(m.user_id); setOut(n); }} />{m.name}
              </label>
            ))}
          </div>
        </fieldset>
        <label className="flex flex-col gap-1 font-medium text-ink">Your instructions (optional)
          <textarea rows={2} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)} className={fieldClass} />
        </label>
        <ErrorNote message={error} />
        <div className="flex gap-2">
          <Button type="submit" variant="ai" disabled={busy || out.size === staff.length}><Icon name="sparkle" size={16} />{busy ? "Starting…" : "Write the tasks"}</Button>
          {again ? <Button type="button" variant="plain" onClick={() => setOpen(false)}>Cancel</Button> : null}
        </div>
      </form>
    </Card>
  );
}

// The tasks of a quarter, written from the approved plan.
export function PlanTasks({ year, team, first }: { year: number; team: Member[]; first: Proposal | null }) {
  const now = new Date();
  const thisQuarter = year === now.getFullYear() ? QUARTERS[Math.floor(now.getMonth() / 3)] : "Q1";
  const [quarter, setQuarter] = useState<Quarter>((first?.period?.slice(5) as Quarter) ?? thisQuarter);
  const [rows, setRows] = useState<ProposalRow[] | null>(null);
  const { p, setP, open, working, error, setError } = useProposal();
  const period = `${year}-${quarter}`;
  const wanted = first?.period === period ? first.id : null;

  const load = useCallback(async (id?: string) => {
    try {
      const r = await api.get<ProposalRow[]>(`/plan-tasks?kind=quarter&period=${period}`);
      setRows(r);
      await open(id ?? wanted ?? r[0]?.id ?? null);
    } catch (e) { setError((e as Error).message); }
  }, [period, wanted, open, setError]);
  useEffect(() => { setRows(null); setP(null); void load(); }, [load, setP]);

  const stuck = p && !p.writing && ["failed", "writing"].includes(p.status);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Tabs label="Quarter" value={quarter} onChange={setQuarter} items={QUARTERS.map((q) => [q, q])} />
        <span className="text-sm text-muted">{periodMonths(period)}</span>
      </div>
      <ErrorNote message={error} />
      {!rows ? (error ? null : <Loading />) : (
        <>
          {p && working && !stuck ? (
            <Card title={p.status === "writing" ? "Imperium is writing the tasks" : "Imperium is rewriting"} icon="sparkle" tone="ai">
              <p role="status" className="flex flex-wrap items-center gap-2 text-sm text-ink"><AiTag status="Working" running />{p.still_to_write.length ? `Still to write: ${p.still_to_write.join(", ")}.` : ""} You can leave this page; you get a notification when it is ready.</p>
            </Card>
          ) : null}
          {p && stuck ? <Stopped p={p} onGo={() => void open(p.id)} /> : null}
          {!working || stuck ? <Write key={`${period}${rows.length}`} period={period} team={team} again={rows.length > 0} onStarted={(id) => void load(id)} /> : null}
          {rows.length > 1 ? (
            <label className="flex flex-wrap items-center gap-2 text-sm text-muted">Showing
              <select value={p?.id ?? ""} onChange={(e) => void open(e.target.value)} className={fieldClass}>
                {rows.map((r) => <option key={r.id} value={r.id}>{fmtTime(r.created_at)}: {r.waiting_for_you ? `${r.waiting_for_you} waiting` : `${r.approved} approved`}</option>)}
              </select>
            </label>
          ) : null}
          {p ? <ProposalReview proposal={p} team={team} onChange={setP} onReload={() => void open(p.id)} /> : null}
        </>
      )}
    </div>
  );
}

const STATE: Record<string, [string, "ai" | "risk" | "warn" | "neutral"]> = {
  writing: ["Being worked out", "ai"], failed: ["Stopped", "risk"], pending: ["Waiting for you", "warn"], closed: ["Decided", "neutral"],
};

// Something urgent came up: Imperium proposes how to move the open tasks around it.
export function PlanUrgent({ team, first }: { team: Member[]; first: Proposal | null }) {
  const [rows, setRows] = useState<ProposalRow[] | null>(null);
  const [what, setWhat] = useState("");
  const [about, setAbout] = useState("");
  const [on, setOn] = useState("");
  const [busy, setBusy] = useState(false);
  const { p, setP, open, working, error, setError } = useProposal();
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
  const wanted = first?.id;

  const load = useCallback(async (id?: string) => {
    try {
      const r = await api.get<ProposalRow[]>("/plan-tasks?kind=realign");
      setRows(r);
      const next = id ?? r.find((x) => x.id === wanted)?.id ?? r.find((x) => x.status !== "closed")?.id;
      if (next) await open(next);
    } catch (e) { setError((e as Error).message); }
  }, [wanted, open, setError]);
  useEffect(() => { void load(); }, [load]);
  // Keep the list in step with the one that is open.
  const state = p?.status;
  useEffect(() => {
    if (state) api.get<ProposalRow[]>("/plan-tasks?kind=realign").then(setRows).catch(() => null);
  }, [state, p?.id]);

  const stuck = p && !p.writing && ["failed", "writing"].includes(p.status);
  return (
    <div className="flex flex-col gap-4">
      {/* What waits for a decision comes before the form. */}
      <div className={p && p.status !== "closed" ? "order-1" : ""}>
      <Card title="Something urgent came up" icon="alert" tone="brand">
        <form className="flex flex-col gap-3 text-sm" onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true); setError(null);
          try {
            const r = await api.post<{ id: string }>("/plan-tasks/realign", { what, about_id: about || null, happens_on: on || null });
            setWhat(""); setAbout(""); setOn("");
            await load(r.id);
          } catch (err) { setError((err as Error).message); }
          setBusy(false);
        }}>
          <label className="flex flex-col gap-1 font-medium text-ink">What happened?
            <textarea required minLength={5} maxLength={2000} rows={2} value={what} onChange={(e) => setWhat(e.target.value)} className={fieldClass} placeholder="For example: a large prospect wants to meet on Thursday morning." />
          </label>
          <div className="flex flex-wrap items-end gap-3">
            <label className="flex min-w-44 flex-col gap-1 font-medium text-ink">Who is concerned?
              <select value={about} onChange={(e) => setAbout(e.target.value)} className={fieldClass}>
                <option value="">Imperium decides</option>
                {team.filter((m) => m.status === "active").map((m) => <option key={m.user_id} value={m.user_id}>{m.name}</option>)}
              </select>
            </label>
            <label className="flex flex-col gap-1 font-medium text-ink">When? (optional)<input type="date" min={today} value={on} onChange={(e) => setOn(e.target.value)} className={fieldClass} /></label>
            <Button type="submit" variant="ai" disabled={busy}><Icon name="sparkle" size={16} />{busy ? "Starting…" : "Realign the tasks"}</Button>
          </div>
          <p className="text-muted">Imperium looks at everyone&apos;s open tasks and proposes what comes first and what moves. Nothing changes until you approve. Staff can report something urgent from their own plan.</p>
        </form>
      </Card>
      </div>
      <ErrorNote message={error} />
      {p ? (
        <Card title={p.about_name ? `Urgent for ${p.about_name}` : "Urgent change"} icon="sparkle" tone="ai" action={<Badge tone={STATE[p.status][1]}>{STATE[p.status][0]}</Badge>}>
          <p className="text-sm text-ink">“{p.request}”</p>
          <p className="mt-1 text-xs text-muted">Reported by {p.created_by_name}, {fmtTime(p.created_at)}{p.happens_on ? `, for ${fmtDay(p.happens_on)}` : ""}</p>
          {working && !stuck ? <p role="status" className="mt-3 text-sm"><AiTag status="Working out what to move" running /></p> : null}
          {p.summary ? <div className="mt-3 rounded-xl border border-ai/20 bg-ai/[0.04] px-3 py-2.5 text-sm leading-relaxed text-ink"><p className="mb-1"><AiTag status="proposal" /></p>{p.summary}</div> : null}
        </Card>
      ) : null}
      {p && stuck ? <Stopped p={p} onGo={() => void open(p.id)} /> : null}
      {p ? <ProposalReview proposal={p} team={team} onChange={setP} onReload={() => void open(p.id)} /> : null}
      <div className="order-2">
      <Card title="Earlier and open" icon="notebook">
        {!rows ? <Loading rows={2} /> : rows.length ? (
          <ul className="divide-y divide-line/60 text-sm">
            {rows.map((r) => (
              <li key={r.id}>
                <button type="button" onClick={() => void open(r.id)} aria-current={r.id === p?.id} className="flex w-full flex-wrap items-center justify-between gap-2 py-2.5 text-left hover:text-brand">
                  <span className="min-w-0 flex-1 basis-60 truncate text-ink">{r.about_name ? <b className="font-semibold">{r.about_name}: </b> : null}{r.request}</span>
                  <span className="flex items-center gap-2 text-xs text-muted">{fmtTime(r.created_at)}<Badge tone={STATE[r.status][1]}>{STATE[r.status][0]}</Badge></span>
                </button>
              </li>
            ))}
          </ul>
        ) : <Empty>Nothing urgent has been reported.</Empty>}
      </Card>
      </div>
    </div>
  );
}
