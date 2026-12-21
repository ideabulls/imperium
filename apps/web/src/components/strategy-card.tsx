"use client";

import { useEffect, useState } from "react";
import { CorrectionFields, NO_CORRECTION, type Correction } from "@/components/correction-fields";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { AiTag, Badge } from "@/components/ui";
import { api } from "@/lib/api";
import { CATEGORY, money, type Proposal } from "@/lib/strategy";
import { fmtDay } from "@/lib/tasks";

type Person = { id: string; full_name: string; role: string };
type Objective = { id: string; title: string };
export type StrategyDraft = { id: string; title: string; risk: string; rationale: string | null; body: Record<string, unknown> };

const field = fieldClass;

// Shared lookups for every strategy card on the page.
let lookups: Promise<[Person[], Objective[]]> | null = null;
function loadLookups() {
  lookups ??= Promise.all([
    api.get<Person[]>("/users/directory").catch(() => [] as Person[]),
    api.get<Objective[]>("/objectives").catch(() => [] as Objective[]),
  ]);
  return lookups;
}

function Section({ title, children, tone }: { title: string; children: React.ReactNode; tone?: string }) {
  return (
    <div className={`rounded-xl border p-3 ${tone ? `border-warn/30 ${tone}` : "border-line/70 bg-surface"}`}>
      <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.1em] text-muted">{title}</p>
      <div className="text-sm leading-relaxed text-ink">{children}</div>
    </div>
  );
}

function View({ p, name, objective }: { p: Proposal; name: (id: string) => string; objective: string }) {
  const benefit = money(p.benefit.amount, p.benefit.currency);
  const cost = money(p.cost.amount, p.cost.currency);
  return (
    <div className="flex flex-col gap-2.5">
      <p className="font-display text-lg font-semibold leading-snug text-ink">{p.title}</p>
      <p className="text-xs text-muted">{CATEGORY[p.category] ?? p.category} · Objective: {objective}</p>
      <Section title="Why">{p.justification}</Section>
      {p.evidence.length ? (
        <Section title="Evidence">
          <ul className="list-disc pl-5">{p.evidence.map((e, i) => <li key={i}>{e.label} <span className="text-muted">({e.type}{e.record ? "" : ", source record not found"})</span></li>)}</ul>
        </Section>
      ) : null}
      <div className="grid gap-2 sm:grid-cols-2">
        <Section title="Expected benefit">
          {benefit ?? "Not estimated"}
          {p.benefit.basis ? <p className="text-xs text-muted">{p.benefit.basis}</p> : null}
        </Section>
        <Section title="Cost">
          {[cost, p.cost.staff_days ? `${Number(p.cost.staff_days)} staff days` : null].filter(Boolean).join(" + ") || "Not estimated"}
          {p.cost.basis ? <p className="text-xs text-muted">{p.cost.basis}</p> : null}
        </Section>
      </div>
      {p.risks.length ? (
        <Section title="Risks">
          <ul className="list-disc pl-5">{p.risks.map((r, i) => <li key={i}>{r.risk} <span className="text-muted">Mitigation: {r.mitigation}</span></li>)}</ul>
        </Section>
      ) : null}
      {p.assumptions.length ? (
        <Section title="Assumptions"><ul className="list-disc pl-5">{p.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul></Section>
      ) : null}
      {p.challenges.length ? (
        <Section title="Assumptions challenged" tone="bg-warn/10">
          {p.challenges.map((c, i) => (
            <div key={i} className="mt-1">
              <p className="font-medium">{c.assumption}</p>
              <p>Evidence: {c.evidence}</p>
              <p>Alternative: {c.alternative}</p>
            </div>
          ))}
        </Section>
      ) : null}
      <Section title="People">
        Lead: {name(p.lead_id)}{p.contributor_ids.length ? ` · with ${p.contributor_ids.map(name).join(", ")}` : ""}
      </Section>
      <Section title="Tasks (assigned when you approve)">
        {p.tasks.length === 0 ? "None" : (
          <ul className="list-disc pl-5">
            {p.tasks.map((t, i) => <li key={i}>{t.title} <span className="text-muted">· {name(t.owner_id)} · due {fmtDay(t.due_on)}{t.effort_size ? ` · ${t.effort_size}` : ""}</span></li>)}
          </ul>
        )}
      </Section>
      <Section title="Timeline">Starts {fmtDay(p.starts_on)} · first review {fmtDay(p.review_on)} · ends {fmtDay(p.ends_on)}</Section>
      <Section title="Success measures">
        <ul className="list-disc pl-5">{p.metrics.map((m, i) => <li key={i}>{m.title}: from {m.baseline} to {m.target} {m.unit ?? ""}</li>)}</ul>
      </Section>
    </div>
  );
}

function Edit({ p, setP, people, objectives }: { p: Proposal; setP: (p: Proposal) => void; people: Person[]; objectives: Objective[] }) {
  const staff = people.filter((x) => x.role !== "founder");
  const set = <K extends keyof Proposal>(k: K, v: Proposal[K]) => setP({ ...p, [k]: v });
  const linked = p.objective_id && !objectives.some((o) => o.id === p.objective_id);
  return (
    <div className="flex flex-col gap-2 text-sm">
      <label className="flex flex-col gap-1">Title<input required minLength={3} maxLength={200} value={p.title} onChange={(e) => set("title", e.target.value)} className={field} /></label>
      <div className="flex flex-wrap gap-2">
        <select value={p.category} onChange={(e) => set("category", e.target.value)} className={field} aria-label="Category">
          {Object.entries(CATEGORY).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <select aria-label="Objective" className={field}
          value={p.objective_id ?? "new"}
          onChange={(e) => setP(e.target.value === "new"
            ? { ...p, objective_id: null, new_objective: p.new_objective ?? { title: "" } }
            : { ...p, objective_id: e.target.value, new_objective: null })}>
          {linked ? <option value={p.objective_id ?? ""}>The objective Imperium chose</option> : null}
          {objectives.map((o) => <option key={o.id} value={o.id}>{o.title}</option>)}
          <option value="new">New objective…</option>
        </select>
        {p.objective_id ? null : (
          <input aria-label="New objective title" required minLength={3} maxLength={200} placeholder="New objective title" value={p.new_objective?.title ?? ""}
            onChange={(e) => set("new_objective", { title: e.target.value })} className={`${field} flex-1`} />
        )}
      </div>
      <label className="flex flex-col gap-1">Why<textarea required minLength={3} maxLength={2000} rows={3} value={p.justification} onChange={(e) => set("justification", e.target.value)} className={field} /></label>
      <div className="flex flex-wrap items-center gap-2">
        <span>Lead</span>
        <select value={p.lead_id} onChange={(e) => setP({ ...p, lead_id: e.target.value, contributor_ids: p.contributor_ids.filter((c) => c !== e.target.value) })} className={field} aria-label="Lead">
          {staff.map((s) => <option key={s.id} value={s.id}>{s.full_name}</option>)}
        </select>
        <span>With</span>
        {staff.filter((s) => s.id !== p.lead_id).map((s) => (
          <label key={s.id} className="flex items-center gap-1">
            <input type="checkbox" checked={p.contributor_ids.includes(s.id)}
              onChange={(e) => set("contributor_ids", e.target.checked ? [...p.contributor_ids, s.id] : p.contributor_ids.filter((c) => c !== s.id))} />
            {s.full_name}
          </label>
        ))}
      </div>
      <div className="flex flex-wrap gap-2">
        {(["starts_on", "review_on", "ends_on"] as const).map((k) => (
          <label key={k} className="flex flex-col gap-1">
            {k === "starts_on" ? "Starts" : k === "review_on" ? "First review" : "Ends"}
            <input type="date" required value={p[k]} onChange={(e) => set(k, e.target.value)} className={field} />
          </label>
        ))}
      </div>
      <p className="font-medium">Tasks</p>
      {p.tasks.map((t, i) => (
        <div key={i} className="flex flex-wrap gap-2">
          <input required minLength={3} maxLength={200} value={t.title} aria-label="Task title"
            onChange={(e) => set("tasks", p.tasks.map((x, j) => (j === i ? { ...x, title: e.target.value } : x)))} className={`${field} min-w-48 flex-1`} />
          <select value={t.owner_id} aria-label="Owner" onChange={(e) => set("tasks", p.tasks.map((x, j) => (j === i ? { ...x, owner_id: e.target.value } : x)))} className={field}>
            {staff.map((s) => <option key={s.id} value={s.id}>{s.full_name}</option>)}
          </select>
          <input type="date" required value={t.due_on} aria-label="Due" onChange={(e) => set("tasks", p.tasks.map((x, j) => (j === i ? { ...x, due_on: e.target.value } : x)))} className={field} />
          <button type="button" onClick={() => set("tasks", p.tasks.filter((_, j) => j !== i))} className="text-xs text-risk underline">Remove</button>
        </div>
      ))}
      {p.tasks.length < 8 && staff.length ? (
        <button type="button" className="self-start text-xs text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand"
          onClick={() => set("tasks", [...p.tasks, { title: "", owner_id: p.lead_id, due_on: p.review_on, definition_of_done: null, effort_size: null }])}>
          Add a task
        </button>
      ) : null}
      <p className="font-medium">Success measures</p>
      {p.metrics.map((m, i) => (
        <div key={i} className="flex flex-wrap items-center gap-2">
          <input required minLength={3} maxLength={200} value={m.title} aria-label="Measure"
            onChange={(e) => set("metrics", p.metrics.map((x, j) => (j === i ? { ...x, title: e.target.value } : x)))} className={`${field} min-w-48 flex-1`} />
          <span>from</span>
          <input type="number" step="any" required value={m.baseline} aria-label="Baseline"
            onChange={(e) => set("metrics", p.metrics.map((x, j) => (j === i ? { ...x, baseline: Number(e.target.value) } : x)))} className={`${field} w-24`} />
          <span>to</span>
          <input type="number" step="any" required value={m.target} aria-label="Target"
            onChange={(e) => set("metrics", p.metrics.map((x, j) => (j === i ? { ...x, target: Number(e.target.value) } : x)))} className={`${field} w-24`} />
          <span>{m.unit ?? ""}</span>
        </div>
      ))}
      <p className="text-xs text-muted">Evidence, benefit, cost, risks and challenges stay as Imperium wrote them; correct them in the outcome note later if needed.</p>
    </div>
  );
}

export function StrategyCard({ d, onDone }: { d: StrategyDraft; onDone: () => void }) {
  const original = d.body as unknown as Proposal;
  const [p, setP] = useState<Proposal>(original);
  const [mode, setMode] = useState<"view" | "edit" | "reject">("view");
  const [reason, setReason] = useState("");
  const [why, setWhy] = useState("");
  const [fix, setFix] = useState<Correction>(NO_CORRECTION);
  const changed = JSON.stringify(p) !== JSON.stringify(original);
  const [people, setPeople] = useState<Person[]>([]);
  const [objectives, setObjectives] = useState<Objective[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    void loadLookups().then(([a, b]) => { setPeople(a); setObjectives(b); });
  }, []);
  const name = (id: string) => people.find((x) => x.id === id)?.full_name ?? "someone no longer active";
  const objective = p.new_objective
    ? `new: ${p.new_objective.title}`
    : objectives.find((o) => o.id === p.objective_id)?.title ?? "an existing objective";

  async function decide(decision: "approve" | "reject", extra: Record<string, unknown> = {}) {
    setBusy(true); setError(null);
    try {
      await api.post(`/queue/${d.id}/decide`, { decision, ...extra });
      onDone();
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }

  return (
    <li className="py-4 first:pt-1">
      <p className="mb-2.5 flex flex-wrap items-center gap-2 text-xs text-muted">
        <AiTag status="strategy proposal, waiting for you" />
        <Badge tone={d.risk === "low" ? "ok" : d.risk === "medium" ? "warn" : "risk"}>{d.risk} risk</Badge>
        <span className="font-medium text-ink">{d.title}</span>
      </p>
      {mode === "edit" ? (
        <form onSubmit={(e) => { e.preventDefault(); void decide("approve", { edited_body: p, reason: why || null, ...fix }); }} className="flex flex-col gap-2">
          <Edit p={p} setP={setP} people={people} objectives={objectives} />
          {changed ? (
            <>
              <CorrectionFields value={fix} onChange={setFix} />
              <input value={why} onChange={(e) => setWhy(e.target.value)} maxLength={1000} className={field} aria-label="Why did you change it?" placeholder="Why did you change it? (optional)" />
            </>
          ) : null}
          <ErrorNote message={error} />
          <div className="flex gap-2">
            <Button type="submit" disabled={busy}>Approve edited</Button>
            <Button type="button" variant="plain" onClick={() => { setP(original); setWhy(""); setFix(NO_CORRECTION); setMode("view"); }}>Back</Button>
          </div>
        </form>
      ) : (
        <>
          <View p={p} name={name} objective={objective} />
          {d.rationale ? <p className="mt-2 text-xs text-muted">Ranking and gaps: {d.rationale}</p> : null}
          <ErrorNote message={error} />
          {mode === "reject" ? (
            <form className="mt-2 flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); void decide("reject", { reason, ...fix }); }}>
              <textarea aria-label="Why is it rejected?" rows={2} required value={reason} onChange={(e) => setReason(e.target.value)} className={field}
                placeholder="Why is it rejected? Kept with the proposal for your records." />
              <CorrectionFields value={fix} onChange={setFix} />
              <div className="flex gap-2">
                <Button type="submit" variant="danger" disabled={busy}>Reject</Button>
                <Button type="button" variant="plain" onClick={() => { setFix(NO_CORRECTION); setMode("view"); }}>Back</Button>
              </div>
            </form>
          ) : (
            <div className="mt-2 flex flex-col gap-1">
              <div className="flex gap-2">
                <Button onClick={() => decide("approve")} disabled={busy}>Approve and assign</Button>
                <Button variant="plain" onClick={() => setMode("edit")}>Edit</Button>
                <Button variant="danger" onClick={() => setMode("reject")}>Reject</Button>
              </div>
              <p className="text-xs text-muted">Approving starts the initiative, adds the success measures to the objective, and assigns the tasks.</p>
            </div>
          )}
        </>
      )}
    </li>
  );
}
