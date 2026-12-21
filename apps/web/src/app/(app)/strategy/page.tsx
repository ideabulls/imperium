"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote } from "@/components/form";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { CATEGORY, HEALTH, money, STATUS, type Initiative, type InitiativeDetail, type InitiativeMetric } from "@/lib/strategy";
import { fmtDay, STATE_LABEL } from "@/lib/tasks";

type Objective = { id: string; title: string };
const field = "rounded-md border border-line bg-surface px-3 py-2 text-sm";

function Ask({ objectives }: { objectives: Objective[] }) {
  const [mode, setMode] = useState<"none" | "ask" | "idea">("none");
  const [objective, setObjective] = useState("");
  const [category, setCategory] = useState("");
  const [idea, setIdea] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null); setDone(null);
    try {
      const r = mode === "idea"
        ? await api.post<{ message: string }>("/strategy/test-idea", { idea })
        : await api.post<{ message: string }>("/strategy/ask", { objective_id: objective || null, category: category || null });
      setDone(r.message);
      setIdea(""); setMode("none");
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(false);
  }

  return (
    <Card title="Strategic Advisory Panel">
      <p className="mb-2 text-sm text-muted">
        Imperium reviews every Saturday at 08:00 and sends up to 3 proposals to your queue. You can also ask now, or test an idea of your own.
        Nothing reaches staff until you approve it.
      </p>
      {mode === "none" ? (
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => setMode("ask")}>Ask for strategies</Button>
          <Button variant="plain" onClick={() => setMode("idea")}>Test an idea</Button>
          <Link href="/context?kind=strategic_input" className="self-center text-sm text-brand underline">Add strategic input</Link>
        </div>
      ) : (
        <form onSubmit={send} className="flex flex-col gap-2">
          {mode === "ask" ? (
            <div className="flex flex-wrap gap-2">
              <select value={objective} onChange={(e) => setObjective(e.target.value)} className={field} aria-label="Objective">
                <option value="">Any objective</option>
                {objectives.map((o) => <option key={o.id} value={o.id}>{o.title}</option>)}
              </select>
              <select value={category} onChange={(e) => setCategory(e.target.value)} className={field} aria-label="Category">
                <option value="">Any category</option>
                {Object.entries(CATEGORY).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </div>
          ) : (
            <textarea required minLength={10} maxLength={4000} rows={4} value={idea} onChange={(e) => setIdea(e.target.value)} className={field}
              placeholder="Your idea or assumption, e.g. 'We should open an Abuja office this quarter'. Imperium builds it into a strategy or challenges it with evidence." />
          )}
          <div className="flex gap-2">
            <Button type="submit" disabled={busy}>{busy ? "Sending…" : mode === "idea" ? "Test this idea" : "Ask now"}</Button>
            <Button type="button" variant="plain" onClick={() => setMode("none")}>Cancel</Button>
          </div>
        </form>
      )}
      <ErrorNote message={error} />
      {done ? <p className="mt-2 text-sm text-ok">{done}</p> : null}
    </Card>
  );
}

function Pill({ health, status }: { health: string; status: string }) {
  if (status !== "active") return <span className="rounded bg-line px-1.5 py-0.5 text-xs text-muted">{STATUS[status] ?? status}</span>;
  const [label, tone] = HEALTH[health] ?? [health, ""];
  return <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${tone}`}>{label}</span>;
}

function List({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <div>
      <p className="font-medium">{title}</p>
      <ul className="list-disc pl-5">{items.map((x, i) => <li key={i}>{x}</li>)}</ul>
    </div>
  );
}

function MetricRow({ m, canUpdate, onSaved }: { m: InitiativeMetric; canUpdate: boolean; onSaved: () => void }) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const span = (m.target_value ?? 0) - m.start_value;
  const pct = span && m.current_value !== null ? Math.max(0, Math.min(100, ((m.current_value - m.start_value) / span) * 100)) : null;
  return (
    <li>
      <span>{m.title}: {m.current_value ?? m.start_value} of {m.target_value ?? "?"} {m.unit ?? ""}</span>
      {pct !== null ? <div className="mt-1 h-2 overflow-hidden rounded bg-line"><div className="h-full bg-brand" style={{ width: `${pct}%` }} /></div> : null}
      {canUpdate ? (
        open ? (
          <form className="mt-1 flex flex-wrap gap-2" onSubmit={async (e) => {
            e.preventDefault();
            const v = String(new FormData(e.currentTarget).get("value") ?? "").trim();
            try {
              await api.patch(`/objectives/key-results/${m.id}`, { current_value: v === "" ? null : Number(v) });
              setOpen(false);
              onSaved();
            } catch (err) { setError((err as Error).message); }
          }}>
            <input name="value" type="number" step="any" defaultValue={m.current_value ?? ""} placeholder="Value now" className={`${field} w-32`} />
            <Button type="submit" variant="plain">Save</Button>
            <ErrorNote message={error} />
          </form>
        ) : <button onClick={() => setOpen(true)} className="ml-2 text-xs text-brand underline">Update</button>
      ) : null}
    </li>
  );
}

function Detail({ id, founder, meId, onChanged }: { id: string; founder: boolean; meId: string; onChanged: () => void }) {
  const [d, setD] = useState<InitiativeDetail | null>(null);
  const [action, setAction] = useState<"stop" | "succeed" | "fail" | null>(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(() => {
    api.get<InitiativeDetail>(`/strategy/initiatives/${id}`).then(setD).catch((e: Error) => setError(e.message));
  }, [id]);
  useEffect(reload, [reload]);
  async function act(a: string, n?: string) {
    setError(null);
    try {
      setD(await api.post<InitiativeDetail>(`/strategy/initiatives/${id}/status`, { action: a, note: n ?? null }));
      setAction(null); setNote("");
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  if (!d) return <ErrorNote message={error} />;
  const canUpdate = (founder || d.lead_id === meId) && d.status === "active";
  const benefit = money(d.benefit_amount, d.benefit_currency);
  const cost = money(d.cost_amount, d.cost_currency);
  const open = d.status === "active" || d.status === "paused";
  return (
    <div className="mt-2 flex flex-col gap-3 rounded-lg bg-canvas p-3 text-sm">
      <p className="text-xs text-muted">
        {CATEGORY[d.category] ?? d.category} · runs {fmtDay(d.starts_on)} to {fmtDay(d.ends_on)} · next review {fmtDay(d.review_on)}
      </p>
      <p>{d.justification}</p>
      <div className="grid gap-2 sm:grid-cols-2">
        <div>
          <p className="font-medium">Expected benefit</p>
          <p>{benefit ?? "Not estimated"}</p>
          {d.benefit_basis ? <p className="text-xs text-muted">{d.benefit_basis}</p> : null}
        </div>
        <div>
          <p className="font-medium">Cost</p>
          <p>{[cost, d.cost_staff_days ? `${Number(d.cost_staff_days)} staff days` : null].filter(Boolean).join(" + ") || "Not estimated"}</p>
          {d.cost_basis ? <p className="text-xs text-muted">{d.cost_basis}</p> : null}
        </div>
      </div>
      <p><span className="font-medium">Lead:</span> {d.lead_name}{d.contributor_names.length ? ` · with ${d.contributor_names.join(", ")}` : ""}</p>
      <div>
        <p className="font-medium">Success measures</p>
        {d.metrics.length === 0 ? <Empty>None.</Empty> : (
          <ul className="flex flex-col gap-2">
            {d.metrics.map((m) => <MetricRow key={m.id} m={m} canUpdate={canUpdate} onSaved={reload} />)}
          </ul>
        )}
      </div>
      <div>
        <p className="font-medium">Tasks</p>
        {d.tasks.length === 0 ? <Empty>No tasks.</Empty> : (
          <ul className="divide-y divide-line">
            {d.tasks.map((t) => (
              <li key={t.id} className="py-1">
                <Link href={`/tasks/${t.id}`} className="underline">#{t.number} {t.title}</Link>
                <span className="text-xs text-muted"> · {t.owner_name ?? "no owner"} · {STATE_LABEL[t.state] ?? t.state} · </span>
                <span className={`text-xs ${t.overdue ? "font-medium text-risk" : "text-muted"}`}>{t.overdue ? "overdue " : "due "}{fmtDay(t.due_on)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
      {founder ? (
        <>
          {d.challenges.length ? (
            <div className="rounded-md bg-warn/10 p-2">
              <p className="font-medium">Assumptions challenged</p>
              {d.challenges.map((c, i) => (
                <p key={i} className="mt-1"><b>{c.assumption}</b> Evidence: {c.evidence} Alternative: {c.alternative}</p>
              ))}
            </div>
          ) : null}
          <List title="Risks" items={d.risks.map((r) => `${r.risk} (mitigation: ${r.mitigation})`)} />
          <List title="Assumptions" items={d.assumptions} />
          <List title="Evidence" items={d.evidence.map((e) => `${e.label} (${e.type})`)} />
        </>
      ) : null}
      {d.outcome_note ? <p><span className="font-medium">Outcome:</span> {d.outcome_note}</p> : null}
      <ErrorNote message={error} />
      {founder && open ? (
        action ? (
          <form className="flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); void act(action, note); }}>
            <textarea required minLength={3} rows={3} value={note} onChange={(e) => setNote(e.target.value)} className={field}
              placeholder="Outcome: what happened and what was learned. Open tasks stay on the board for you to decide." />
            <div className="flex gap-2">
              <Button type="submit" variant={action === "succeed" ? "primary" : "danger"}>
                {action === "succeed" ? "Close as succeeded" : action === "fail" ? "Close as failed" : "Stop it"}
              </Button>
              <Button type="button" variant="plain" onClick={() => setAction(null)}>Back</Button>
            </div>
          </form>
        ) : (
          <div className="flex flex-wrap gap-2">
            {d.status === "active" ? <Button variant="plain" onClick={() => act("pause")}>Pause</Button> : <Button variant="plain" onClick={() => act("resume")}>Resume</Button>}
            <Button variant="plain" onClick={() => setAction("succeed")}>Succeeded</Button>
            <Button variant="plain" onClick={() => setAction("fail")}>Failed</Button>
            <Button variant="danger" onClick={() => setAction("stop")}>Stop</Button>
          </div>
        )
      ) : null}
    </div>
  );
}

export default function StrategyPage() {
  const me = useMe();
  const founder = me?.role === "founder";
  const [show, setShow] = useState<"open" | "all">("open");
  const [rows, setRows] = useState<Initiative[] | null>(null);
  const [objectives, setObjectives] = useState<Objective[]>([]);
  const [openId, setOpenId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<Initiative[]>(`/strategy/initiatives?status=${show}`).then(setRows).catch((e: Error) => setError(e.message));
  }, [show]);
  useEffect(load, [load]);
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("id");
    if (id) { setOpenId(id); setShow("all"); }
  }, []);
  useEffect(() => {
    if (founder) api.get<Objective[]>("/objectives").then(setObjectives).catch(() => null);
  }, [founder]);

  const groups = new Map<string, Initiative[]>();
  for (const i of rows ?? []) groups.set(i.objective_title, [...(groups.get(i.objective_title) ?? []), i]);

  return (
    <>
      <PageTitle sub={founder ? "Approved strategies, run as initiatives with a lead, tasks and success measures." : "The strategic initiatives you lead or contribute to."}>
        Strategy
      </PageTitle>
      <div className="flex flex-col gap-4">
        {founder ? <Ask objectives={objectives} /> : null}
        <div className="flex gap-2">
          {(["open", "all"] as const).map((k) => (
            <button key={k} onClick={() => setShow(k)} className={`rounded-md px-3 py-1.5 text-sm ${show === k ? "bg-ink text-surface" : "border border-line"}`}>
              {k === "open" ? "Running" : "All, including closed"}
            </button>
          ))}
        </div>
        <ErrorNote message={error} />
        {rows && rows.length === 0 ? (
          <Card title="Initiatives">
            <Empty>{founder ? "None yet. Approve a strategy in your queue and it starts here." : "You are not part of any strategic initiative yet."}</Empty>
          </Card>
        ) : null}
        {[...groups.entries()].map(([objective, items]) => (
          <Card key={objective} title={objective}>
            <ul className="divide-y divide-line">
              {items.map((i) => (
                <li key={i.id} id={i.id} className="py-3">
                  <button onClick={() => setOpenId(openId === i.id ? null : i.id)} className="flex w-full flex-col gap-1 text-left">
                    <span className="flex items-start justify-between gap-2">
                      <span className="text-sm font-medium"><span className="text-muted">S-{i.number}</span> {i.title}</span>
                      <Pill health={i.health} status={i.status} />
                    </span>
                    <span className="flex flex-wrap gap-2 text-xs text-muted">
                      <span>Lead: {i.lead_name}</span>
                      <span>{i.open_tasks} open tasks</span>
                      {i.overdue_tasks ? <span className="font-medium text-risk">{i.overdue_tasks} overdue</span> : null}
                      <span>Next review {fmtDay(i.review_on)}</span>
                    </span>
                  </button>
                  {openId === i.id ? <Detail id={i.id} founder={founder} meId={me?.id ?? ""} onChanged={load} /> : null}
                </li>
              ))}
            </ul>
          </Card>
        ))}
      </div>
    </>
  );
}
