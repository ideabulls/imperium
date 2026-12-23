"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Button, ErrorNote } from "@/components/form";
import { IntelligenceNote } from "@/components/intelligence-note";
import { Icon, type IconName } from "@/components/icons";
import { AiTag, Card, Empty, PageSkeleton, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDay, fmtTime } from "@/lib/tasks";

type Item = { text: string; person: string | null };
type Section = { key: string; title: string; items: Item[] };
type Brief = {
  day: string;
  status: string;
  mode: "ai" | "rules";
  headline: string | null;
  sections: Section[];
  rules_sections: Section[];
  ai_note: string | null;
  runs: number;
  cost_usd: number;
  generated_at: string | null;
  reviewed_at: string | null;
};
type Page = { day: string; brief: Brief | null; pending_proposals: number; ai_available: boolean; month_spent_usd: number; month_cap_usd: number;
  sales: { enabled: boolean; waiting_approval: number; approved_not_pushed: number; to_validate: number; researched_7d: number; pushed_7d: number; by_priority: Record<string, number> } | null };

type Tone = "brand" | "risk" | "warn" | "default";
const TONE: Record<string, [Tone, IconName]> = {
  decisions: ["brand", "flag"],
  blocked: ["risk", "close"],
  overdue: ["risk", "calendar"],
  risks: ["warn", "alert"],
  missed: ["warn", "sunrise"],
};
const BAR: Record<Tone, string> = { brand: "bg-brand", risk: "bg-risk-fill", warn: "bg-warn-fill", default: "bg-line" };
const ICON: Record<Tone, string> = { brand: "bg-brand/10 text-brand", risk: "bg-risk/10 text-risk", warn: "bg-warn/10 text-warn", default: "bg-raised text-muted" };

function Sections({ sections, single = false }: { sections: Section[]; single?: boolean }) {
  return (
    <div className={`grid gap-4 ${single ? "" : "md:grid-cols-2"}`}>
      {sections.map((s, n) => {
        const [tone, icon] = TONE[s.key] ?? (["default", "notebook"] as [Tone, IconName]);
        return (
          <section
            key={s.key}
            style={{ animationDelay: `${Math.min(n, 8) * 40}ms` }}
            className={`relative animate-enter overflow-hidden rounded-2xl border border-line/80 bg-surface/95 p-5 pl-6 shadow-card ${!single && s.items.length > 4 ? "md:col-span-2" : ""}`}
          >
            <span className={`absolute inset-y-0 left-0 w-1 ${BAR[tone]}`} aria-hidden="true" />
            <h2 className="mb-3 flex items-center gap-2.5 font-display text-[15px] font-semibold text-ink">
              <span className={`inline-flex h-7 w-7 items-center justify-center rounded-lg ${ICON[tone]}`}>
                <Icon name={icon} size={16} />
              </span>
              {s.title}
              <span className="ml-auto rounded-full bg-raised px-2 text-xs font-semibold tabular-nums text-muted">{s.items.length}</span>
            </h2>
            <ul className="flex flex-col gap-2.5 text-sm leading-relaxed text-ink">
              {s.items.map((i, k) => (
                <li key={k} className="flex gap-2.5">
                  <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-muted/50" aria-hidden="true" />
                  <span>
                    {i.person ? <span className="mr-1.5 inline-flex rounded-md bg-raised px-1.5 py-px text-xs font-semibold text-ink">{i.person}</span> : null}
                    {i.text}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

// The facts from the records, opened beside the brief instead of pushing the page down.
function RulesDrawer({ sections, onClose }: { sections: Section[]; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  // Rendered at the end of <body> so it sits above the sidebar and the page.
  return createPortal(
    <div className="fixed inset-0 z-[60]" role="dialog" aria-modal="true" aria-label="Facts from the records">
      <button className="absolute inset-0 bg-navy/50 backdrop-blur-[2px]" aria-label="Close" onClick={onClose} />
      <aside className="absolute inset-y-0 right-0 flex w-full max-w-xl animate-enter flex-col bg-canvas shadow-pop">
        <header className="flex items-center justify-between border-b border-line px-5 py-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted">Rules check</p>
            <h2 className="font-display text-lg font-bold text-ink">Facts from the records</h2>
          </div>
          <button onClick={onClose} autoFocus className="rounded-lg p-2 text-muted hover:bg-raised hover:text-ink" aria-label="Close">
            <Icon name="close" size={20} />
          </button>
        </header>
        <div className="flex-1 overflow-y-auto p-5">
          <p className="mb-4 text-sm text-muted">Compare these with the brief above: they are counted directly from check-ins and tasks, without AI.</p>
          <Sections sections={sections} single />
        </div>
      </aside>
    </div>,
    document.body,
  );
}

export default function BriefPage() {
  const [p, setP] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showRules, setShowRules] = useState(false);
  const load = useCallback(() => {
    // The link in an email names its day, so an older email opens its own brief.
    const day = new URLSearchParams(window.location.search).get("day");
    api.get<Page>(day ? `/brief?day=${encodeURIComponent(day)}` : "/brief").then(setP).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (p?.brief?.status !== "running") return;
    const t = setInterval(load, 8000);
    return () => clearInterval(t);
  }, [p?.brief?.status, load]);

  async function act(path: string) {
    setError(null);
    try {
      setP(await api.post<Page>(path));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (!p) return error ? <ErrorNote message={error} /> : <PageSkeleton />;
  const b = p.brief;
  const today = p.day === new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
  const spentPct = p.month_cap_usd ? Math.min(100, (100 * p.month_spent_usd) / p.month_cap_usd) : 0;
  return (
    <>
      <PageTitle eyebrow={fmtDay(p.day)} sub="Prepared at 10:30 WAT from the check-ins and task records.">Chairman Brief</PageTitle>
      <div className="flex flex-col gap-5">
        <ErrorNote message={error} />
        {!today ? <p className="text-sm text-muted">This is an earlier brief. <a href="/brief" className="font-medium text-brand hover:underline">Open today&apos;s brief</a></p> : null}
        {!b && !today ? (
          <Card title="No brief" icon="crown"><Empty>No brief was prepared on this day.</Empty></Card>
        ) : !b ? (
          <Card title="Not ready yet" icon="crown">
            <Empty>The brief is prepared at 10:30 WAT on working days. You can also prepare it now.</Empty>
            <Button variant="ai" className="mt-4" onClick={() => act("/brief/run")}>
              <Icon name="sparkle" size={16} />
              Prepare brief now
            </Button>
          </Card>
        ) : b.status === "running" ? (
          <section className="bg-executive relative overflow-hidden rounded-3xl p-6 text-white shadow-lift ring-1 ring-white/10 md:p-8">
            <span className="bg-imperium absolute inset-x-0 top-0 h-[3px]" aria-hidden="true" />
            <AiTag status="Preparing now" running onDark />
            <p className="mt-3 font-display text-xl font-semibold">Reading today&apos;s check-ins and tasks.</p>
            <p className="mt-1 text-sm text-white/70">This takes about a minute. This page refreshes itself until the brief is ready.</p>
          </section>
        ) : (
          <>
            <section className="bg-executive relative overflow-hidden rounded-3xl p-6 text-white shadow-lift ring-1 ring-white/10 md:p-8">
              <span className={`absolute inset-x-0 top-0 h-[3px] ${b.mode === "ai" ? "bg-imperium" : "bg-white/30"}`} aria-hidden="true" />
              <div className="pointer-events-none absolute -right-24 -top-24 h-72 w-72 rounded-full bg-[#7956f3]/25 blur-3xl" aria-hidden="true" />
              <div className="relative flex flex-wrap items-center gap-2">
                {b.mode === "ai" ? (
                  <AiTag status={b.status === "reviewed" ? "Written · reviewed" : "Written · awaiting your review"} onDark />
                ) : (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-2 py-0.5 text-xs font-medium ring-1 ring-inset ring-white/20">
                    <Icon name="notebook" size={12} />
                    Rules only
                  </span>
                )}
                {b.status === "reviewed" ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-[#10b981]/20 px-2 py-0.5 text-xs font-semibold text-[#6ee7b7] ring-1 ring-inset ring-[#10b981]/30">
                    <Icon name="check" size={12} strokeWidth={2.5} />
                    Reviewed {fmtTime(b.reviewed_at)}
                  </span>
                ) : null}
              </div>
              <p className="relative mt-4 max-w-3xl font-display text-2xl font-semibold leading-snug md:text-[28px]">{b.headline ?? "Today's facts from the records"}</p>
              <p className="relative mt-3 text-xs text-white/65">
                Prepared {fmtTime(b.generated_at)}
                {b.cost_usd ? ` · cost USD ${b.cost_usd.toFixed(2)}` : ""}
              </p>
              {b.mode === "rules" && b.ai_note ? <p className="relative mt-1 text-xs text-white/65">AI not used: {b.ai_note}</p> : null}
            </section>

            {b.sections.length ? (
              <Sections sections={b.sections} />
            ) : (
              <Card title="All clear" icon="check" tone="ok">
                <Empty>Nothing needs attention today.</Empty>
              </Card>
            )}

            {p.pending_proposals || p.sales ? (
              <div className="grid gap-4 md:grid-cols-2">
                {p.pending_proposals ? (
                  <Link href="/queue" className="ai-edge group flex items-center gap-4 rounded-2xl p-5 shadow-card transition-transform hover:-translate-y-0.5">
                    <span className="bg-imperium flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-white">
                      <Icon name="shield" size={20} />
                    </span>
                    <span className="flex-1">
                      <span className="block font-display text-lg font-bold text-ink">
                        {p.pending_proposals} proposal{p.pending_proposals === 1 ? "" : "s"} waiting
                      </span>
                      <span className="text-sm text-muted">In the Verification Queue</span>
                    </span>
                    <Icon name="arrowRight" size={18} className="text-muted transition-transform group-hover:translate-x-0.5" />
                  </Link>
                ) : null}
                {p.sales ? (
                  <Link href="/sales" className="group flex items-center gap-4 rounded-2xl border border-line/80 bg-surface/95 p-5 shadow-card transition-transform hover:-translate-y-0.5">
                    <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand/10 text-brand">
                      <Icon name="growth" size={20} />
                    </span>
                    <span className="flex-1 text-sm">
                      <span className="block font-display text-lg font-bold text-ink">
                        {p.sales.waiting_approval} prospect{p.sales.waiting_approval === 1 ? "" : "s"} waiting for you
                      </span>
                      <span className="text-muted">
                        {p.sales.researched_7d} researched and {p.sales.pushed_7d} pushed to the CRM in 7 days
                        {p.sales.to_validate ? ` · ${p.sales.to_validate} for validation` : ""}
                        {p.sales.enabled ? "" : " · daily research is off"}
                      </span>
                    </span>
                    <Icon name="arrowRight" size={18} className="text-muted transition-transform group-hover:translate-x-0.5" />
                  </Link>
                ) : null}
              </div>
            ) : null}

            {today ? <div className="sticky bottom-[76px] z-20 flex flex-wrap items-center gap-2 rounded-2xl border border-line/80 bg-surface/90 p-3 shadow-pop backdrop-blur-md md:bottom-4">
              {b.status === "ready" ? (
                <Button onClick={() => act("/brief/reviewed")}>
                  <Icon name="check" size={16} strokeWidth={2.25} />
                  Mark reviewed
                </Button>
              ) : null}
              <Link href="/instructions" className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-line bg-surface px-4 py-2 text-sm font-semibold text-ink shadow-card hover:bg-raised">
                <Icon name="clipboard" size={16} />
                Write Daily Instructions
              </Link>
              <Button variant="ghost" onClick={() => act("/brief/run")}>Prepare again (late check-ins)</Button>
              {b.mode === "ai" && b.rules_sections.length ? (
                <Button variant="ghost" className="md:ml-auto" onClick={() => setShowRules(true)}>
                  Show the facts from the records (rules check)
                </Button>
              ) : null}
            </div> : null}
            <IntelligenceNote />
            {showRules ? <RulesDrawer sections={b.rules_sections} onClose={() => setShowRules(false)} /> : null}
          </>
        )}
        <div className="flex items-center gap-3 text-xs text-muted">
          <span className="w-32"><span className="block h-1 overflow-hidden rounded-full bg-line"><span className="block h-full rounded-full bg-imperium" style={{ width: `${spentPct}%` }} /></span></span>
          AI this month: USD {p.month_spent_usd.toFixed(2)} of {p.month_cap_usd.toFixed(0)}
          {p.ai_available ? "" : " · AI is off: no Anthropic key found on the server"}
        </div>
      </div>
    </>
  );
}
