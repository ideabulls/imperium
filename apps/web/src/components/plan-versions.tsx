"use client";

import { useEffect, useState } from "react";
import { ErrorNote, fieldClass } from "@/components/form";
import { Badge, Card, Empty, Loading } from "@/components/ui";
import { api } from "@/lib/api";
import { cash, divisionName, FIELD_NAME, fullDay, periodName, STATUS, type Change, type Plan, type PlanRow } from "@/lib/plans";
import { fmtTime } from "@/lib/tasks";

const WHAT = { added: "Added", removed: "Removed", changed: "Changed" } as const;

function Compare({ plan, others }: { plan: Plan; others: PlanRow[] }) {
  const [against, setAgainst] = useState(others.find((o) => o.version === plan.based_on_version)?.id ?? others[0].id);
  const [rows, setRows] = useState<Change[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setRows(null); setError(null);
    api.get<Change[]>(`/plans/${plan.id}/changes?against=${against}`).then((r) => live && setRows(r)).catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [plan.id, plan.updated_at, against]);
  return (
    <Card title={`What changed in version ${plan.version}`} icon="layers">
      <label className="mb-3 flex flex-wrap items-center gap-2 text-sm text-muted">Compared with
        <select value={against} onChange={(e) => setAgainst(e.target.value)} className={fieldClass}>
          {others.map((o) => <option key={o.id} value={o.id}>Version {o.version}</option>)}
        </select>
      </label>
      <ErrorNote message={error} />
      {!rows && !error ? <Loading /> : null}
      {rows && !rows.length ? <Empty>No difference.</Empty> : null}
      {rows?.length ? (
        <ul className="divide-y divide-line/60 text-sm">
          {rows.map((r, n) => (
            <li key={n} className="py-2.5">
              <p className="flex flex-wrap items-center gap-2 text-xs text-muted">
                <Badge tone={r.change === "removed" ? "risk" : r.change === "added" ? "ok" : "brand"}>{WHAT[r.change]}</Badge>
                {[periodName(r.period), r.country, r.division ? divisionName(plan, r.division) : null].filter(Boolean).join(" · ")}
              </p>
              <p className="mt-1 font-medium text-ink">{r.title}</p>
              {r.fields.length ? <p className="text-muted">{[...new Set(r.fields.map((f) => FIELD_NAME[f] ?? f))].join(", ")}</p> : null}
              {r.amount_before !== r.amount_after ? <p className="text-ink">Target: {r.amount_before === null ? "none" : cash(r.amount_before, plan.currency)} to {r.amount_after === null ? "none" : cash(r.amount_after, plan.currency)}</p> : null}
            </li>
          ))}
        </ul>
      ) : null}
    </Card>
  );
}

export function PlanVersions({ rows, plan, onOpen }: { rows: PlanRow[]; plan: Plan | null; onOpen: (id: string) => void }) {
  const finished = rows.filter((r) => r.version !== null);
  const others = finished.filter((r) => r.id !== plan?.id);
  return (
    <div className="flex flex-col gap-4">
      <Card title="Versions" icon="archive">
        {finished.length ? (
          <ul className="divide-y divide-line/60 text-sm">
            {finished.map((r) => {
              const [name, tone] = STATUS[r.status];
              return (
                <li key={r.id} className="flex flex-wrap items-start justify-between gap-3 py-3">
                  <div className="min-w-0 flex-1 basis-64">
                    <p className="flex flex-wrap items-center gap-2"><b className="font-semibold text-ink">Version {r.version}</b><Badge tone={tone}>{name}</Badge>{r.based_on_version ? <span className="text-xs text-muted">from version {r.based_on_version}</span> : null}</p>
                    <p className="mt-1 text-muted">Created {fmtTime(r.created_at)} by {r.created_by_name}{r.reason ? `. Reason: ${r.reason}` : ""}</p>
                    {r.decided_at ? <p className="text-muted">{r.status === "rejected" ? "Rejected" : "Approved"} {fmtTime(r.decided_at)} by {r.decided_by_name}{r.effective_on ? `, in force from ${fullDay(r.effective_on)}` : ""}</p> : null}
                    {r.decision_note ? <p className="mt-1 text-ink">“{r.decision_note}”</p> : null}
                  </div>
                  {r.id === plan?.id ? <span className="text-xs font-medium text-muted">Open now</span> : <button onClick={() => onOpen(r.id)} className="min-h-10 font-semibold text-brand hover:underline">Open</button>}
                </li>
              );
            })}
          </ul>
        ) : <Empty>No finished version yet.</Empty>}
      </Card>
      {plan?.version && others.length ? <Compare key={plan.id} plan={plan} others={others} /> : null}
    </div>
  );
}
