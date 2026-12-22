"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Badge, Card, Empty, PageSkeleton } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDay, fmtTime } from "@/lib/tasks";

type Line = { text: string; detail: string | null; href: string | null; asked_of: string | null };
type Section = { key: string; title: string; items: Line[] };
type Point = { week_start: string; number: number | null };
type Measure = {
  key: string; title: string; unit: string; status: "ok" | "insufficient"; value: string; need: string | null; detail: string;
  records: Line[]; baseline: number | null; trend: Point[];
};
type Report = { generated_at: string; partial: boolean; sections: Section[]; measures: Measure[]; agreement: Record<string, number> };
type LearningPage = {
  week_start: string; current_week: string; weeks: string[]; baseline_from: string; baseline_to: string; baseline_done: boolean;
  demo_data: boolean; report: Report | null;
};
type Person = { id: string; full_name: string; role: string };

const URL = "/reports/learning";
const withUnit = (n: number, unit: string) => (unit === "%" ? `${n}%` : `${n} ${unit}`);

// One small line per measure. The scale starts at zero, and weeks without
// enough evidence leave a gap instead of a made-up point.
function TrendLine({ m }: { m: Measure }) {
  const [hover, setHover] = useState<number | null>(null);
  const known = m.trend.filter((p) => p.number !== null);
  if (known.length < 2) return <p className="mt-3 text-xs text-muted">The weekly line appears after two weeks with a result.</p>;
  const W = 240, H = 44, pad = 5;
  const nums = known.map((p) => p.number as number);
  const top = m.unit === "%" ? 100 : Math.max(...nums, m.baseline ?? 0, 1);
  const low = Math.min(0, ...nums);
  const x = (i: number) => pad + (i * (W - 2 * pad)) / Math.max(1, m.trend.length - 1);
  const y = (n: number) => H - pad - ((n - low) / (top - low)) * (H - 2 * pad);
  let path = "";
  m.trend.forEach((p, i) => {
    if (p.number === null) return;
    path += `${i > 0 && m.trend[i - 1].number !== null ? "L" : "M"}${x(i)},${y(p.number)}`;
  });
  // A week with no known neighbour has no line to sit on, so it always gets a dot.
  const alone = (i: number) => (m.trend[i - 1]?.number ?? null) === null && (m.trend[i + 1]?.number ?? null) === null;
  const shown = hover !== null ? m.trend[hover] : m.trend[m.trend.length - 1];
  return (
    <figure className="mt-3">
      <svg viewBox={`0 0 ${W} ${H}`} className="block w-full" role="img" aria-label={`${m.title} by week: ${known.map((p) => `${fmtDay(p.week_start)} ${p.number}`).join(", ")}`} onMouseLeave={() => setHover(null)}>
        <line x1={pad} x2={W - pad} y1={y(low)} y2={y(low)} stroke="var(--line)" strokeWidth={1} />
        {m.baseline !== null ? <line x1={pad} x2={W - pad} y1={y(m.baseline)} y2={y(m.baseline)} stroke="var(--muted)" strokeWidth={1} strokeDasharray="3 3" /> : null}
        <path d={path} fill="none" stroke="var(--brand)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        {m.trend.map((p, i) => (
          <g key={p.week_start}>
            {p.number !== null && (hover === i || i === m.trend.length - 1 || alone(i)) ? <circle cx={x(i)} cy={y(p.number)} r={4} fill="var(--brand)" stroke="var(--surface)" strokeWidth={2} /> : null}
            <rect x={x(i) - W / m.trend.length / 2} y={0} width={W / m.trend.length} height={H} fill="transparent" onMouseEnter={() => setHover(i)} onClick={() => setHover(i)} />
          </g>
        ))}
      </svg>
      <figcaption className="mt-1 text-xs text-muted">
        Week of {fmtDay(shown.week_start)}: {shown.number === null ? "not enough evidence" : withUnit(shown.number, m.unit)}
      </figcaption>
    </figure>
  );
}

function Lines({ items }: { items: Line[] }) {
  return (
    <ul className="flex flex-col gap-2.5 text-sm">
      {items.map((i, n) => (
        <li key={n}>
          {i.href ? <Link href={i.href} className="font-medium text-ink underline decoration-line underline-offset-2 hover:text-brand hover:decoration-brand">{i.text}</Link> : <p className="font-medium text-ink">{i.text}</p>}
          {i.detail ? <p className="mt-0.5 whitespace-pre-line text-xs text-muted">{i.detail}</p> : null}
        </li>
      ))}
    </ul>
  );
}

function Tile({ m, page }: { m: Measure; page: LearningPage }) {
  const [open, setOpen] = useState(false);
  const enough = m.status === "ok";
  const baseline = m.baseline !== null
    ? `Baseline ${withUnit(m.baseline, m.unit)}`
    : page.baseline_done ? "No baseline: too little evidence at the time" : `Baseline runs ${fmtDay(page.baseline_from)} to ${fmtDay(page.baseline_to)}`;
  return (
    <section className="flex flex-col rounded-2xl border border-line/70 bg-surface/95 p-4 shadow-card">
      <h2 className="text-sm font-medium text-muted">{m.title}</h2>
      <p className={enough ? "mt-1 font-display text-2xl font-semibold text-ink" : "mt-1.5 text-base font-semibold text-muted"}>{m.value}</p>
      {m.need ? <p className="mt-0.5 text-xs text-ink">{m.need}</p> : null}
      {m.detail ? <p className="mt-1 text-xs text-muted">{m.detail}</p> : null}
      {enough ? <TrendLine m={m} /> : null}
      <p className="mt-2 text-xs text-muted">{baseline}</p>
      {m.records.length ? (
        <div className="mt-auto pt-3">
          <button onClick={() => setOpen((v) => !v)} aria-expanded={open} className="text-sm font-medium text-brand hover:underline">
            {open ? "Hide the records" : `See the ${m.records.length === 1 ? "record" : `${m.records.length} records`} behind it`}
          </button>
          {open ? <div className="mt-3 max-h-80 overflow-y-auto border-t border-line/60 pt-3"><Lines items={m.records} /></div> : null}
        </div>
      ) : null}
    </section>
  );
}

function AskRow({ q, people, onSent }: { q: Line; people: Person[]; onSent: () => void }) {
  const [who, setWho] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (q.asked_of) return <li className="flex flex-wrap items-center gap-2 text-sm"><span className="font-medium text-ink">{q.text}</span><Badge tone="ok">Sent to {q.asked_of}</Badge></li>;
  return (
    <li>
      <p className="text-sm font-medium text-ink">{q.text}</p>
      <form className="mt-1.5 flex flex-wrap gap-2" onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true); setError(null);
        try { await api.post("/followups", { user_id: who, question: q.text }); onSent(); } catch (err) { setError((err as Error).message); }
        setBusy(false);
      }}>
        <select required value={who} onChange={(e) => setWho(e.target.value)} className={fieldClass} aria-label={`Who should answer: ${q.text}`}>
          <option value="">Who should answer?</option>
          {people.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
        </select>
        <Button type="submit" variant="plain" disabled={busy}>Approve and ask</Button>
      </form>
      <ErrorNote message={error} />
    </li>
  );
}

export function LearningReport() {
  const [week, setWeek] = useState<string | null>(null);
  const [p, setP] = useState<LearningPage | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const q = week ? `?week=${week}` : "";
  const load = useCallback(() => {
    api.get<LearningPage>(`${URL}${q}`).then(setP).catch((e: Error) => setError(e.message));
  }, [q]);
  useEffect(load, [load]);
  useEffect(() => {
    api.get<Person[]>("/users/directory").then((x) => setPeople(x.filter((y) => y.role !== "founder"))).catch(() => null);
  }, []);
  async function run() {
    setBusy(true); setError(null);
    try { setP(await api.post<LearningPage>(`${URL}/run${q}`)); } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }
  if (!p) return error ? <ErrorNote message={error} /> : <PageSkeleton />;
  const r = p.report;
  const weeks = [...new Set([p.current_week, p.week_start, ...p.weeks])].sort().reverse();
  const a = r?.agreement ?? {};
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-muted">Week from Saturday</span>
        <select aria-label="Week" value={p.week_start} onChange={(e) => setWeek(e.target.value)} className={fieldClass}>
          {weeks.map((w) => <option key={w} value={w}>{fmtDay(w)}{w === p.current_week ? " (this week so far)" : ""}</option>)}
        </select>
        {r ? <Button variant="plain" onClick={run} disabled={busy}>{busy ? "Counting…" : "Count again"}</Button> : null}
      </div>
      <ErrorNote message={error} />
      {p.demo_data ? <p className="rounded-xl border border-warn/30 bg-warn/10 px-4 py-3 text-sm text-ink">Demo data is still loaded and is counted here. Remove it on the Go-live screen before the baseline starts on {fmtDay(p.baseline_from)}.</p> : null}
      {!r ? (
        <Card title="Not prepared yet">
          <Empty>Each week is counted on Saturday at 07:30 WAT. You can count this one now.</Empty>
          <Button className="mt-3" onClick={run} disabled={busy}>{busy ? "Counting…" : "Count this week now"}</Button>
        </Card>
      ) : (
        <>
          <p className="text-xs text-muted">
            {r.partial ? "This week so far, counted" : "Counted"} {fmtTime(r.generated_at)} from the records, without AI. Your decisions on drafts: {a.unchanged ?? 0} approved unchanged, {a.edited ?? 0} edited, {a.rejected ?? 0} rejected. That shows agreement with you, not accuracy.
          </p>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
            {r.measures.map((m) => <Tile key={m.key} m={m} page={p} />)}
          </div>
          <div className="grid items-start gap-3 lg:grid-cols-2">
            {r.sections.map((s) => (
              <Card key={s.key} title={s.items.length ? `${s.title} (${s.items.length})` : s.title}>
                {s.items.length === 0 ? <Empty>Nothing this week.</Empty> : s.key === "ask" ? (
                  <ul className="flex flex-col gap-4">{s.items.map((i) => <AskRow key={i.text} q={i} people={people} onSent={load} />)}</ul>
                ) : <Lines items={s.items} />}
              </Card>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
