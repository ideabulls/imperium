"use client";

import { useCallback, useEffect, useState } from "react";
import { ErrorNote } from "@/components/form";
import { Card, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";

type Hat = { id: string; key: string; name: string; owner_id: string | null; owner_name: string | null; backup_id: string | null; backup_name: string | null };
type User = { id: string; full_name: string; status: string; role: string };

export default function Responsibilities() {
  const [hats, setHats] = useState<Hat[]>([]);
  const [people, setPeople] = useState<User[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  const load = useCallback(() => {
    api.get<Hat[]>("/hats").then(setHats).catch((e: Error) => setError(e.message));
    api.get<User[]>("/users").then((u) => setPeople(u.filter((x) => x.status === "active"))).catch(() => null);
  }, []);
  useEffect(load, [load]);

  async function save(h: Hat, owner: string, backup: string) {
    setError(null);
    setSaved(null);
    if (!owner) return;
    try {
      await api.put(`/hats/${h.id}/assignment`, { owner_id: owner, backup_id: backup || null });
      setSaved(h.name);
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const select = "rounded-md border border-line bg-surface px-2 py-1 text-sm";
  return (
    <>
      <PageTitle sub="One owner and one backup for each area. The backup answers its questions when the owner is away.">
        Responsibility areas
      </PageTitle>
      <ErrorNote message={error} />
      {saved ? <p className="mb-3 text-sm text-ok">Saved: {saved}</p> : null}
      <Card title={`${hats.filter((h) => h.owner_id).length} of ${hats.length} assigned`}>
        <ul className="divide-y divide-line">
          {hats.map((h) => (
            <li key={h.id} className="grid gap-2 py-3 sm:grid-cols-[1fr_10rem_10rem] sm:items-center">
              <span className="font-medium">{h.name}</span>
              <label className="flex flex-col text-xs text-muted">
                Owner
                <select className={select} value={h.owner_id ?? ""} onChange={(e) => save(h, e.target.value, h.backup_id ?? "")}>
                  <option value="">Choose…</option>
                  {people.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
                </select>
              </label>
              <label className="flex flex-col text-xs text-muted">
                Backup
                <select className={select} value={h.backup_id ?? ""} disabled={!h.owner_id}
                  onChange={(e) => save(h, h.owner_id ?? "", e.target.value)}>
                  <option value="">None</option>
                  {people.filter((p) => p.id !== h.owner_id).map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
                </select>
              </label>
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}
