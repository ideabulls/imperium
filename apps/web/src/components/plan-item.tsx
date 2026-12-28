"use client";

import { useState } from "react";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Icon } from "@/components/icons";
import { Sources } from "@/components/intelligence-note";
import { Badge } from "@/components/ui";
import { api } from "@/lib/api";
import { cash, divisionName, FIELDS, LABEL, periodName, type Member, type Plan, type PlanItem, type Statement } from "@/lib/plans";
import type { Source } from "@/lib/strategy";
import { fmtDay } from "@/lib/tasks";

export function Statements({ rows, sources }: { rows: Statement[]; sources: Record<string, Source> }) {
  return (
    <ul className="flex flex-col gap-2.5 text-sm">
      {rows.map((s, n) => {
        const [name, tone] = LABEL[s.label];
        const behind = s.sources.map((r) => sources[r]).filter(Boolean);
        return (
          <li key={n}>
            <p className="leading-relaxed text-ink">{s.text}</p>
            <div className="mt-1 flex flex-wrap items-center gap-2">
              <Badge tone={tone}>{name}</Badge>
              {behind.length ? (
                <details className="min-w-0 open:basis-full">
                  <summary className="cursor-pointer text-xs font-medium text-brand">Source{behind.length > 1 ? `s (${behind.length})` : ""}</summary>
                  <div className="mt-2"><Sources rows={behind} /></div>
                </details>
              ) : null}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-line/70 bg-surface p-3.5">
      <h4 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.1em] text-muted">{title}</h4>
      {children}
    </div>
  );
}

const TARGET: Record<string, string> = { approved: "Target you approved", recommendation: "Suggested target", founder: "Target you set" };

function Details({ item, plan }: { item: PlanItem; plan: Plan }) {
  const c = item.content;
  return (
    <div className="grid gap-3 md:grid-cols-2">
      {FIELDS.filter(([f]) => c[f].length).map(([f, title]) => (
        <Block key={f} title={title}><Statements rows={c[f]} sources={plan.sources} /></Block>
      ))}
      {c.kpis.length ? (
        <Block title="KPIs">
          <ul className="flex flex-col gap-2 text-sm">
            {c.kpis.map((k, n) => (
              <li key={n}><span className="font-medium text-ink">{k.name}: {k.target.toLocaleString("en-GB")} {k.unit}</span><span className="block text-xs text-muted">Measured by {k.how_measured}</span></li>
            ))}
          </ul>
        </Block>
      ) : null}
      {c.deadlines.length ? (
        <Block title="Deadlines">
          <ul className="flex flex-col gap-1.5 text-sm">
            {c.deadlines.map((d, n) => (
              <li key={n} className="flex justify-between gap-3"><span className="text-ink">{d.what}</span>{d.due_on ? <span className="shrink-0 text-muted">{fmtDay(d.due_on)}</span> : <Badge tone="risk">Date needed</Badge>}</li>
            ))}
          </ul>
        </Block>
      ) : null}
      {c.risks.length ? (
        <Block title="Risks">
          <ul className="flex flex-col gap-2 text-sm">
            {c.risks.map((r, n) => <li key={n}><span className="text-ink">{r.risk}</span><span className="block text-xs text-muted">Answer: {r.mitigation}</span></li>)}
          </ul>
        </Block>
      ) : null}
      {c.responsible.length ? (
        <Block title="Responsible people">
          <ul className="flex flex-col gap-2 text-sm">
            {c.responsible.map((p, n) => (
              <li key={n}><span className="font-medium text-ink">{p.name}</span>{p.user_id ? null : <span className="ml-2"><Badge tone="warn">No account</Badge></span>}<span className="block text-muted">{p.responsibility}</span></li>
            ))}
          </ul>
        </Block>
      ) : null}
    </div>
  );
}

const area = `${fieldClass} w-full`;
const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

function Edit({ item, plan, team, onSaved, onClose }: { item: PlanItem; plan: Plan; team: Member[]; onSaved: (p: Plan) => void; onClose: () => void }) {
  const c = item.content;
  const [title, setTitle] = useState(c.title);
  const [summary, setSummary] = useState(c.summary);
  const [amount, setAmount] = useState(String(c.revenue_target.amount));
  const [owner, setOwner] = useState(item.owner_id ?? "");
  const [text, setText] = useState(() => Object.fromEntries(FIELDS.map(([f]) => [f, c[f].map((s) => s.text).join("\n")])));
  const [kpis, setKpis] = useState(c.kpis);
  const [deadlines, setDeadlines] = useState(c.deadlines);
  const [risks, setRisks] = useState(c.risks);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const shown = FIELDS.filter(([f]) => item.kind === "strategy" || c[f].length);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      onSaved(await api.patch<Plan>(`/plans/${plan.id}/items/${item.id}`, {
        title, summary, revenue_amount: Number(amount), owner_id: owner || null,
        statements: Object.fromEntries(shown.map(([f]) => [f, lines(text[f])])),
        kpis: kpis.filter((k) => k.name.trim()), deadlines: deadlines.filter((d) => d.what.trim()), risks: risks.filter((r) => r.risk.trim()),
      }));
      onClose();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} className="animate-enter flex flex-col gap-3 rounded-xl border border-brand/30 bg-canvas/60 p-3 text-sm md:p-4">
      <p className="text-muted">One statement per line. A line you change is marked as written by you.</p>
      <label className="flex flex-col gap-1 font-medium text-ink">Title<input required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} className={area} /></label>
      <label className="flex flex-col gap-1 font-medium text-ink">Summary<textarea rows={3} maxLength={2000} value={summary} onChange={(e) => setSummary(e.target.value)} className={area} /></label>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="flex flex-col gap-1 font-medium text-ink">Revenue target ({plan.currency})<input required type="number" min={0} step="any" value={amount} onChange={(e) => setAmount(e.target.value)} className={area} /></label>
        <label className="flex flex-col gap-1 font-medium text-ink">Accountable person
          <select value={owner} onChange={(e) => setOwner(e.target.value)} className={area}>
            <option value="">Nobody yet</option>
            {team.filter((m) => m.status === "active" || m.user_id === owner).map((m) => <option key={m.user_id} value={m.user_id}>{m.name}</option>)}
          </select>
        </label>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        {shown.map(([f, name]) => (
          <label key={f} className="flex flex-col gap-1 font-medium text-ink">{name}
            <textarea rows={4} value={text[f]} onChange={(e) => setText({ ...text, [f]: e.target.value })} className={area} />
          </label>
        ))}
      </div>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 font-medium text-ink">KPIs</legend>
        {kpis.map((k, n) => {
          const set = (x: Partial<typeof k>) => setKpis(kpis.map((o, i) => (i === n ? { ...o, ...x } : o)));
          return (
            <div key={n} className="grid gap-2 sm:grid-cols-[2fr_1fr_1fr_2fr]">
              <input aria-label="KPI" placeholder="KPI" maxLength={200} value={k.name} onChange={(e) => set({ name: e.target.value })} className={area} />
              <input aria-label="Target" type="number" step="any" value={k.target} onChange={(e) => set({ target: Number(e.target.value) })} className={area} />
              <input aria-label="Unit" placeholder="Unit" maxLength={60} value={k.unit} onChange={(e) => set({ unit: e.target.value })} className={area} />
              <input aria-label="How it is measured" placeholder="How it is measured" maxLength={500} value={k.how_measured} onChange={(e) => set({ how_measured: e.target.value })} className={area} />
            </div>
          );
        })}
        {kpis.length < 12 ? <button type="button" onClick={() => setKpis([...kpis, { name: "", target: 0, unit: "", how_measured: "" }])} className="self-start text-xs font-semibold text-brand hover:underline">Add a KPI</button> : null}
      </fieldset>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 font-medium text-ink">Deadlines</legend>
        {deadlines.map((d, n) => {
          const set = (x: Partial<typeof d>) => setDeadlines(deadlines.map((o, i) => (i === n ? { ...o, ...x } : o)));
          return (
            <div key={n} className="grid gap-2 sm:grid-cols-[3fr_1fr]">
              <input aria-label="Deadline" placeholder="What must be ready" maxLength={300} value={d.what} onChange={(e) => set({ what: e.target.value })} className={area} />
              <input aria-label="Date" type="date" value={d.due_on ?? ""} onChange={(e) => set({ due_on: e.target.value || null })} className={area} />
            </div>
          );
        })}
        {deadlines.length < 15 ? <button type="button" onClick={() => setDeadlines([...deadlines, { what: "", due_on: null }])} className="self-start text-xs font-semibold text-brand hover:underline">Add a deadline</button> : null}
      </fieldset>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 font-medium text-ink">Risks</legend>
        {risks.map((r, n) => {
          const set = (x: Partial<typeof r>) => setRisks(risks.map((o, i) => (i === n ? { ...o, ...x } : o)));
          return (
            <div key={n} className="grid gap-2 sm:grid-cols-2">
              <input aria-label="Risk" placeholder="Risk" maxLength={500} value={r.risk} onChange={(e) => set({ risk: e.target.value })} className={area} />
              <input aria-label="What we do about it" placeholder="What we do about it" maxLength={500} value={r.mitigation} onChange={(e) => set({ mitigation: e.target.value })} className={area} />
            </div>
          );
        })}
        {risks.length < 10 ? <button type="button" onClick={() => setRisks([...risks, { risk: "", mitigation: "" }])} className="self-start text-xs font-semibold text-brand hover:underline">Add a risk</button> : null}
      </fieldset>
      <ErrorNote message={error} />
      <div className="flex gap-2"><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save changes"}</Button><Button type="button" variant="plain" onClick={onClose}>Cancel</Button></div>
    </form>
  );
}

function Rewrite({ item, plan, onStarted, onClose }: { item: PlanItem; plan: Plan; onStarted: () => void; onClose: () => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <form className="animate-enter flex flex-col gap-2 rounded-xl border border-ai/30 bg-ai/[0.05] p-3 text-sm" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true); setError(null);
      try {
        await api.post(`/plans/${plan.id}/items/${item.id}/regenerate`, { instructions: text });
        onClose(); onStarted();
      } catch (err) { setError((err as Error).message); setBusy(false); }
    }}>
      <label className="flex flex-col gap-1 font-medium text-ink">What should Imperium change?
        <textarea required minLength={3} maxLength={2000} rows={3} value={text} onChange={(e) => setText(e.target.value)} className={area} placeholder="For example: focus on banks first, and leave government tenders for the second half." />
      </label>
      <p className="text-xs text-muted">Only this part is rewritten. Its revenue target stays; change that with Edit.</p>
      <ErrorNote message={error} />
      <div className="flex gap-2"><Button type="submit" variant="ai" disabled={busy}><Icon name="sparkle" size={16} />Rewrite this part</Button><Button type="button" variant="plain" onClick={onClose}>Cancel</Button></div>
    </form>
  );
}

export function PlanPart({ item, plan, team, chosen, onToggle, onSaved, onStarted, startOpen = false }: {
  item: PlanItem; plan: Plan; team: Member[]; chosen: boolean; onToggle: () => void; onSaved: (p: Plan) => void; onStarted: () => void; startOpen?: boolean;
}) {
  const [open, setOpen] = useState(startOpen);
  const [mode, setMode] = useState<"view" | "edit" | "rewrite">("view");
  const c = item.content;
  const pending = plan.status === "pending_approval";
  const place = item.kind === "line" ? `${item.country} · ${divisionName(plan, item.division)}` : periodName(item.period);
  const heading = item.kind === "line" ? "text-base" : "text-lg md:text-xl";
  return (
    <section aria-label={place} className={`rounded-2xl border bg-surface/95 p-4 shadow-card md:p-5 ${pending && !chosen ? "border-dashed border-line opacity-75" : "border-line/80"}`}>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 basis-64">
          <p className="flex flex-wrap items-center gap-2 text-xs font-semibold text-muted">
            {place}
            {item.edited ? <Badge tone="neutral" dot={false}>Edited by you</Badge> : null}
            {item.decision === "rejected" && plan.status !== "rejected" ? <Badge tone="risk">Left out</Badge> : null}
          </p>
          <h3 className={`mt-1 font-display font-semibold leading-snug text-ink ${heading}`}>{c.title}</h3>
        </div>
        <div className="text-right">
          <p className="font-display text-lg font-semibold tabular-nums text-ink">{cash(c.revenue_target.amount, c.revenue_target.currency)}</p>
          <p className="text-xs text-muted">{item.decision === "approved" ? `Approved in version ${plan.version}` : TARGET[c.revenue_target.label]}</p>
        </div>
      </div>
      <p className="mt-2 text-sm leading-relaxed text-ink">{c.summary}</p>
      <p className="mt-2 flex flex-wrap items-center gap-2 text-sm text-muted">
        <Icon name="user" size={15} />Accountable: {item.owner_name ? <b className="font-semibold text-ink">{item.owner_name}</b> : <Badge tone="risk">Nobody yet{c.unmatched_owner && c.unmatched_owner.toLowerCase() !== "nobody yet" ? ` (${c.unmatched_owner} has no account)` : ""}</Badge>}
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line/60 pt-3">
        <Button variant="plain" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide details" : "Show details"}</Button>
        {pending && !plan.writing ? (
          <>
            <Button variant="plain" onClick={() => setMode(mode === "edit" ? "view" : "edit")}>Edit</Button>
            <Button variant="plain" onClick={() => setMode(mode === "rewrite" ? "view" : "rewrite")}><Icon name="sparkle" size={15} />Regenerate</Button>
            <label className="ml-auto inline-flex min-h-10 cursor-pointer items-center gap-2 text-sm font-medium text-ink">
              <input type="checkbox" checked={chosen} onChange={onToggle} className="h-4 w-4 accent-brand" />Include in approval
            </label>
          </>
        ) : null}
      </div>
      {mode === "edit" ? <div className="mt-3"><Edit item={item} plan={plan} team={team} onSaved={onSaved} onClose={() => setMode("view")} /></div> : null}
      {mode === "rewrite" ? <div className="mt-3"><Rewrite item={item} plan={plan} onStarted={onStarted} onClose={() => setMode("view")} /></div> : null}
      {open && mode !== "edit" ? <div className="animate-enter mt-3 rounded-xl bg-canvas/70 p-3"><Details item={item} plan={plan} /></div> : null}
    </section>
  );
}
