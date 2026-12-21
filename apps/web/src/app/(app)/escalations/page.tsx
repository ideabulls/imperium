"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Badge, Card, Empty, PageTitle, PageSkeleton, Tabs, type BadgeTone } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/tasks";

type Esc = { id: string; rule_key: string; subject_name: string | null; record_type: string | null; record_id: string | null; level: number; title: string; detail: string | null; opened_at: string; raised_at: string; resolved_at: string | null; resolution: string | null };

const LEVEL: Record<number, string> = { 0: "L0 · reminder to the person", 1: "L1 · coordinator told", 2: "L2 · Bimad told", 3: "L3 · top of the brief" };
const TONE: Record<number, BadgeTone> = { 0: "neutral", 1: "warn", 2: "risk", 3: "solid-risk" };
const CARD_TONE: Record<number, "default" | "warn" | "risk"> = { 0: "default", 1: "warn", 2: "risk", 3: "risk" };
const COUNT_TONE: Record<number, string> = { 0: "text-ink", 1: "text-warn", 2: "text-risk", 3: "text-risk" };

function Row({ e, founder, onDone }: { e: Esc; founder: boolean; onDone: () => void }) {
  const [note, setNote] = useState("");
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <li className="py-3 text-sm">
      <p className="mb-1.5 flex flex-wrap items-center gap-2 text-xs">
        {e.resolved_at ? <Badge tone={TONE[e.level] ?? "neutral"}>{LEVEL[e.level]}</Badge> : null}
        <span className="text-muted">{e.resolved_at ? "Opened" : "Open since"} {fmtTime(e.opened_at)}</span>
      </p>
      <p className="font-semibold text-ink">{e.record_type === "task" && e.record_id ? <Link className="hover:text-brand hover:underline" href={`/tasks/${e.record_id}`}>{e.title}</Link> : e.title}</p>
      {e.detail ? <p className="mt-0.5 text-muted">{e.detail}</p> : null}
      {e.resolution ? <p className="mt-1 font-medium text-ok">Resolved: {e.resolution}</p> : null}
      {founder && !e.resolved_at ? (
        open ? (
          <form className="mt-2 flex flex-wrap gap-2" onSubmit={async (ev) => {
            ev.preventDefault();
            try { await api.post(`/escalations/${e.id}/resolve`, { note }); onDone(); } catch (err) { setError((err as Error).message); }
          }}>
            <input required minLength={2} value={note} onChange={(x) => setNote(x.target.value)} placeholder="What did you do about it?" aria-label="What did you do about it?" className={`${fieldClass} min-w-0 flex-1`} />
            <Button type="submit" variant="plain">Resolve</Button>
          </form>
        ) : <button onClick={() => setOpen(true)} className="mt-1 text-xs text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">Mark handled (quiet for 3 days)</button>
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
      <PageTitle eyebrow="Operations" sub="Problems climb from L0 to L3 at 07:00 and 18:00 on working days, and clear themselves when fixed.">Escalations</PageTitle>
      <div className="mb-4">
        <Tabs label="Escalations shown" value={show} onChange={setShow} items={[["open", "Open"], ["resolved", "Resolved"]]} />
      </div>
      <ErrorNote message={error} />
      {rows && rows.length && show === "open" ? (
        <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
          {[3, 2, 1, 0].map((l) => (
            <div key={l} className="rounded-xl border border-line/70 bg-surface/90 px-4 py-3 shadow-card">
              <p className="text-xs font-medium text-muted">{LEVEL[l].split(" · ")[0]} · {LEVEL[l].split(" · ")[1]}</p>
              <p className={`mt-0.5 font-display text-2xl font-semibold tabular-nums ${rows.some((r) => r.level === l) ? COUNT_TONE[l] : "text-muted"}`}>{rows.filter((r) => r.level === l).length}</p>
            </div>
          ))}
        </div>
      ) : null}
      {!rows ? (error ? null : <PageSkeleton />) : rows.length === 0 ? <Card title="Nothing here" icon="check" tone="ok"><Empty>No {show} escalations.</Empty></Card> : (
        [3, 2, 1, 0].map((lvl) => {
          const list = rows.filter((r) => r.level === lvl);
          if (!list.length) return null;
          const byPerson = new Map<string, Esc[]>();
          for (const r of list) byPerson.set(r.subject_name ?? "Company", [...(byPerson.get(r.subject_name ?? "Company") ?? []), r]);
          return (
            <div key={lvl} className="mb-4">
              <Card title={LEVEL[lvl]} icon="alert" tone={CARD_TONE[lvl]}>
                {[...byPerson.entries()].map(([p, es]) => (
                  <div key={p}>
                    <p className="mt-2 text-[11px] font-semibold uppercase tracking-[0.1em] text-muted">{p}</p>
                    <ul className="divide-y divide-line/60">{es.map((e) => <Row key={e.id} e={e} founder={founder} onDone={load} />)}</ul>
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
