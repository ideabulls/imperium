"use client";

import { useState } from "react";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Badge, Card, Empty } from "@/components/ui";
import { api } from "@/lib/api";
import type { Setup } from "@/lib/plans";

type Row = { key: string; period: string; label: string; hint?: string };
const area = `${fieldClass} w-full`;

function rows(year: number): { title: string; note: string; items: Row[] }[] {
  return [
    {
      title: "Targets you have approved",
      note: "Leave a target empty if you have not decided it. Imperium then suggests one and marks it as a suggestion.",
      items: [
        ...["Q1", "Q2", "Q3", "Q4"].map((q) => ({ key: "revenue_target", period: `${year}-${q}`, label: `Revenue target ${q}` })),
        { key: "revenue_target", period: `${year}`, label: `Revenue target for the whole of ${year}` },
        { key: "profit_target", period: `${year}`, label: `Profit target for the whole of ${year}` },
      ],
    },
    {
      title: "Confirmed amounts",
      note: "Imperium uses these to work out growth and profit.",
      items: [
        { key: "last_year_revenue", period: `${year}`, label: `Revenue in ${year - 1}` },
        { key: "last_year_project_costs", period: `${year}`, label: `Direct project costs in ${year - 1}`, hint: "Equipment, subcontractors, travel. Without it, no profit is shown." },
        { key: "monthly_operating_costs", period: `${year}`, label: "Operating costs per month" },
      ],
    },
  ];
}

export function PlanSetup({ setup, onSaved }: { setup: Setup; onSaved: (s: Setup) => void }) {
  const groups = rows(setup.year);
  const id = (r: Row) => `${r.key}:${r.period}`;
  const [currency, setCurrency] = useState(setup.figures[0]?.currency ?? "USD");
  const [amounts, setAmounts] = useState<Record<string, string>>(() => Object.fromEntries(setup.figures.map((f) => [`${f.key}:${f.period}`, String(f.amount)])));
  const [people, setPeople] = useState(setup.people.join("\n"));
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null); setDone(false);
    try {
      onSaved(await api.put<Setup>("/plans/setup", {
        year: setup.year, currency,
        figures: groups.flatMap((g) => g.items).map((r) => {
          const v = (amounts[id(r)] ?? "").trim();
          return { key: r.key, period: r.period, amount: v === "" ? null : Number(v), note: setup.figures.find((f) => f.key === r.key && f.period === r.period)?.note ?? null };
        }),
        people: people.split("\n"),
      }));
      setDone(true);
    } catch (err) { setError((err as Error).message); }
    setBusy(false);
  }

  return (
    <div className="flex flex-col gap-4">
      <form onSubmit={save} className="flex flex-col gap-4">
        <Card title="Your figures" icon="growth">
          <div className="flex flex-col gap-5 text-sm">
            <label className="flex w-40 flex-col gap-1 font-medium text-ink">Currency
              <input required pattern="[A-Z]{3}" title="Three letters, such as USD" maxLength={3} value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase())} className={area} />
            </label>
            {groups.map((g) => (
              <fieldset key={g.title}>
                <legend className="font-semibold text-ink">{g.title}</legend>
                <p className="mb-3 mt-0.5 text-muted">{g.note}</p>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {g.items.map((r) => (
                    <label key={id(r)} className="flex flex-col gap-1 font-medium text-ink">{r.label}
                      <input type="number" min={0} step="any" value={amounts[id(r)] ?? ""} onChange={(e) => setAmounts({ ...amounts, [id(r)]: e.target.value })} className={area} placeholder="Not set" />
                      {r.hint ? <span className="text-xs font-normal text-muted">{r.hint}</span> : null}
                    </label>
                  ))}
                </div>
              </fieldset>
            ))}
          </div>
        </Card>
        <Card title="People to plan for" icon="people">
          <div className="grid gap-4 text-sm md:grid-cols-2">
            <label className="flex flex-col gap-1 font-medium text-ink">Names, one per line
              <textarea rows={8} value={people} onChange={(e) => setPeople(e.target.value)} className={area} />
              <span className="text-xs font-normal text-muted">Imperium checks these against the accounts that exist. It does not create accounts.</span>
            </label>
            <div>
              <p className="mb-2 font-medium text-ink">Accounts and profiles</p>
              {setup.without_account.length ? <p className="mb-2 rounded-lg border border-risk/25 bg-risk/10 px-3 py-2 text-risk">No account found for {setup.without_account.join(", ")}.</p> : null}
              {setup.team.length ? (
                <ul className="divide-y divide-line/60">
                  {setup.team.map((m) => (
                    <li key={m.user_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                      <span className="text-ink"><b className="font-semibold">{m.name}</b>{m.job_title ? <span className="text-muted"> · {m.job_title}</span> : null}</span>
                      {m.status !== "active" ? <Badge tone="neutral">Not active</Badge> : m.records ? (
                        <span className="flex flex-wrap items-center gap-2">
                          {m.missing.length ? <span className="text-xs text-muted">Not in the profile: {m.missing.join(", ")}</span> : null}
                          <Badge tone="ok">In your Knowledge records</Badge>
                        </span>
                      ) : m.missing.length ? <Badge tone="warn">Missing: {m.missing.join(", ")}</Badge> : <Badge tone="ok">Profile complete</Badge>}
                    </li>
                  ))}
                </ul>
              ) : <Empty>No staff accounts yet.</Empty>}
              <p className="mt-2 text-xs text-muted">Imperium looks at each profile on the People screen and at your Employee responsibilities records under Corporate Brain, Knowledge.</p>
            </div>
          </div>
        </Card>
        <ErrorNote message={error} />
        <div className="flex items-center gap-3">
          <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save"}</Button>
          {done ? <p role="status" className="text-sm text-ok">Saved. A new plan uses these figures.</p> : null}
        </div>
      </form>
    </div>
  );
}
