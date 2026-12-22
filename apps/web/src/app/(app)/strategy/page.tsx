"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Bar, type Signal } from "@/components/charts";
import { ChoiceRow } from "@/components/choice-row";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Icon } from "@/components/icons";
import { Sources } from "@/components/intelligence-note";
import { AiTag, Badge, Card, Empty, PageTitle, Skeleton, Tabs } from "@/components/ui";
import { api } from "@/lib/api";
import { ASSUMPTION, CATEGORY, GROWTH, HEALTH, HEALTH_TONE, money, REVIEW_ADVICE, SHARE, STATUS, type Initiative, type InitiativeDetail, type InitiativeMetric, type InitiativeReview } from "@/lib/strategy";
import { fmtDay, STATE_LABEL } from "@/lib/tasks";

type Objective = { id: string; title: string };
const field = fieldClass;
const SIGNAL: Record<string, Signal> = { on_track: "ok", at_risk: "warn", failing: "risk" };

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

  const dark = "min-h-11 w-full rounded-lg border border-white/15 bg-white/[0.07] px-3 py-2 text-sm text-white placeholder:text-white/50 focus:border-white/40 focus:outline-none sm:w-auto";
  return (
    <section className="bg-executive relative overflow-hidden rounded-2xl p-5 text-white shadow-lift md:p-6">
      <div className="pointer-events-none absolute -right-16 -top-20 h-56 w-56 rounded-full bg-ai-fill/30 blur-3xl" aria-hidden="true" />
      <div className="relative">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-white/60">Strategic Advisory Panel</span>
          <AiTag onDark />
        </div>
        <h2 className="font-display text-xl font-semibold md:text-2xl">Where should Afroshine grow next?</h2>
        <p className="mt-1.5 max-w-2xl text-sm text-white/75">
          Imperium reviews every Saturday at 08:00 and sends up to 3 proposals to your queue. You can also ask now, or test an idea of your own.
          Nothing reaches staff until you approve it.
        </p>
        {mode === "none" ? (
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <Button variant="ai" onClick={() => setMode("ask")}><Icon name="sparkle" size={16} />Ask for strategies</Button>
            <button onClick={() => setMode("idea")} className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-white/20 bg-white/10 px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-white/15">
              <Icon name="rocket" size={16} />Test an idea
            </button>
            <Link href="/context?kind=strategic_input" className="inline-flex min-h-10 items-center gap-1.5 px-2 text-sm font-medium text-white/80 hover:text-white">
              Add strategic input <Icon name="arrowRight" size={14} />
            </Link>
          </div>
        ) : (
          <form onSubmit={send} className="animate-enter mt-4 flex flex-col gap-3">
            {mode === "ask" ? (
              <div className="flex flex-wrap gap-2">
                <select value={objective} onChange={(e) => setObjective(e.target.value)} className={`${dark} [&>option]:text-ink`} aria-label="Objective">
                  <option value="">Any objective</option>
                  {objectives.map((o) => <option key={o.id} value={o.id}>{o.title}</option>)}
                </select>
                <select value={category} onChange={(e) => setCategory(e.target.value)} className={`${dark} [&>option]:text-ink`} aria-label="Category">
                  <option value="">Any category</option>
                  {Object.entries(CATEGORY).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </div>
            ) : (
              <textarea required minLength={10} maxLength={4000} rows={4} value={idea} onChange={(e) => setIdea(e.target.value)} className={`${dark} sm:w-full`}
                aria-label="Your idea"
                placeholder="Your idea or assumption, e.g. 'We should open an Abuja office this quarter'. Imperium builds it into a strategy or challenges it with evidence." />
            )}
            <div className="flex gap-2">
              <Button type="submit" variant="ai" disabled={busy}>{busy ? "Sending…" : mode === "idea" ? "Test this idea" : "Ask now"}</Button>
              <button type="button" onClick={() => setMode("none")} className="min-h-10 rounded-lg px-4 text-sm font-medium text-white/80 hover:bg-white/10 hover:text-white">Cancel</button>
            </div>
          </form>
        )}
        {error ? <div className="mt-3 rounded-lg bg-white/95 p-1"><ErrorNote message={error} /></div> : null}
        {done ? (
          <p className="animate-enter mt-3 flex items-center gap-2 rounded-lg bg-white/10 px-3 py-2 text-sm text-white">
            <Icon name="check" size={16} strokeWidth={2.5} />{done}
          </p>
        ) : null}
      </div>
    </section>
  );
}

function Pill({ health, status }: { health: string; status: string }) {
  if (status !== "active") return <Badge tone="neutral">{STATUS[status] ?? status}</Badge>;
  const [label] = HEALTH[health] ?? [health];
  return <Badge tone={HEALTH_TONE[health] ?? "neutral"}>{label}</Badge>;
}

function Section({ title, icon, children, tone = "" }: { title: string; icon: Parameters<typeof Icon>[0]["name"]; children: React.ReactNode; tone?: string }) {
  return (
    <div className={`rounded-xl border border-line/70 p-3.5 ${tone || "bg-surface"}`}>
      <p className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.1em] text-muted">
        <Icon name={icon} size={14} />{title}
      </p>
      {children}
    </div>
  );
}

function List({ title, items, icon }: { title: string; items: string[]; icon: Parameters<typeof Icon>[0]["name"] }) {
  if (!items.length) return null;
  return (
    <Section title={title} icon={icon}>
      <ul className="flex flex-col gap-1.5 text-sm text-ink">
        {items.map((x, i) => (
          <li key={i} className="flex gap-2"><span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-muted" aria-hidden="true" />{x}</li>
        ))}
      </ul>
    </Section>
  );
}

function MetricRow({ m, canUpdate, onSaved }: { m: InitiativeMetric; canUpdate: boolean; onSaved: () => void }) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const span = (m.target_value ?? 0) - m.start_value;
  const pct = span && m.current_value !== null ? Math.max(0, Math.min(100, ((m.current_value - m.start_value) / span) * 100)) : null;
  return (
    <li>
      <div className="flex items-baseline justify-between gap-3 text-sm">
        <span className="font-medium text-ink">{m.title}</span>
        <span className="shrink-0 tabular-nums text-muted">
          <b className="font-semibold text-ink">{m.current_value ?? m.start_value}</b> of {m.target_value ?? "?"} {m.unit ?? ""}
          {canUpdate && !open ? <button onClick={() => setOpen(true)} className="ml-2 text-xs font-semibold text-brand hover:underline">Update</button> : null}
        </span>
      </div>
      {pct !== null ? <div className="mt-1.5"><Bar pct={pct} tone={pct >= 70 ? "ok" : pct >= 35 ? "brand" : "warn"} label={`${m.title}: ${Math.round(pct)}%`} /></div> : null}
      {canUpdate && open ? (
        <form className="mt-2 flex flex-wrap gap-2" onSubmit={async (e) => {
          e.preventDefault();
          const v = String(new FormData(e.currentTarget).get("value") ?? "").trim();
          try {
            await api.patch(`/objectives/key-results/${m.id}`, { current_value: v === "" ? null : Number(v) });
            setOpen(false);
            onSaved();
          } catch (err) { setError((err as Error).message); }
        }}>
          <input name="value" type="number" step="any" defaultValue={m.current_value ?? ""} placeholder="Value now" aria-label="Value now" className={`${field} w-32`} />
          <Button type="submit" variant="plain">Save</Button>
          <ErrorNote message={error} />
        </form>
      ) : null}
    </li>
  );
}

// What the Saturday review found. Founder only.
function Reviews({ rows }: { rows: InitiativeReview[] }) {
  const [last, ...older] = rows;
  return (
    <Section title={`Weekly review, ${fmtDay(last.day)}`} icon="sparkle" tone="border-ai/25 bg-ai/[0.05]">
      <div className="flex flex-col gap-2.5 text-ink">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={HEALTH_TONE[last.health] ?? "neutral"}>{(HEALTH[last.health] ?? [last.health])[0]}</Badge>
          {last.advice ? <AiTag status="Analysis, not fact" /> : null}
        </div>
        {last.reasons.length ? <p className="text-muted">{last.reasons.join(". ")}.</p> : null}
        {last.summary ? <p className="leading-relaxed">{last.summary}</p> : <p className="text-muted">Checked by numbers only: Imperium&apos;s AI was not available.</p>}
        {last.advice ? <p className="font-medium">{REVIEW_ADVICE[last.advice]}</p> : null}
        {last.assumptions.map((a, n) => (
          <p key={n}><span className="font-medium">Assumption {ASSUMPTION[a.now]}:</span> {a.assumption} <span className="text-muted">({a.why})</span></p>
        ))}
        {last.sources.length ? (
          <details>
            <summary className="cursor-pointer font-medium text-brand">Based on {last.sources.length} record{last.sources.length === 1 ? "" : "s"}</summary>
            <div className="mt-2"><Sources rows={last.sources} /></div>
          </details>
        ) : null}
        {older.length ? (
          <details>
            <summary className="cursor-pointer font-medium text-brand">Earlier reviews</summary>
            <ul className="mt-2 flex flex-col gap-2">
              {older.map((r) => <li key={r.day}><span className="font-medium">{fmtDay(r.day)}, {(HEALTH[r.health] ?? [r.health])[0].toLowerCase()}:</span> {r.summary ?? r.reasons.join(". ")}</li>)}
            </ul>
          </details>
        ) : null}
      </div>
    </Section>
  );
}

const NO_ACTUAL: { amount: string; currency: string; evidence: string; share: string | null } = { amount: "", currency: "NGN", evidence: "", share: null };

function Detail({ id, founder, meId, onChanged }: { id: string; founder: boolean; meId: string; onChanged: () => void }) {
  const [d, setD] = useState<InitiativeDetail | null>(null);
  const [action, setAction] = useState<"stop" | "succeed" | "fail" | null>(null);
  const [note, setNote] = useState("");
  const [actual, setActual] = useState(NO_ACTUAL);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(() => {
    api.get<InitiativeDetail>(`/strategy/initiatives/${id}`).then(setD).catch((e: Error) => setError(e.message));
  }, [id]);
  useEffect(reload, [reload]);
  async function act(a: string, extra: Record<string, unknown> = {}) {
    setError(null);
    try {
      setD(await api.post<InitiativeDetail>(`/strategy/initiatives/${id}/status`, { action: a, ...extra }));
      setAction(null); setNote(""); setActual(NO_ACTUAL);
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  if (!d) return error ? <ErrorNote message={error} /> : <Skeleton className="mt-3 h-40" />;
  const canUpdate = (founder || d.lead_id === meId) && d.status === "active";
  const benefit = money(d.benefit_amount, d.benefit_currency);
  const cost = money(d.cost_amount, d.cost_currency);
  const open = d.status === "active" || d.status === "paused";
  return (
    <div className="animate-enter mt-3 flex flex-col gap-3 rounded-xl bg-canvas/70 p-3 text-sm md:p-4">
      <p className="text-xs text-muted">
        {CATEGORY[d.category] ?? d.category} · runs {fmtDay(d.starts_on)} to {fmtDay(d.ends_on)} · next review {fmtDay(d.review_on)}
      </p>
      <p className="leading-relaxed text-ink">{d.justification}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl border border-ok/25 bg-ok/[0.06] p-3.5">
          <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-ok">Expected benefit</p>
          <p className="mt-1 font-display text-lg font-semibold text-ink">{benefit ?? "Not estimated"}</p>
          {d.benefit_basis ? <p className="mt-0.5 text-xs text-muted">{d.benefit_basis}</p> : null}
        </div>
        <div className="rounded-xl border border-line/70 bg-surface p-3.5">
          <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-muted">Cost</p>
          <p className="mt-1 font-display text-lg font-semibold text-ink">{[cost, d.cost_staff_days ? `${Number(d.cost_staff_days)} staff days` : null].filter(Boolean).join(" + ") || "Not estimated"}</p>
          {d.cost_basis ? <p className="mt-0.5 text-xs text-muted">{d.cost_basis}</p> : null}
        </div>
      </div>
      <p className="flex flex-wrap items-center gap-2 text-ink">
        <Icon name="user" size={15} className="text-muted" /><span className="font-semibold">Lead:</span> {d.lead_name}
        {d.contributor_names.length ? <span className="text-muted">· with {d.contributor_names.join(", ")}</span> : null}
      </p>
      {d.reviews.length ? <Reviews rows={d.reviews} /> : null}
      <Section title="Success measures" icon="target">
        {d.metrics.length === 0 ? <Empty>None.</Empty> : (
          <ul className="flex flex-col gap-3">
            {d.metrics.map((m) => <MetricRow key={m.id} m={m} canUpdate={canUpdate} onSaved={reload} />)}
          </ul>
        )}
      </Section>
      <Section title="Tasks" icon="tasks">
        {d.tasks.length === 0 ? <Empty>No tasks.</Empty> : (
          <ul className="divide-y divide-line/60">
            {d.tasks.map((t) => (
              <li key={t.id} className="flex flex-wrap items-center gap-x-2 gap-y-0.5 py-2">
                <Link href={`/tasks/${t.id}`} className="font-medium text-ink hover:text-brand hover:underline"><span className="text-muted">#{t.number}</span> {t.title}</Link>
                <span className="text-xs text-muted">{t.owner_name ?? "no owner"} · {STATE_LABEL[t.state] ?? t.state} ·</span>
                <span className={`text-xs ${t.overdue ? "font-semibold text-risk" : "text-muted"}`}>{t.overdue ? "overdue " : "due "}{fmtDay(t.due_on)}</span>
              </li>
            ))}
          </ul>
        )}
      </Section>
      {founder ? (
        <>
          {d.challenges.length ? (
            <div className="rounded-xl border border-warn/30 bg-warn/[0.07] p-3.5">
              <p className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.1em] text-warn"><Icon name="alert" size={14} />Assumptions challenged</p>
              <div className="flex flex-col gap-2.5">
                {d.challenges.map((c, i) => (
                  <div key={i} className="text-ink">
                    <p className="font-semibold">{c.assumption}</p>
                    <p className="mt-0.5"><span className="text-muted">Evidence:</span> {c.evidence}</p>
                    <p><span className="text-muted">Alternative:</span> {c.alternative}</p>
                  </div>
                ))}
              </div>
            </div>
          ) : null}
          <div className="grid gap-3 md:grid-cols-3">
            <List title="Risks" icon="shield" items={d.risks.map((r) => `${r.risk} (mitigation: ${r.mitigation})`)} />
            <List title="Assumptions" icon="layers" items={d.assumptions} />
            <List title="Evidence" icon="archive" items={d.evidence.map((e) => `${e.label} (${e.type}${e.record ? "" : ", source record not found"})`)} />
          </div>
        </>
      ) : null}
      {d.outcome_note ? <p className="text-ink"><span className="font-semibold">Outcome:</span> {d.outcome_note}</p> : null}
      {founder && !open && d.imperium_share ? (
        <p className="text-ink">
          <span className="font-semibold">Actual benefit:</span> {money(d.actual_benefit_amount, d.actual_benefit_currency) ?? "Not recorded"}
          {d.actual_benefit_evidence ? ` (${d.actual_benefit_evidence})` : ""} · <span className="font-semibold">From Imperium&apos;s advice:</span> {SHARE.find(([v]) => v === d.imperium_share)?.[1].toLowerCase()}
        </p>
      ) : null}
      <ErrorNote message={error} />
      {founder && open ? (
        action ? (
          <form className="flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); void act(action, {
            note,
            imperium_share: actual.share,
            actual_benefit_amount: actual.amount === "" ? null : actual.amount,
            actual_benefit_currency: actual.amount === "" ? null : actual.currency,
            actual_benefit_evidence: actual.evidence || null,
          }); }}>
            <textarea required minLength={3} rows={3} value={note} onChange={(e) => setNote(e.target.value)} className={field} aria-label="Outcome note"
              placeholder="Outcome: what happened and what was learned. Open tasks stay on the board for you to decide." />
            <div className="flex flex-wrap items-end gap-2">
              <label className="flex flex-col gap-1">Actual benefit (leave empty if not known)
                <input type="number" step="0.01" value={actual.amount} onChange={(e) => setActual({ ...actual, amount: e.target.value })} className={`${field} w-44`} />
              </label>
              <label className="flex flex-col gap-1">Currency
                <input required={actual.amount !== ""} pattern="[A-Z]{3}" title="Three letters, such as NGN" maxLength={3} value={actual.currency} onChange={(e) => setActual({ ...actual, currency: e.target.value.toUpperCase() })} className={`${field} w-20`} />
              </label>
              <label className="flex min-w-48 flex-1 flex-col gap-1">What shows it?
                <input required={actual.amount !== ""} maxLength={2000} value={actual.evidence} onChange={(e) => setActual({ ...actual, evidence: e.target.value })} placeholder="Invoice, bank alert, signed contract" className={field} />
              </label>
            </div>
            <ChoiceRow legend="How much of this result came from Imperium's advice?" options={SHARE} value={actual.share} onChange={(share) => setActual({ ...actual, share })} />
            <div className="flex gap-2">
              <Button type="submit" variant={action === "succeed" ? "primary" : "danger"}>
                {action === "succeed" ? "Close as succeeded" : action === "fail" ? "Close as failed" : "Stop it"}
              </Button>
              <Button type="button" variant="plain" onClick={() => setAction(null)}>Back</Button>
            </div>
          </form>
        ) : (
          <div className="flex flex-wrap gap-2 border-t border-line/60 pt-3">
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

function Stat({ label, value, tone }: { label: string; value: number; tone: string }) {
  return (
    <div className="rounded-xl border border-line/70 bg-surface/90 px-4 py-3 shadow-card">
      <p className="text-xs font-medium text-muted">{label}</p>
      <p className={`mt-0.5 font-display text-2xl font-semibold tabular-nums ${tone}`}>{value}</p>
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
  const active = (rows ?? []).filter((i) => i.status === "active");
  const count = (h: string) => active.filter((i) => i.health === h).length;

  return (
    <>
      <PageTitle eyebrow="Executive" sub={founder ? "Approved strategies, run as initiatives with a lead, tasks and success measures." : "The strategic initiatives you lead or contribute to."}>
        Strategy
      </PageTitle>
      <div className="flex flex-col gap-5">
        {founder ? <Ask objectives={objectives} /> : null}
        {rows && rows.length ? (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Running" value={active.length} tone="text-ink" />
            <Stat label="On track" value={count("on_track")} tone="text-ok" />
            <Stat label="At risk" value={count("at_risk")} tone="text-warn" />
            <Stat label="Failing" value={count("failing")} tone="text-risk" />
          </div>
        ) : null}
        <div>
          <Tabs label="Initiatives shown" value={show} onChange={setShow} items={[["open", "Running"], ["all", "All, including closed"]]} />
        </div>
        <ErrorNote message={error} />
        {!rows && !error ? <div className="flex flex-col gap-3"><Skeleton className="h-28" /><Skeleton className="h-28" /></div> : null}
        {rows && rows.length === 0 ? (
          <Card title="Initiatives" icon="target">
            <Empty>{founder ? "None yet. Approve a strategy in your queue and it starts here." : "You are not part of any strategic initiative yet."}</Empty>
          </Card>
        ) : null}
        {[...groups.entries()].map(([objective, items]) => (
          <section key={objective}>
            <h2 className="mb-2.5 flex items-center gap-2 text-sm font-semibold text-ink">
              <span className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-brand/10 text-brand"><Icon name="flag" size={14} /></span>
              <span className="text-muted">Objective:</span> {objective}
            </h2>
            <ul className="flex flex-col gap-3">
              {items.map((i) => {
                const growth = GROWTH.has(i.category);
                const isOpen = openId === i.id;
                const benefit = money(i.benefit_amount, i.benefit_currency);
                const sig = i.status === "active" ? SIGNAL[i.health] : undefined;
                return (
                  <li key={i.id} id={i.id}
                    className={`relative overflow-hidden rounded-2xl border bg-surface/95 p-4 shadow-card transition-shadow duration-200 hover:shadow-lift md:p-5 ${isOpen ? "border-brand/40" : "border-line/80"}`}>
                    <span className={`absolute inset-y-0 left-0 w-1 ${growth ? "bg-imperium" : sig === "risk" ? "bg-risk" : sig === "warn" ? "bg-warn" : "bg-line"}`} aria-hidden="true" />
                    <button onClick={() => setOpenId(isOpen ? null : i.id)} aria-expanded={isOpen} className="flex w-full flex-col gap-2 pl-1 text-left">
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-semibold text-muted">S-{i.number}</span>
                        <Badge tone={growth ? "brand" : "neutral"} dot={false}>{CATEGORY[i.category] ?? i.category}</Badge>
                        <span className="ml-auto flex items-center gap-2">
                          <Pill health={i.health} status={i.status} />
                          <Icon name="chevronDown" size={16} className={`text-muted transition-transform duration-200 ${isOpen ? "rotate-180" : ""}`} />
                        </span>
                      </span>
                      <span className="font-display text-base font-semibold leading-snug text-ink">{i.title}</span>
                      <span className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
                        <span>Lead <b className="font-semibold text-ink">{i.lead_name}</b></span>
                        {benefit ? <span>Benefit <b className="font-semibold text-ink">{benefit}</b></span> : null}
                        <span><b className="font-semibold text-ink">{i.open_tasks}</b> open tasks</span>
                        {i.overdue_tasks ? <span className="font-semibold text-risk">{i.overdue_tasks} overdue</span> : null}
                        <span>Next review <b className="font-semibold text-ink">{fmtDay(i.review_on)}</b></span>
                      </span>
                    </button>
                    {isOpen ? <Detail id={i.id} founder={founder} meId={me?.id ?? ""} onChanged={load} /> : null}
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
      </div>
    </>
  );
}
