"use client";

import { useEffect, useState } from "react";
import { ErrorNote } from "@/components/form";
import { Card, Empty } from "@/components/ui";
import { api } from "@/lib/api";

type Person = { user_id: string; full_name: string; can_add: boolean; sensitive: boolean };

// Settings: who besides Bimad may use the records on the Knowledge tab.
export function RecordAccess() {
  const [people, setPeople] = useState<Person[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.get<Person[]>("/records/access").then(setPeople).catch((e: Error) => setError(e.message));
  }, []);
  async function change(p: Person, can_add: boolean, sensitive: boolean) {
    setBusy(true);
    setError(null);
    try {
      setPeople(await api.put<Person[]>(`/records/access/${p.user_id}`, { can_add, sensitive: can_add && sensitive }));
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }
  return (
    <div id="records" className="scroll-mt-20">
      <Card title="Who can use your records">
        <p className="mb-3 text-xs text-muted">Your records are on the Knowledge tab of Corporate Brain. Only you can see and add them until you switch someone on. That person can then read them, add their own and upload JSON, but not change yours. Sensitive information has its own switch.</p>
        <ErrorNote message={error} />
        {people?.length === 0 ? <Empty>No staff accounts yet.</Empty> : null}
        <ul className="divide-y divide-line/60 text-sm">
          {people?.map((p) => (
            <li key={p.user_id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2">
              <span className="font-medium text-ink">{p.full_name}</span>
              <span className="flex flex-wrap gap-x-5">
                <label className="flex min-h-10 cursor-pointer items-center gap-2">
                  <input type="checkbox" role="switch" aria-label={`${p.full_name}: read and add records`} className="h-5 w-5 accent-brand" checked={p.can_add} disabled={busy} onChange={(e) => change(p, e.target.checked, false)} />
                  Read and add
                </label>
                <label className={`flex min-h-10 items-center gap-2 ${p.can_add ? "cursor-pointer" : "text-muted"}`}>
                  <input type="checkbox" role="switch" aria-label={`${p.full_name}: sensitive information`} className="h-5 w-5 accent-brand" checked={p.sensitive} disabled={busy || !p.can_add} onChange={(e) => change(p, true, e.target.checked)} />
                  Sensitive too
                </label>
              </span>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
