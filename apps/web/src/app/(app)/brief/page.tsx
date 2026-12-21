"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/form";
import { Card, Empty, PageTitle } from "@/components/ui";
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

const TONE: Record<string, string> = { decisions: "border-l-brand", blocked: "border-l-risk", overdue: "border-l-risk", risks: "border-l-warn", missed: "border-l-warn" };

function Sections({ sections }: { sections: Section[] }) {
  return (
    <div className="flex flex-col gap-3">
      {sections.map((s) => (
        <section key={s.key} className={`rounded-xl border border-line border-l-4 bg-surface p-4 ${TONE[s.key] ?? "border-l-line"}`}>
          <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-muted">{s.title}</h2>
          <ul className="flex flex-col gap-1.5 text-sm">
            {s.items.map((i, n) => (
              <li key={n}>{i.person ? <span className="font-medium">{i.person}: </span> : null}{i.text}</li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

export default function BriefPage() {
  const [p, setP] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showRules, setShowRules] = useState(false);
  const load = useCallback(() => {
    api.get<Page>("/brief").then(setP).catch((e: Error) => setError(e.message));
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

  if (!p) return <ErrorNote message={error} />;
  const b = p.brief;
  return (
    <>
      <PageTitle sub={`${fmtDay(p.day)} · prepared at 10:30 WAT from the check-ins and task records`}>Chairman Brief</PageTitle>
      <div className="flex flex-col gap-4">
        <ErrorNote message={error} />
        {!b ? (
          <Card title="Not ready">
            <Empty>The brief is prepared at 10:30 WAT on working days. You can also prepare it now.</Empty>
            <Button className="mt-3" onClick={() => act("/brief/run")}>Prepare brief now</Button>
          </Card>
        ) : b.status === "running" ? (
          <Card title="Preparing"><Empty>Reading today&apos;s check-ins and tasks. This takes about a minute…</Empty></Card>
        ) : (
          <>
            <div className="bg-executive rounded-2xl p-5 text-white shadow-lift">
              <p className="text-lg font-semibold">{b.headline ?? "Today's facts from the records"}</p>
              <p className="mt-1 text-xs opacity-80">
                {b.mode === "ai" ? "Written by Imperium" : "Rules only"} · {fmtTime(b.generated_at)}
                {b.cost_usd ? ` · cost USD ${b.cost_usd.toFixed(2)}` : ""}
                {b.reviewed_at ? ` · reviewed ${fmtTime(b.reviewed_at)}` : ""}
              </p>
              {b.mode === "rules" && b.ai_note ? <p className="mt-1 text-xs opacity-80">AI not used: {b.ai_note}</p> : null}
            </div>
            {b.sections.length ? <Sections sections={b.sections} /> : <Card title="All clear"><Empty>Nothing needs attention today.</Empty></Card>}
            {p.pending_proposals ? (
              <Link href="/queue" className="rounded-xl border border-brand bg-brand/5 p-4 text-sm font-medium text-brand">
                {p.pending_proposals} proposal{p.pending_proposals === 1 ? "" : "s"} waiting in the Queue →
              </Link>
            ) : null}
            {p.sales ? (
              <Link href="/sales" className="rounded-xl border border-line bg-surface p-4 text-sm">
                <span className="font-medium">Sales Intelligence:</span> {p.sales.waiting_approval} prospect{p.sales.waiting_approval === 1 ? "" : "s"} waiting for you
                {" · "}{p.sales.researched_7d} researched and {p.sales.pushed_7d} pushed to the CRM in 7 days
                {p.sales.to_validate ? ` · ${p.sales.to_validate} for validation` : ""}
                {p.sales.enabled ? "" : " · daily research is off"} →
              </Link>
            ) : null}
            {b.mode === "ai" && b.rules_sections.length ? (
              <div>
                <button onClick={() => setShowRules((x) => !x)} className="text-sm text-brand underline">
                  {showRules ? "Hide" : "Show"} the facts from the records (rules check)
                </button>
                {showRules ? <div className="mt-3"><Sections sections={b.rules_sections} /></div> : null}
              </div>
            ) : null}
            <div className="flex flex-wrap gap-2">
              {b.status === "ready" ? <Button onClick={() => act("/brief/reviewed")}>Mark reviewed</Button> : null}
              <Link href="/instructions" className="rounded-md border border-line px-3 py-2 text-sm font-medium">Write Daily Instructions</Link>
              <Button variant="plain" onClick={() => act("/brief/run")}>Prepare again (late check-ins)</Button>
            </div>
          </>
        )}
        <p className="text-xs text-muted">
          AI this month: USD {p.month_spent_usd.toFixed(2)} of {p.month_cap_usd.toFixed(0)}{p.ai_available ? "" : " · AI is off: no Anthropic key found on the server"}
        </p>
      </div>
    </>
  );
}
