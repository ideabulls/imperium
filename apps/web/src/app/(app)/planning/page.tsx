"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Icon } from "@/components/icons";
import { Sources } from "@/components/intelligence-note";
import { PlanPart } from "@/components/plan-item";
import { PlanScenarios } from "@/components/plan-scenarios";
import { PlanSetup } from "@/components/plan-setup";
import { PlanTasks, PlanUrgent } from "@/components/plan-tasks";
import { PlanVersions } from "@/components/plan-versions";
import { AiTag, Badge, Card, Empty, Loading, PageTitle, Tabs } from "@/components/ui";
import { api } from "@/lib/api";
import type { Proposal } from "@/lib/plan-tasks";
import { fullDay, PARTS_IN_PLAN, periodMonths, PERIODS, STATUS, toggle, type Plan, type PlanRow, type Setup } from "@/lib/plans";
import { fmtTime } from "@/lib/tasks";

type Tab = "plan" | "scenarios" | "questions" | "versions" | "setup" | "tasks" | "urgent";
const thisYear = new Date().getFullYear();
const YEARS = [thisYear, thisYear + 1, thisYear + 2];

function Generate({ year, plan, setup, onStarted }: { year: number; plan: Plan | null; setup: Setup; onStarted: (id: string) => void }) {
  const [open, setOpen] = useState(!plan);
  const [reason, setReason] = useState("");
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const again = !!plan?.version;

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      const r = await api.post<{ id: string }>("/plans/generate", { year, reason: reason || null, instructions: instructions || null, based_on: again ? plan?.id : null });
      setOpen(false); setReason(""); setInstructions("");
      onStarted(r.id);
    } catch (err) { setError((err as Error).message); }
    setBusy(false);
  }

  if (!open) return <Button variant="ai" onClick={() => setOpen(true)}><Icon name="sparkle" size={16} />Generate a new version</Button>;
  return (
    <Card title={again ? "Generate a new version" : `Generate the ${year} plan`} icon="sparkle" tone="ai" className="w-full">
      <form onSubmit={send} className="flex flex-col gap-3 text-sm">
        <p className="text-muted">Imperium writes the year, both halves and all four quarters, with a line for every country and division. It takes several minutes, and you can leave this page. Staff see nothing.</p>
        <p className="rounded-lg border border-line bg-surface px-3 py-2 text-ink">Imperium will read all <b>{setup.records}</b> of your records on the Knowledge tab{again ? <>, <b>{setup.records_new}</b> of them new or changed since the last plan was started</> : null}. Records under Sensitive information are never used for the plan.</p>
        {again ? <label className="flex flex-col gap-1 font-medium text-ink">Why a new version?<input required minLength={3} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} className={fieldClass} /></label> : null}
        <label className="flex flex-col gap-1 font-medium text-ink">Your instructions (optional)
          <textarea rows={3} maxLength={4000} value={instructions} onChange={(e) => setInstructions(e.target.value)} className={fieldClass} />
        </label>
        <ErrorNote message={error} />
        <div className="flex gap-2">
          <Button type="submit" variant="ai" disabled={busy}><Icon name="sparkle" size={16} />{busy ? "Starting…" : "Start"}</Button>
          {plan ? <Button type="button" variant="plain" onClick={() => setOpen(false)}>Cancel</Button> : null}
        </div>
      </form>
    </Card>
  );
}

function Decide({ plan, chosen, onDone }: { plan: Plan; chosen: Set<string>; onDone: (p: Plan) => void }) {
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
  const [mode, setMode] = useState<"approve" | "reject" | null>(null);
  const [from, setFrom] = useState(today > `${plan.year}-01-01` ? today : `${plan.year}-01-01`);
  const [comments, setComments] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const all = chosen.size === plan.items.length;

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      onDone(await api.post<Plan>(`/plans/${plan.id}/decide`, {
        decision: mode, seen: plan.updated_at, comments: comments || null,
        ...(mode === "approve" ? { item_ids: [...chosen], effective_on: from } : {}),
      }));
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }

  return (
    <Card title="Your decision" icon="shield" tone="brand">
      {!mode ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button disabled={!chosen.size} onClick={() => setMode("approve")}><Icon name="check" size={16} />{all ? "Approve the whole plan" : `Approve ${chosen.size} selected of ${plan.items.length}`}</Button>
          <Button variant="danger" onClick={() => setMode("reject")}>Reject</Button>
          <p className="basis-full text-sm text-muted sm:basis-auto">Untick a part below to leave it out. After approval this version is locked.</p>
        </div>
      ) : (
        <form onSubmit={send} className="animate-enter flex flex-col gap-3 text-sm">
          {mode === "approve" ? (
            <>
              <p className="text-ink">{all ? `All ${plan.items.length} parts will be approved.` : `${chosen.size} parts will be approved and ${plan.items.length - chosen.size} left out.`} Staff are not told. Then write their tasks on the Employee tasks tab.</p>
              <label className="flex w-52 flex-col gap-1 font-medium text-ink">In force from<input required type="date" min={today} max={`${plan.year}-12-31`} value={from} onChange={(e) => setFrom(e.target.value)} className={fieldClass} /></label>
            </>
          ) : null}
          <label className="flex flex-col gap-1 font-medium text-ink">{mode === "approve" ? "Comments (optional)" : "Why do you reject it?"}
            <textarea required={mode === "reject"} minLength={3} maxLength={2000} rows={2} value={comments} onChange={(e) => setComments(e.target.value)} className={fieldClass} />
          </label>
          <ErrorNote message={error} />
          <div className="flex gap-2">
            <Button type="submit" variant={mode === "approve" ? "primary" : "danger"} disabled={busy}>{mode === "approve" ? "Approve and lock" : "Reject this version"}</Button>
            <Button type="button" variant="plain" onClick={() => { setMode(null); setError(null); }}>Back</Button>
          </div>
        </form>
      )}
    </Card>
  );
}

function Revise({ plan, onDone }: { plan: Plan; onDone: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  if (!open) return <Button variant="plain" onClick={() => setOpen(true)}>Edit as a new version</Button>;
  return (
    <form className="flex w-full flex-wrap items-end gap-2 text-sm" onSubmit={async (e) => {
      e.preventDefault();
      try { onDone((await api.post<{ id: string }>(`/plans/${plan.id}/revise`, { reason })).id); } catch (err) { setError((err as Error).message); }
    }}>
      <label className="flex min-w-64 flex-1 flex-col gap-1 font-medium text-ink">Why do you change it?<input required minLength={3} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} className={fieldClass} /></label>
      <Button type="submit">Make version</Button>
      <Button type="button" variant="plain" onClick={() => setOpen(false)}>Cancel</Button>
      <ErrorNote message={error} />
    </form>
  );
}

function Head({ plan }: { plan: Plan }) {
  const [name, tone] = STATUS[plan.status];
  return (
    <div className="flex flex-col gap-1.5">
      <p className="flex flex-wrap items-center gap-2">
        <b className="font-display text-lg font-semibold text-ink">{plan.version ? `Version ${plan.version}` : `Plan for ${plan.year}`}</b>
        <Badge tone={tone}>{name}</Badge>
        {plan.status === "pending_approval" ? <AiTag status="Draft, only you can see it" /> : null}
      </p>
      {plan.decided_at ? (
        <p className="text-sm text-muted">
          {plan.status === "rejected" ? "Rejected" : "Approved"} by {plan.decided_by_name}, {fmtTime(plan.decided_at)}{plan.effective_on ? `, in force from ${fullDay(plan.effective_on)}` : ""}. This version is locked.
        </p>
      ) : null}
      {plan.decision_note ? <p className="text-sm text-ink">“{plan.decision_note}”</p> : null}
    </div>
  );
}

function Planning({ planId, tasksId, startTab }: { planId: string | null; tasksId: string | null; startTab: string | null }) {
  const me = useMe();
  const founder = me?.role === "founder";
  const [year, setYear] = useState(new Date().getMonth() >= 9 ? thisYear + 1 : thisYear);
  const [tab, setTab] = useState<Tab>(startTab === "tasks" || startTab === "urgent" ? startTab : "plan");
  const [proposal, setProposal] = useState<Proposal | null>(null); // the one a notification points to
  const [period, setPeriod] = useState<(typeof PERIODS)[number]>("");
  const [setup, setSetup] = useState<Setup | null>(null);
  const [rows, setRows] = useState<PlanRow[] | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [left, setLeft] = useState<Set<string>>(new Set()); // parts Bimad unticked
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!founder || !tasksId) return;
    api.get<Proposal>(`/plan-tasks/${tasksId}`).then((p) => {
      setProposal(p);
      if (p.period) setYear(Number(p.period.slice(0, 4)));
      setTab(p.kind === "quarter" ? "tasks" : "urgent");
    }).catch((e: Error) => setError(e.message));
  }, [founder, tasksId]);

  const linked = useRef(planId); // the version a notification points to

  const open = useCallback(async (id: string) => {
    try {
      const p = await api.get<Plan>(`/plans/${id}`);
      setPlan((old) => { if (old?.id !== p.id) setLeft(new Set()); return p; });
      return p;
    } catch (e) { setError((e as Error).message); return null; }
  }, []);
  const loadRows = useCallback(async (y: number) => {
    const r = await api.get<PlanRow[]>(`/plans?year=${y}`);
    setRows(r);
    return r;
  }, []);

  useEffect(() => {
    if (!founder) return;
    let live = true;
    setRows(null); setPlan(null); setSetup(null); setError(null);
    (async () => {
      const wanted = linked.current;
      if (wanted) {
        const p = await open(wanted);
        if (p && live && p.year !== year) { setYear(p.year); return; } // comes back here for that year
      }
      const [s, r] = await Promise.all([api.get<Setup>(`/plans/setup?year=${year}`), loadRows(year)]);
      if (!live) return;
      linked.current = null;
      setSetup(s);
      const first = r.find((x) => x.id === wanted) ?? r.find((x) => ["draft", "failed", "pending_approval"].includes(x.status)) ?? r.find((x) => x.status === "active") ?? r.find((x) => x.status === "approved") ?? r[0];
      if (first && live) await open(first.id);
    })().catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [founder, year, open, loadRows]);

  // While Imperium writes, look again every few seconds.
  const working = !!plan && (plan.writing || (plan.status === "draft" && !plan.error));
  const id = plan?.id;
  useEffect(() => {
    if (!working || !id) return;
    const t = setInterval(() => { void open(id).then((p) => { if (p && !p.writing) void loadRows(p.year); }); }, 5000);
    return () => clearInterval(t);
  }, [working, id, open, loadRows]);

  const chosen = useMemo(() => new Set((plan?.items ?? []).filter((i) => !left.has(i.id)).map((i) => i.id)), [plan, left]);
  const pick = (item: string) => {
    if (!plan) return;
    const next = toggle(plan.items, chosen, item);
    setLeft(new Set(plan.items.filter((i) => !next.has(i.id)).map((i) => i.id)));
  };

  if (me && !founder) return <Card title="Strategic Planning" icon="calendar"><Empty>Only Bimad can open this page.</Empty></Card>;

  const key = period ? `${year}-${period}` : `${year}`;
  const shown = (plan?.items ?? []).filter((i) => i.period === key);
  const done = (p: Plan) => { setPlan(p); void loadRows(p.year); };
  const started = (pid: string) => { setTab("plan"); void open(pid); void loadRows(year); };
  const asks = plan ? plan.questions.length + plan.contradictions.length : 0;
  const noFigures = setup && !setup.figures.length;
  const stuck = plan && !plan.writing && ["failed", "draft"].includes(plan.status);

  return (
    <>
      <PageTitle eyebrow="Executive" sub="The year plan, employee tasks and urgent changes. Only you can see this page."
        actions={
          <select aria-label="Year" value={year} onChange={(e) => { setYear(Number(e.target.value)); if (tab !== "tasks") setTab("plan"); }} className={`${fieldClass} min-h-10`}>
            {YEARS.map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
        }>
        Strategic Planning
      </PageTitle>
      <div className="flex flex-col gap-4">
        <Tabs label="Strategic Planning" value={tab} onChange={setTab} items={[
          ["plan", "Plan"], ["tasks", "Employee tasks"], ["urgent", "Urgent changes"], ["scenarios", "Scenarios"], ["questions", asks ? `Questions (${asks})` : "Questions"], ["versions", "Versions"], ["setup", "Your figures"],
        ]} />
        <ErrorNote message={error} />
        {!rows || !setup ? (error ? null : <Loading />) : null}

        {rows && setup && tab === "plan" ? (
          <>
            {noFigures ? (
              <Card title="Start with your figures" icon="growth" tone="warn">
                <p className="mb-3 text-sm text-ink">Enter the targets you approved, last year&apos;s revenue and your operating costs first. Without them Imperium can only ask you for them.</p>
                <Button onClick={() => setTab("setup")}>Enter your figures</Button>
              </Card>
            ) : null}
            {plan ? (
              <div className="flex flex-wrap items-start justify-between gap-3">
                <Head plan={plan} />
                <div className="flex flex-wrap justify-end gap-2">
                  {plan.version && !["pending_approval"].includes(plan.status) ? <Revise plan={plan} onDone={started} /> : null}
                  {!working && !stuck ? <Generate key={plan.id} year={year} plan={plan} setup={setup} onStarted={started} /> : null}
                </div>
              </div>
            ) : <Generate key={year} year={year} plan={null} setup={setup} onStarted={started} />}
            {plan && working ? (
              <Card title={plan.status === "draft" ? "Imperium is writing the plan" : "Imperium is rewriting a part"} icon="sparkle" tone="ai">
                <p role="status" className="flex flex-wrap items-center gap-2 text-sm text-ink">
                  <AiTag status="Working" running />{plan.status === "draft" ? `${plan.parts_written} of ${PARTS_IN_PLAN} parts are written. You get a notification when it is ready.` : "The rest of the plan can be read meanwhile. You can decide when it is finished."}
                </p>
              </Card>
            ) : null}
            {plan && stuck ? (
              <Card title="The plan is not finished" icon="alert" tone="risk">
                <p className="mb-3 text-sm text-ink">{plan.error ?? "Writing was interrupted."} {plan.parts_written} of {PARTS_IN_PLAN} parts are written and kept.</p>
                <Button variant="ai" onClick={async () => {
                  setError(null);
                  try { started((await api.post<{ id: string }>(`/plans/${plan.id}/continue`)).id); } catch (e) { setError((e as Error).message); }
                }}><Icon name="sparkle" size={16} />Continue writing</Button>
              </Card>
            ) : null}
            {plan?.status === "pending_approval" && !working ? <Decide key={plan.id} plan={plan} chosen={chosen} onDone={done} /> : null}
            {plan?.checks.length ? (
              <Card title="Targets that do not add up" icon="alert" tone="warn">
                <ul className="flex flex-col gap-1 text-sm text-ink">{plan.checks.map((c) => <li key={c}>{c}</li>)}</ul>
              </Card>
            ) : null}
            {plan?.items.length ? (
              <>
                <div className="flex flex-wrap items-center gap-3">
                  <Tabs label="Period" value={period} onChange={setPeriod} items={PERIODS.map((p) => [p, p || "Year"])} />
                  <span className="text-sm text-muted">{periodMonths(key)}</span>
                </div>
                {shown.length ? shown.map((i) => (
                  <PlanPart key={i.id} item={i} plan={plan} team={setup.team} chosen={chosen.has(i.id)} onToggle={() => pick(i.id)}
                    onSaved={done} onStarted={() => void open(plan.id)} startOpen={i.kind === "strategy"} />
                )) : <Empty>This period is not written yet.</Empty>}
              </>
            ) : null}
          </>
        ) : null}

        {setup && tab === "tasks" ? <PlanTasks key={`${year}${proposal?.id ?? ""}`} year={year} team={setup.team} first={proposal} /> : null}
        {setup && tab === "urgent" ? <PlanUrgent key={proposal?.id ?? ""} team={setup.team} first={proposal} /> : null}
        {rows && setup && tab === "scenarios" ? (plan ? <PlanScenarios plan={plan} /> : <Empty>Generate the plan first.</Empty>) : null}
        {rows && setup && tab === "questions" ? (
          plan ? (
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="Only you can answer these" icon="notebook">
                {plan.questions.length ? <ol className="flex list-decimal flex-col gap-2.5 pl-5 text-sm text-ink">{plan.questions.map((q) => <li key={q}>{q}</li>)}</ol> : <Empty>No open questions.</Empty>}
                <p className="mt-4 text-sm text-muted">Record an answer under Corporate Brain, Knowledge, or put it in the instructions when you generate a new version.</p>
              </Card>
              <Card title="Records that disagree" icon="alert">
                {plan.contradictions.length ? (
                  <ul className="flex flex-col gap-4 text-sm">
                    {plan.contradictions.map((c) => (
                      <li key={c.what}><p className="mb-2 text-ink">{c.what}</p><Sources rows={c.sources.map((s) => plan.sources[s]).filter(Boolean)} /></li>
                    ))}
                  </ul>
                ) : <Empty>None found.</Empty>}
              </Card>
            </div>
          ) : <Empty>Generate the plan first.</Empty>
        ) : null}
        {rows && setup && tab === "versions" ? <PlanVersions rows={rows} plan={plan} onOpen={(v) => { void open(v); setTab("plan"); }} /> : null}
        {setup && tab === "setup" ? <PlanSetup key={setup.year} setup={setup} onSaved={setSetup} /> : null}
      </div>
    </>
  );
}

function FromLink() {
  const q = useSearchParams();
  return <Planning key={q.toString()} planId={q.get("plan")} tasksId={q.get("tasks")} startTab={q.get("tab")} />;
}

export default function PlanningPage() {
  return <Suspense fallback={<Loading />}><FromLink /></Suspense>;
}
