"use client";

import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/form";
import { LearningReport } from "@/components/learning-report";
import { Card, Empty, PageTitle, Tabs } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDay, fmtTime } from "@/lib/tasks";

type Item = { text: string; person: string | null };
type Section = { key: string; title: string; items: Item[] };
type Report = { week_start: string; status: string; mode: "ai" | "rules"; headline: string | null; sections: Section[]; rules_sections: Section[]; ai_note: string | null; cost_usd: number; generated_at: string | null; reviewed_at: string | null };
type Page = { week_start: string; report: Report | null; weeks: string[] };

const TONE: Record<string, string> = { wins: "border-l-ok", risks: "border-l-risk", objectives: "border-l-brand", next_week: "border-l-warn" };

function Sections({ sections }: { sections: Section[] }) {
  return (
    <div className="flex flex-col gap-3">
      {sections.map((s) => (
        <section key={s.key} className={`rounded-xl border border-line border-l-4 bg-surface p-4 ${TONE[s.key] ?? "border-l-line"}`}>
          <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-muted">{s.title}</h2>
          <ul className="flex flex-col gap-1.5 text-sm">
            {s.items.map((i, n) => <li key={n}>{i.person && !i.text.startsWith(i.person) ? <span className="font-medium">{i.person}: </span> : null}{i.text}</li>)}
          </ul>
        </section>
      ))}
    </div>
  );
}

function ExecutiveReport() {
  const [week, setWeek] = useState<string | null | undefined>(undefined); // undefined until the address is read
  const [p, setP] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showRules, setShowRules] = useState(false);
  const q = week ? `?week=${week}` : "";
  useEffect(() => {
    const w = new URLSearchParams(window.location.search).get("week"); // from an email
    setWeek(w && /^\d{4}-\d{2}-\d{2}$/.test(w) ? w : null);
  }, []);
  const load = useCallback(() => {
    if (week === undefined) return;
    api.get<Page>(`/reports/weekly${q}`).then(setP).catch((e: Error) => setError(e.message));
  }, [q, week]);
  useEffect(load, [load]);
  useEffect(() => {
    if (p?.report?.status !== "running") return;
    const t = setInterval(load, 8000);
    return () => clearInterval(t);
  }, [p?.report?.status, load]);

  async function run() {
    setError(null);
    try { await api.post(`/reports/weekly/run${q}`); load(); } catch (e) { setError((e as Error).message); }
  }
  async function reviewed() {
    try { setP(await api.post<Page>(`/reports/weekly/reviewed${q}`)); } catch (e) { setError((e as Error).message); }
  }

  if (!p) return <ErrorNote message={error} />;
  const r = p.report;
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2 text-sm">
        <span className="text-muted">Week of</span>
        <select aria-label="Week" value={p.week_start} onChange={(e) => setWeek(e.target.value)} className="rounded-md border border-line bg-surface px-3 py-2">
          {[p.week_start, ...p.weeks.filter((w) => w !== p.week_start)].map((w) => <option key={w} value={w}>{fmtDay(w)}</option>)}
        </select>
      </div>
      <div className="flex flex-col gap-4">
        <ErrorNote message={error} />
        {!r ? (
          <Card title="Not ready">
            <Empty>This week&apos;s report is prepared on Friday at 19:00 WAT. You can prepare it now.</Empty>
            <Button className="mt-3" onClick={run}>Prepare report now</Button>
          </Card>
        ) : r.status === "running" ? (
          <Card title="Preparing"><Empty>Reading the week&apos;s records. This takes about a minute…</Empty></Card>
        ) : (
          <>
            <div className="bg-executive rounded-2xl p-5 text-white shadow-lift">
              <p className="text-lg font-semibold">{r.headline ?? "The week from the records"}</p>
              <p className="mt-1 text-xs opacity-80">
                {r.mode === "ai" ? "Written by Imperium" : "Rules only"} · {fmtTime(r.generated_at)}
                {r.cost_usd ? ` · cost USD ${r.cost_usd.toFixed(2)}` : ""}
                {r.reviewed_at ? ` · reviewed ${fmtTime(r.reviewed_at)}` : ""}
              </p>
              {r.mode === "rules" && r.ai_note ? <p className="mt-1 text-xs opacity-80">AI not used: {r.ai_note}</p> : null}
            </div>
            {r.sections.length ? <Sections sections={r.sections} /> : <Card title="Quiet week"><Empty>Nothing recorded this week.</Empty></Card>}
            {r.mode === "ai" && r.rules_sections.length ? (
              <div>
                <button onClick={() => setShowRules((x) => !x)} className="text-sm text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">{showRules ? "Hide" : "Show"} the facts from the records</button>
                {showRules ? <div className="mt-3"><Sections sections={r.rules_sections} /></div> : null}
              </div>
            ) : null}
            <div className="flex flex-wrap gap-2">
              {!r.reviewed_at ? <Button onClick={reviewed}>Mark reviewed</Button> : null}
              <Button variant="plain" onClick={run}>Prepare again</Button>
            </div>
          </>
        )}
      </div>
    </>
  );
}

export default function WeeklyReportPage() {
  const [tab, setTab] = useState<"week" | "learning">("week");
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("tab") === "learning") setTab("learning");
  }, []);
  return (
    <>
      <PageTitle sub={tab === "week" ? "Prepared Friday 19:00 WAT for your Saturday review" : "Counted every Saturday at 07:30 WAT, Saturday to Friday"}>
        {tab === "week" ? "Weekly Executive Report" : "What Imperium learned"}
      </PageTitle>
      <div className="mb-4">
        <Tabs label="Weekly reports" value={tab} onChange={setTab} items={[["week", "Executive report"], ["learning", "What Imperium learned"]]} />
      </div>
      {tab === "week" ? <ExecutiveReport /> : <LearningReport />}
    </>
  );
}
