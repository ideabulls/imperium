"use client";

import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote } from "@/components/form";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { ScorecardView, type Scorecard } from "@/components/scorecard";
import { fmtDay } from "@/lib/tasks";

type Commitment = { id: string; rank: number; outcome: string; status: string; close_note: string | null };
type Week = { week_start: string; can_edit: boolean; closing: boolean; items: Commitment[] };
type TeamRow = { user_id: string; full_name: string; items: Commitment[] };

const STATUS: Record<string, string> = { open: "Open", done: "Done", partly: "Partly done", missed: "Missed" };
const TONE: Record<string, string> = { done: "text-ok", partly: "text-warn", missed: "text-risk", open: "text-muted" };
const field = "rounded-md border border-line bg-surface px-3 py-2 text-sm";

function CloseOut({ c, onDone }: { c: Commitment; onDone: (w: Week) => void }) {
  const [status, setStatus] = useState("done");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  return (
    <form className="mt-2 flex flex-col gap-2" onSubmit={async (e) => {
      e.preventDefault();
      try {
        onDone(await api.post<Week>(`/commitments/${c.id}/close`, { status, note: note || null }));
      } catch (err) {
        setError((err as Error).message);
      }
    }}>
      <ErrorNote message={error} />
      <div className="flex gap-2">
        {(["done", "partly", "missed"] as const).map((s) => (
          <button type="button" key={s} onClick={() => setStatus(s)} className={`rounded-md border px-3 py-1.5 text-sm ${status === s ? "border-brand bg-brand text-brand-ink" : "border-line"}`}>{STATUS[s]}</button>
        ))}
      </div>
      {status !== "done" ? <input required value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why, briefly" className={field} /> : null}
      <Button type="submit" variant="plain">Close out</Button>
    </form>
  );
}

function MyWeek() {
  const [w, setW] = useState<Week | null>(null);
  const [draft, setDraft] = useState<string[]>(["", "", ""]);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<Week>("/commitments").then((x) => {
      setW(x);
      setDraft([0, 1, 2].map((i) => x.items[i]?.outcome ?? ""));
      setEditing(x.items.length === 0 && x.can_edit);
    }).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    try {
      const x = await api.put<Week>("/commitments", { outcomes: draft.filter((d) => d.trim()) });
      setW(x);
      setEditing(false);
    } catch (err) {
      setError((err as Error).message);
    }
  }
  if (!w) return <ErrorNote message={error} />;
  return (
    <>
      <PageTitle sub={`Week of ${fmtDay(w.week_start)} · set on Monday, close out on Friday`}>My Week</PageTitle>
      <ErrorNote message={error} />
      <Card title="Top 3 outcomes this week">
        {editing ? (
          <form onSubmit={save} className="flex flex-col gap-2">
            {draft.map((d, i) => (
              <input key={i} value={d} maxLength={300} onChange={(e) => setDraft(draft.map((x, j) => (j === i ? e.target.value : x)))} placeholder={`Outcome ${i + 1}${i ? " (optional)" : ""}`} className={field} required={i === 0} />
            ))}
            <Button type="submit">Save commitments</Button>
          </form>
        ) : w.items.length === 0 ? <Empty>No commitments set for this week.</Empty> : (
          <ol className="flex flex-col gap-3">
            {w.items.map((c) => (
              <li key={c.id} className="text-sm">
                <p className="font-medium">{c.rank}. {c.outcome}</p>
                <p className={`text-xs ${TONE[c.status]}`}>{STATUS[c.status]}{c.close_note ? ` · ${c.close_note}` : ""}</p>
                {w.closing && c.status === "open" ? <CloseOut c={c} onDone={setW} /> : null}
              </li>
            ))}
          </ol>
        )}
        {!editing && w.can_edit && w.items.length ? <Button className="mt-3" variant="plain" onClick={() => setEditing(true)}>Change</Button> : null}
      </Card>
    </>
  );
}

function MyScorecard() {
  const [s, setS] = useState<Scorecard | null>(null);
  useEffect(() => {
    api.get<Scorecard>("/kpis/me").then(setS).catch(() => null);
  }, []);
  return s ? <div className="mt-4"><Card title="My scorecard (only you and Bimad see this)"><ScorecardView s={s} /></Card></div> : null;
}

function TeamScorecards() {
  const [rows, setRows] = useState<Scorecard[] | null>(null);
  useEffect(() => {
    api.get<Scorecard[]>("/kpis/team").then(setRows).catch(() => null);
  }, []);
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-muted">Each person sees only their own. Facts, not a ranking.</p>
      {rows?.map((s) => <Card key={s.user_id} title={s.full_name}><ScorecardView s={s} /></Card>)}
    </div>
  );
}

function TeamWeek() {
  const [rows, setRows] = useState<TeamRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<TeamRow[]>("/commitments/team").then(setRows).catch((e: Error) => setError(e.message));
  }, []);
  return (
    <>
      <PageTitle sub="Each person's top 3 outcomes and how they closed out">Team week</PageTitle>
      <ErrorNote message={error} />
      <div className="flex flex-col gap-4">
        {rows?.length === 0 ? <Empty>No staff accounts yet.</Empty> : null}
        {rows?.map((r) => (
          <Card key={r.user_id} title={r.full_name}>
            {r.items.length === 0 ? <Empty>No commitments set yet.</Empty> : (
              <ol className="flex flex-col gap-1 text-sm">
                {r.items.map((c) => (
                  <li key={c.id}>{c.rank}. {c.outcome} <span className={`text-xs ${TONE[c.status]}`}>· {STATUS[c.status]}{c.close_note ? `: ${c.close_note}` : ""}</span></li>
                ))}
              </ol>
            )}
          </Card>
        ))}
      </div>
    </>
  );
}

function FounderWeek() {
  const [tab, setTab] = useState<"commitments" | "scorecards">("commitments");
  return (
    <>
      <div className="mb-2 flex gap-2">
        {(["commitments", "scorecards"] as const).map((k) => (
          <button key={k} onClick={() => setTab(k)} className={`rounded-md px-3 py-1.5 text-sm ${tab === k ? "bg-ink text-surface" : "border border-line"}`}>{k === "commitments" ? "Commitments" : "Scorecards"}</button>
        ))}
      </div>
      {tab === "commitments" ? <TeamWeek /> : <><PageTitle sub="Last 14 days">Scorecards</PageTitle><TeamScorecards /></>}
    </>
  );
}

export default function WeekPage() {
  const me = useMe();
  return me?.role === "founder" ? <FounderWeek /> : <><MyWeek /><MyScorecard /></>;
}
