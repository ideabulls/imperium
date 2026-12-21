"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Bar, Ring, StackBar, type Signal } from "@/components/charts";
import { ErrorNote } from "@/components/form";
import { Icon, type IconName } from "@/components/icons";
import { CountUp, KpiTile } from "@/components/kpi";
import { AiTag, Badge, Card, Empty, PageSkeleton, type BadgeTone } from "@/components/ui";
import { api } from "@/lib/api";
import { CATEGORY, HEALTH, money, tag, type Initiative } from "@/lib/strategy";
import { fmtDay } from "@/lib/tasks";

type Radar = {
  day: string;
  working_day: boolean;
  checkins: { submitted: number; late: number; expected: number };
  instructions: { released: number; read: number; drafts: number };
  tasks: { open: number; overdue: number; blocked: number; pushed_back: number; to_verify: number; verified_7d: number };
  escalations: Record<string, number>;
  top_escalations: { id: string; level: number; title: string; person: string | null; record_type: string | null; record_id: string | null }[];
  queue_pending: number;
  brief_status: string | null;
  brief_headline: string | null;
  commitments: { done: number; open: number; total: number; people: number };
  ai: { spent: number; cap: number };
  away_today: string[];
};
type Row = { user_id: string; full_name: string; checkin_id: string | null; status: string; late: boolean; answered: number; questions: number };
type KR = { id: string; title: string; status: string; progress: number | null };
type Objective = { id: string; quarter: string; title: string; owner_name: string | null; status: string; key_results: KR[]; tasks_open: number; tasks_done: number };
type Sales = { summary: { waiting_approval: number; approved_not_pushed: number; to_validate: number; researched_7d: number; pushed_7d: number; by_priority: Record<string, number> }; settings: { enabled?: boolean } & Record<string, unknown> };
type Draft = { id: string; capability_key: string; title: string };

const STATUS: Record<string, [string, BadgeTone]> = {
  submitted: ["Submitted", "ok"],
  open: ["Not yet", "neutral"],
  missed: ["Missed", "risk"],
  none: ["No check-in", "neutral"],
};
// Categories that grow the business are shown first and marked as growth.
const GROWTH = new Set(["new_business", "growth_opportunity", "revenue_improvement", "customer_acquisition", "strategic_partnership"]);
const HEALTH_TONE: Record<string, BadgeTone> = { on_track: "ok", at_risk: "warn", failing: "risk" };
const KR_TONE: Record<string, Signal> = { on_track: "ok", done: "ok", at_risk: "warn", off_track: "risk" };

// The brief's real state from the records; nothing here is simulated.
const BRIEF_STATE: Record<string, [string, boolean]> = {
  running: ["Preparing now", true],
  ready: ["Ready for your review", false],
  reviewed: ["Reviewed", false],
  failed: ["Not prepared", false],
};

function greeting() {
  const h = Number(new Date().toLocaleString("en-GB", { timeZone: "Africa/Lagos", hour: "2-digit", hour12: false }));
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

const pct = (a: number, b: number) => (b ? (100 * a) / b : 0);

// Company health signals. Thresholds approved with the UI plan (21 Dec 2026).
function signals(r: Radar): { label: string; value: string; tone: Signal; note: string; href: string }[] {
  const ci = pct(r.checkins.submitted, r.checkins.expected);
  const reads = pct(r.instructions.read, r.instructions.released);
  const overdue = pct(r.tasks.overdue, r.tasks.open);
  const ai = pct(r.ai.spent, r.ai.cap);
  const l2 = r.escalations.L2 ?? 0;
  const l3 = r.escalations.L3 ?? 0;
  const rate = (v: number): Signal => (v >= 100 ? "ok" : v >= 80 ? "warn" : "risk");
  return [
    {
      label: "Check-ins",
      value: r.checkins.expected ? `${Math.round(ci)}%` : "None due",
      tone: r.checkins.expected ? rate(ci) : "neutral",
      note: `${r.checkins.submitted} of ${r.checkins.expected} in`,
      href: "/radar#checkins",
    },
    {
      label: "Instructions read",
      value: r.instructions.released ? `${Math.round(reads)}%` : "None sent",
      tone: r.instructions.released ? rate(reads) : "neutral",
      note: `${r.instructions.read} of ${r.instructions.released} read`,
      href: "/instructions",
    },
    {
      label: "Overdue work",
      value: `${Math.round(overdue)}%`,
      tone: overdue <= 10 ? "ok" : overdue <= 25 ? "warn" : "risk",
      note: `${r.tasks.overdue} of ${r.tasks.open} open tasks`,
      href: "/tasks",
    },
    {
      label: "Escalations",
      value: l3 ? `L3 × ${l3}` : l2 ? `L2 × ${l2}` : "Clear",
      tone: l3 ? "risk" : l2 ? "warn" : "ok",
      note: l3 || l2 ? "Needs your attention" : "Nothing at L2 or L3",
      href: "/escalations",
    },
    {
      label: "AI budget",
      value: `${Math.round(ai)}%`,
      tone: ai < 70 ? "ok" : ai < 90 ? "warn" : "risk",
      note: `USD ${r.ai.spent.toFixed(2)} of ${r.ai.cap.toFixed(0)}`,
      href: "/settings",
    },
  ];
}

const DOT: Record<Signal, string> = { ok: "bg-ok-fill", warn: "bg-warn-fill", risk: "bg-risk-fill", neutral: "bg-muted", brand: "bg-brand", ai: "bg-ai-fill" };
const SIGNAL_WORD: Record<Signal, string> = { ok: "Healthy", warn: "Watch", risk: "Act", neutral: "—", brand: "", ai: "" };

function UrgentChip({ n, label, href, icon, tone }: { n: number; label: string; href: string; icon: IconName; tone: "risk" | "brand" | "warn" }) {
  const on = n > 0;
  const look = !on
    ? "border-line/80 bg-surface/80 text-muted"
    : tone === "risk"
      ? "border-risk/30 bg-risk/10 text-risk"
      : tone === "warn"
        ? "border-warn/30 bg-warn/10 text-warn"
        : "border-brand/30 bg-brand/10 text-brand";
  return (
    <Link href={href} className={`inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-sm font-medium shadow-card transition-transform hover:-translate-y-0.5 ${look}`}>
      <Icon name={icon} size={16} />
      <span className="font-display font-bold tabular-nums">{n}</span>
      {label}
    </Link>
  );
}

function SectionTitle({ eyebrow, title, action }: { eyebrow: string; title: string; action?: React.ReactNode }) {
  return (
    <div className="mb-3 flex items-end justify-between gap-3">
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-brand">{eyebrow}</p>
        <h2 className="font-display text-base font-bold text-ink md:text-lg">{title}</h2>
      </div>
      <div className="shrink-0 whitespace-nowrap">{action}</div>
    </div>
  );
}

function InitiativeCard({ i }: { i: Initiative }) {
  const hl = (HEALTH[i.health] ?? [i.health])[0];
  const growth = GROWTH.has(i.category);
  const benefit = money(i.benefit_amount, i.benefit_currency);
  const total = i.open_tasks;
  return (
    <Link
      href={`/strategy?id=${i.id}`}
      className="group relative flex h-full flex-col overflow-hidden rounded-2xl border border-line/80 bg-surface/95 p-4 shadow-card transition-[transform,box-shadow] duration-200 hover:-translate-y-0.5 hover:shadow-lift"
    >
      <span className={`absolute inset-y-0 left-0 w-1 ${growth ? "bg-imperium" : "bg-line"}`} aria-hidden="true" />
      <div className="mb-2 flex flex-wrap items-center gap-2 pl-1">
        <span className="text-xs font-semibold text-muted">{tag(i.number)}</span>
        <Badge tone={growth ? "brand" : "neutral"} dot={false}>{CATEGORY[i.category] ?? i.category}</Badge>
        <span className="ml-auto"><Badge tone={HEALTH_TONE[i.health] ?? "neutral"}>{hl}</Badge></span>
      </div>
      <p className="pl-1 font-display text-[15px] font-semibold leading-snug text-ink">{i.title}</p>
      <p className="mt-1 line-clamp-1 pl-1 text-xs text-muted">Objective: {i.objective_title}</p>
      <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 pl-1 text-xs">
        <div>
          <dt className="text-muted">Expected benefit</dt>
          <dd className="font-semibold text-ink">{benefit ?? "Not set"}</dd>
        </div>
        <div>
          <dt className="text-muted">Next review</dt>
          <dd className="font-semibold text-ink">{fmtDay(i.review_on)}</dd>
        </div>
        <div>
          <dt className="text-muted">Lead</dt>
          <dd className="truncate font-semibold text-ink">{i.lead_name}</dd>
        </div>
        <div>
          <dt className="text-muted">Open tasks</dt>
          <dd className="font-semibold text-ink">
            {total}
            {i.overdue_tasks ? <span className="text-risk"> · {i.overdue_tasks} overdue</span> : null}
          </dd>
        </div>
      </dl>
    </Link>
  );
}

function ObjectiveRow({ o }: { o: Objective }) {
  const measured = o.key_results.filter((k) => k.progress !== null);
  const avg = measured.length ? measured.reduce((s, k) => s + (k.progress ?? 0), 0) / measured.length : null;
  const worst = o.key_results.some((k) => k.status === "off_track") ? "risk" : o.key_results.some((k) => k.status === "at_risk") ? "warn" : "ok";
  return (
    <li>
      <Link href="/objectives" className="flex items-center gap-3 rounded-xl px-2 py-2.5 transition-colors hover:bg-raised">
        <Ring pct={avg ?? 0} tone={avg === null ? "neutral" : (worst as Signal)} size={44} stroke={5} label={`Average key result progress ${avg === null ? "not measured" : `${Math.round(avg)}%`}`}>
          <span className="text-[11px] font-bold tabular-nums text-ink">{avg === null ? "—" : `${Math.round(avg)}%`}</span>
        </Ring>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-semibold text-ink">{o.title}</span>
          <span className="flex flex-wrap gap-x-2 text-xs text-muted">
            {o.owner_name ? <span>{o.owner_name}</span> : null}
            <span>{o.key_results.length} key results</span>
            <span>{o.tasks_done} of {o.tasks_open + o.tasks_done} tasks done</span>
          </span>
        </span>
        <span className="hidden gap-1 sm:flex" aria-hidden="true">
          {o.key_results.slice(0, 5).map((k) => (
            <span key={k.id} title={k.title} className={`h-2 w-2 rounded-full ${DOT[KR_TONE[k.status] ?? "neutral"]}`} />
          ))}
        </span>
      </Link>
    </li>
  );
}

export default function RadarPage() {
  const me = useMe();
  const [r, setR] = useState<Radar | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [inits, setInits] = useState<Initiative[] | null>(null);
  const [objectives, setObjectives] = useState<Objective[] | null>(null);
  const [sales, setSales] = useState<Sales | null>(null);
  const [proposals, setProposals] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<Radar>("/radar").then(setR).catch((e: Error) => setError(e.message));
    api.get<Row[]>("/checkins/overview").then(setRows).catch(() => null);
    api.get<Initiative[]>("/strategy/initiatives?status=open").then(setInits).catch(() => setInits([]));
    api.get<Objective[]>("/objectives").then(setObjectives).catch(() => setObjectives([]));
    api.get<Sales>("/sales/summary").then(setSales).catch(() => null);
    api.get<Draft[]>("/queue").then((d) => setProposals(d.filter((x) => x.capability_key === "strategy.propose").length)).catch(() => null);
  }, []);
  if (!r) return error ? <ErrorNote message={error} /> : <PageSkeleton />;

  const esc = (l: number) => r.escalations[`L${l}`] ?? 0;
  const high = esc(2) + esc(3);
  const [briefLabel, briefRunning] = BRIEF_STATE[r.brief_status ?? ""] ?? ["Prepared at 10:30 WAT", false];
  const active = (inits ?? []).filter((i) => i.status === "active" || i.status === "paused");
  const ordered = [...active].sort((a, b) => Number(GROWTH.has(b.category)) - Number(GROWTH.has(a.category)));
  const growthCount = active.filter((i) => GROWTH.has(i.category)).length;
  const counts = { submitted: 0, open: 0, missed: 0 };
  rows.forEach((x) => {
    if (x.status in counts) counts[x.status as keyof typeof counts] += 1;
  });
  const firstName = me?.full_name.split(" ")[0] ?? "";

  return (
    <div className="flex flex-col gap-6">
      {/* Command strip */}
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-brand">
            Company Radar · {fmtDay(r.day)}
            {r.working_day ? "" : " · not a working day"}
          </p>
          <h1 className="mt-1 font-display text-[28px] font-bold tracking-tight text-ink md:text-[32px]">
            {greeting()}
            {firstName ? `, ${firstName}` : ""}
          </h1>
        </div>
        <div className="flex flex-wrap gap-2">
          <UrgentChip n={r.queue_pending} label="to approve" href="/queue" icon="shield" tone="brand" />
          <UrgentChip n={high} label="at L2–L3" href="/escalations" icon="alert" tone="risk" />
          <UrgentChip n={r.tasks.overdue} label="overdue" href="/tasks" icon="tasks" tone="risk" />
        </div>
      </header>

      {/* Chairman Brief hero */}
      <Link
        href="/brief"
        className="bg-executive group relative block overflow-hidden rounded-3xl p-6 text-white shadow-lift ring-1 ring-white/10 transition-transform duration-200 hover:-translate-y-0.5 md:p-8"
      >
        <span className="bg-imperium absolute inset-x-0 top-0 h-[3px]" aria-hidden="true" />
        <div className="pointer-events-none absolute -right-20 -top-24 h-72 w-72 rounded-full bg-[#7956f3]/25 blur-3xl" aria-hidden="true" />
        <div className="relative flex flex-wrap items-center gap-3">
          <span className="text-[11px] font-semibold uppercase tracking-[0.18em] text-white/60">Chairman Brief</span>
          <AiTag status={briefLabel} running={briefRunning} onDark />
        </div>
        <p className="relative mt-3 max-w-3xl font-display text-xl font-semibold leading-snug md:text-2xl">
          {r.brief_headline ?? (r.brief_status === "running" ? "Imperium is reading today's check-ins and task records." : "Today's brief is prepared at 10:30 WAT from the check-ins and task records.")}
        </p>
        <span className="relative mt-5 inline-flex items-center gap-2 rounded-lg bg-white/10 px-3 py-2 text-sm font-semibold ring-1 ring-white/15 transition-colors group-hover:bg-white/15">
          {r.brief_headline ? "Open the brief" : "Go to the brief"}
          <Icon name="arrowRight" size={16} />
        </span>
      </Link>

      {/* Growth engine */}
      <section aria-labelledby="growth">
        <SectionTitle
          eyebrow="Growth"
          title={`Active initiatives${active.length ? ` · ${growthCount} growth, ${active.length - growthCount} other` : ""}`}
          action={<Link href="/strategy" className="text-sm font-medium text-brand hover:underline">All strategy</Link>}
        />
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="lg:col-span-2">
            {inits === null ? (
              <div className="grid gap-3 sm:grid-cols-2">{[0, 1].map((k) => <div key={k} className="skeleton h-44" />)}</div>
            ) : ordered.length ? (
              <ul className="grid gap-3 sm:grid-cols-2">
                {ordered.slice(0, 4).map((i) => (
                  <li key={i.id}><InitiativeCard i={i} /></li>
                ))}
              </ul>
            ) : (
              <div className="flex h-full min-h-40 flex-col items-start justify-center gap-2 rounded-2xl border border-dashed border-line bg-surface/60 p-5">
                <p className="font-display font-semibold text-ink">No active initiatives yet</p>
                <p className="text-sm text-muted">Approved strategies become initiatives with a lead, tasks and measures.</p>
                <Link href="/strategy" className="text-sm font-semibold text-brand hover:underline">Ask for strategies</Link>
              </div>
            )}
            {ordered.length > 4 ? <p className="mt-2 text-xs text-muted">{ordered.length - 4} more on the Strategy page.</p> : null}
          </div>
          <Card title="Business opportunities" icon="growth" tone="brand" action={<Link href="/sales" className="text-brand hover:underline">Sales</Link>}>
            {sales ? (
              <div className="flex flex-col gap-3">
                <div className="grid grid-cols-2 gap-2">
                  <Link href="/sales" className="rounded-xl bg-brand/10 p-3 transition-colors hover:bg-brand/15">
                    <p className="font-display text-2xl font-bold tabular-nums text-brand"><CountUp value={sales.summary.waiting_approval} /></p>
                    <p className="text-xs font-medium text-muted">Prospects waiting for you</p>
                  </Link>
                  <div className="rounded-xl bg-raised p-3">
                    <p className="font-display text-2xl font-bold tabular-nums text-ink"><CountUp value={sales.summary.pushed_7d} /></p>
                    <p className="text-xs font-medium text-muted">Pushed to the CRM, 7 days</p>
                  </div>
                </div>
                <ul className="flex flex-col gap-1.5 text-sm">
                  <li className="flex justify-between"><span className="text-muted">Researched, 7 days</span><span className="font-semibold tabular-nums">{sales.summary.researched_7d}</span></li>
                  <li className="flex justify-between"><span className="text-muted">Approved, not yet in CRM</span><span className="font-semibold tabular-nums">{sales.summary.approved_not_pushed}</span></li>
                  <li className="flex justify-between"><span className="text-muted">For validation</span><span className="font-semibold tabular-nums">{sales.summary.to_validate}</span></li>
                </ul>
                {proposals ? (
                  <Link href="/queue" className="flex items-center justify-between rounded-xl border border-ai/25 bg-ai/10 px-3 py-2 text-sm font-medium text-ai">
                    {proposals} strategy proposal{proposals === 1 ? "" : "s"} to approve
                    <Icon name="arrowRight" size={16} />
                  </Link>
                ) : null}
              </div>
            ) : (
              <Empty>Sales Intelligence has no figures yet.</Empty>
            )}
          </Card>
        </div>
      </section>

      {/* Strategic objectives */}
      <Card title="Strategic objectives this quarter" icon="flag" action={<Link href="/objectives" className="text-brand hover:underline">Objectives</Link>}>
        {objectives === null ? (
          <div className="skeleton h-24" />
        ) : objectives.length ? (
          <ul className="grid gap-x-6 md:grid-cols-2">
            {objectives.map((o) => <ObjectiveRow key={o.id} o={o} />)}
          </ul>
        ) : (
          <Empty>No objectives for this quarter yet.</Empty>
        )}
      </Card>

      {/* Operating numbers */}
      <section aria-label="Today in numbers">
        <SectionTitle eyebrow="Operations" title="Today in numbers" />
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <KpiTile label="Check-ins received" value={r.checkins.submitted} of={r.checkins.expected} icon="sunrise" tone={r.checkins.submitted < r.checkins.expected ? "warn" : "ok"} href="/radar#checkins" />
          <KpiTile label="Waiting in the Queue" value={r.queue_pending} icon="shield" tone={r.queue_pending ? "brand" : "neutral"} href="/queue" />
          <KpiTile label="Instructions read" value={r.instructions.read} of={r.instructions.released} icon="clipboard" href="/instructions" />
          <KpiTile label="Escalations at L2–L3" value={high} icon="alert" tone={high ? "risk" : "neutral"} href="/escalations" />
          <KpiTile label="Open tasks" value={r.tasks.open} icon="tasks" href="/tasks" />
          <KpiTile label="Overdue" value={r.tasks.overdue} icon="calendar" tone={r.tasks.overdue ? "risk" : "neutral"} href="/tasks" />
          <KpiTile label="Blocked" value={r.tasks.blocked} icon="close" tone={r.tasks.blocked ? "risk" : "neutral"} href="/tasks" />
          <KpiTile label="Done, to verify" value={r.tasks.to_verify} icon="check" tone={r.tasks.to_verify ? "brand" : "neutral"} href="/tasks" />
        </div>
      </section>

      {/* Company health */}
      <Card title="Company health" icon="radar">
        <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
          {signals(r).map((s) => (
            <li key={s.label}>
              <Link href={s.href} className="block h-full rounded-xl border border-line/70 bg-raised/50 p-3 transition-colors hover:bg-raised">
                <span className="flex items-center gap-2 text-xs font-medium text-muted">
                  <span className={`h-2.5 w-2.5 rounded-full ${DOT[s.tone]} ${s.tone === "risk" ? "shadow-[0_0_0_4px_rgb(239_68_68/0.15)]" : ""}`} aria-hidden="true" />
                  {s.label}
                </span>
                <span className="mt-1.5 block font-display text-lg font-bold text-ink">{s.value}</span>
                <span className="block text-xs text-muted">{SIGNAL_WORD[s.tone] ? `${SIGNAL_WORD[s.tone]} · ` : ""}{s.note}</span>
              </Link>
            </li>
          ))}
        </ul>
      </Card>

      <div className="grid gap-4 lg:grid-cols-5">
        <div className="flex flex-col gap-4 lg:col-span-3">
          {r.top_escalations.length ? (
            <Card title="Needs you (L2 and L3)" icon="alert" tone="risk">
              <ul className="flex flex-col gap-2 text-sm">
                {r.top_escalations.map((e) => (
                  <li key={e.id} className="flex items-start gap-3 rounded-xl bg-raised/60 px-3 py-2.5">
                    <Badge tone={e.level >= 3 ? "solid-risk" : "risk"} dot={false}>L{e.level}</Badge>
                    <span className="min-w-0 flex-1">
                      {e.record_type === "task" && e.record_id ? (
                        <Link className="font-medium text-ink hover:underline" href={`/tasks/${e.record_id}`}>{e.title}</Link>
                      ) : (
                        <span className="font-medium text-ink">{e.title}</span>
                      )}
                      {e.person ? <span className="block text-xs text-muted">{e.person}</span> : null}
                    </span>
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
          <div id="checkins" className="scroll-mt-24">
            <Card title={`Check-ins today · ${r.checkins.submitted} of ${r.checkins.expected}`} icon="sunrise">
              {rows.length === 0 ? (
                <Empty>No staff accounts yet. Add them under People.</Empty>
              ) : (
                <>
                  <StackBar
                    className="mb-3 h-2"
                    parts={[
                      { value: counts.submitted, tone: "ok", label: "Submitted" },
                      { value: counts.open, tone: "neutral", label: "Not yet" },
                      { value: counts.missed, tone: "risk", label: "Missed" },
                    ]}
                  />
                  <ul className="divide-y divide-line/70 text-sm">
                    {rows.map((x) => {
                      const [label, tone] = STATUS[x.status] ?? [x.status, "neutral" as BadgeTone];
                      return (
                        <li key={x.user_id} className="flex items-center gap-3 py-2.5">
                          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-raised text-xs font-semibold text-ink">
                            {x.full_name.slice(0, 1)}
                          </span>
                          <span className="min-w-0 flex-1">
                            <span className="block font-medium text-ink">{x.full_name}</span>
                            {x.questions ? <Bar pct={pct(x.answered, x.questions)} tone={x.status === "submitted" ? "ok" : "brand"} className="mt-1 h-1" /> : null}
                          </span>
                          <Badge tone={tone}>{label}{x.late ? " (late)" : ""}</Badge>
                          {x.checkin_id && x.status !== "none" ? (
                            <Link className="w-10 text-right text-xs font-semibold text-brand hover:underline" href={`/checkins/${x.checkin_id}`}>
                              {x.answered}/{x.questions}
                            </Link>
                          ) : (
                            <span className="w-10" />
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </>
              )}
            </Card>
          </div>
        </div>
        <div className="flex flex-col gap-4 lg:col-span-2">
          <Card title="AI this month" icon="sparkle" tone="ai">
            <div className="flex items-center gap-4">
              <Ring pct={pct(r.ai.spent, r.ai.cap)} tone="ai" size={72} stroke={7} label={`AI spend ${Math.round(pct(r.ai.spent, r.ai.cap))}% of the monthly cap`}>
                <span className="text-sm font-bold tabular-nums text-ink">{Math.round(pct(r.ai.spent, r.ai.cap))}%</span>
              </Ring>
              <div>
                <p className="font-display text-xl font-bold tabular-nums text-ink">USD <CountUp value={r.ai.spent} decimals={2} /></p>
                <p className="text-xs text-muted">of the USD {r.ai.cap.toFixed(0)} monthly cap</p>
              </div>
            </div>
          </Card>
          {r.commitments.total ? (
            <Card title="This week's commitments" icon="week" action={<Link href="/week" className="text-brand hover:underline">Team week</Link>}>
              <p className="mb-2 text-sm text-ink">
                <span className="font-display text-xl font-bold tabular-nums">{r.commitments.done}</span>
                <span className="text-muted"> of {r.commitments.total} done · {r.commitments.people} people set them</span>
              </p>
              <Bar pct={pct(r.commitments.done, r.commitments.total)} tone="ok" className="h-2" label="Commitments done" />
            </Card>
          ) : null}
          {r.away_today.length ? (
            <Card title="Away today" icon="calendar">
              <ul className="flex flex-wrap gap-2">
                {r.away_today.map((n) => <li key={n}><Badge>{n}</Badge></li>)}
              </ul>
            </Card>
          ) : null}
        </div>
      </div>
    </div>
  );
}
