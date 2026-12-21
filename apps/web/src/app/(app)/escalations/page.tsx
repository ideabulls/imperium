"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote } from "@/components/form";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/tasks";

type Esc = { id: string; rule_key: string; subject_name: string | null; record_type: string | null; record_id: string | null; level: number; title: string; detail: string | null; opened_at: string; raised_at: string; resolved_at: string | null; resolution: string | null };

const LEVEL: Record<number, string> = { 0: "L0 · reminder to the person", 1: "L1 · coordinator told", 2: "L2 · Bimad told", 3: "L3 · top of the brief" };
const TONE: Record<number, string> = { 0: "bg-line text-muted", 1: "bg-warn/15 text-warn", 2: "bg-risk/10 text-risk", 3: "bg-risk text-on-fill" };

function Row({ e, founder, onDone }: { e: Esc; founder: boolean; onDone: () => void }) {
  const [note, setNote] = useState("");
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <li className="py-3 text-sm">
      <p className="mb-1 flex flex-wrap items-center gap-2 text-xs">
        <span className={`rounded px-1.5 py-0.5 font-semibold ${TONE[e.level]}`}>{LEVEL[e.level]}</span>
        <span className="text-muted">since {fmtTime(e.opened_at)}</span>
      </p>
      <p className="font-medium">{e.record_type === "task" && e.record_id ? <Link className="underline" href={`/tasks/${e.record_id}`}>{e.title}</Link> : e.title}</p>
      {e.detail ? <p className="text-muted">{e.detail}</p> : null}
      {e.resolution ? <p className="text-ok">Resolved: {e.resolution}</p> : null}
      {founder && !e.resolved_at ? (
        open ? (
          <form className="mt-2 flex gap-2" onSubmit={async (ev) => {
            ev.preventDefault();
            try { await api.post(`/escalations/${e.id}/resolve`, { note }); onDone(); } catch (err) { setError((err as Error).message); }
          }}>
            <input required minLength={2} value={note} onChange={(x) => setNote(x.target.value)} placeholder="What did you do about it?" className="flex-1 rounded-md border border-line px-3 py-2" />
            <Button type="submit" variant="plain">Resolve</Button>
          </form>
        ) : <button onClick={() => setOpen(true)} className="mt-1 text-xs text-brand underline">Mark handled (quiet for 3 days)</button>
      ) : null}
      <ErrorNote message={error} />
    </li>
  );
}

export default function EscalationsPage() {
  const me = useMe();
  const [show, setShow] = useState<"open" | "resolved">("open");
  const [rows, setRows] = useState<Esc[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<Esc[]>(`/escalations?status=${show}`).then(setRows).catch((e: Error) => setError(e.message));
  }, [show]);
  useEffect(load, [load]);
  const founder = me?.role === "founder";
  return (
    <>
      <PageTitle sub="Problems climb from L0 to L3 at 07:00 and 18:00 on working days, and clear themselves when fixed.">Escalations</PageTitle>
      <div className="mb-4 flex gap-2">
        {(["open", "resolved"] as const).map((k) => (
          <button key={k} onClick={() => setShow(k)} className={`rounded-md px-3 py-1.5 text-sm ${show === k ? "bg-ink text-surface" : "border border-line"}`}>{k === "open" ? "Open" : "Resolved"}</button>
        ))}
      </div>
      <ErrorNote message={error} />
      {!rows ? null : rows.length === 0 ? <Card title="Nothing here"><Empty>No {show} escalations.</Empty></Card> : (
        [3, 2, 1, 0].map((lvl) => {
          const list = rows.filter((r) => r.level === lvl);
          if (!list.length) return null;
          const byPerson = new Map<string, Esc[]>();
          for (const r of list) byPerson.set(r.subject_name ?? "Company", [...(byPerson.get(r.subject_name ?? "Company") ?? []), r]);
          return (
            <div key={lvl} className="mb-4">
              <Card title={LEVEL[lvl]}>
                {[...byPerson.entries()].map(([p, es]) => (
                  <div key={p}>
                    <p className="mt-2 text-xs font-semibold uppercase text-muted">{p}</p>
                    <ul className="divide-y divide-line">{es.map((e) => <Row key={e.id} e={e} founder={founder} onDone={load} />)}</ul>
                  </div>
                ))}
              </Card>
            </div>
          );
        })
      )}
    </>
  );
}
