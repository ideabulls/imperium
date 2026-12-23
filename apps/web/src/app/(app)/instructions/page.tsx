"use client";

import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Icon } from "@/components/icons";
import { SpecialComposer, MySpecial } from "@/components/special-instructions";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDay, fmtTime } from "@/lib/tasks";

type Item = { id: string; kind: string; text: string; task_id: string | null; task_number: number | null; initiative_number?: number | null; source: string; added_after_release: boolean };
type Sheet = { id: string; day: string; status: string; released_at: string | null; read_at: string | null; items: Item[] };
type OpenTask = { id: string; number: number; title: string; state: string; due_on: string | null; overdue: boolean };
type Row = { user_id: string; full_name: string; working: boolean; checkin_id: string | null; checkin_status: string; sheet: Sheet | null; open_tasks: OpenTask[] };
type Board = { day: string; released: boolean; rows: Row[] };

const KIND: Record<string, string> = { focus: "Focus", task: "Task", guidance: "Guidance", question: "Question" };
const CHECKIN: Record<string, string> = { submitted: "Checked in", open: "Not checked in", missed: "Missed check-in", none: "No check-in" };
const field = fieldClass;

function Composer({ row, day, onChange }: { row: Row; day: string; onChange: () => void }) {
  const [kind, setKind] = useState("focus");
  const [text, setText] = useState("");
  const [taskId, setTaskId] = useState("");
  const [error, setError] = useState<string | null>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api.post("/instructions/items", { user_id: row.user_id, day, kind, text, task_id: kind === "task" && taskId ? taskId : null });
      setText("");
      setTaskId("");
      onChange();
    } catch (err) {
      setError((err as Error).message);
    }
  }
  async function remove(id: string) {
    await api.del(`/instructions/items/${id}`).catch((e: Error) => setError(e.message));
    onChange();
  }
  const released = row.sheet?.status === "released";
  return (
    <Card title={row.full_name}>
      <p className="mb-2 flex flex-wrap gap-3 text-xs text-muted">
        <span className={row.checkin_status === "submitted" ? "text-ok" : ""}>{row.working ? CHECKIN[row.checkin_status] : "Not working today"}</span>
        <span>{row.open_tasks.length} open tasks</span>
        {released ? <span className={row.sheet?.read_at ? "text-ok" : "text-warn"}>{row.sheet?.read_at ? `Read ${fmtTime(row.sheet.read_at)}` : "Released, not read yet"}</span> : null}
      </p>
      <ErrorNote message={error} />
      {row.sheet?.items.length ? (
        <ul className="mb-3 divide-y divide-line text-sm">
          {row.sheet.items.map((i) => (
            <li key={i.id} className="flex items-start justify-between gap-2 py-2">
              <span>
                <span className="mr-2 text-xs font-medium uppercase text-muted">{KIND[i.kind]}</span>
                {i.task_number ? <span className="text-muted">#{i.task_number} </span> : null}
                {i.initiative_number ? <span className="text-xs text-brand">S-{i.initiative_number} </span> : null}
                {i.text}
                {i.source === "ai" ? <span className="ml-2 text-xs text-muted">(approved draft)</span> : null}
                {i.added_after_release ? <span className="ml-2 text-xs text-warn">added after release</span> : null}
              </span>
              {!released ? <button onClick={() => remove(i.id)} className="text-xs text-risk underline">Remove</button> : null}
            </li>
          ))}
        </ul>
      ) : <p className="mb-3 text-sm text-muted">No instructions yet.</p>}
      <form onSubmit={add} className="flex flex-col gap-2 sm:flex-row">
        <select value={kind} onChange={(e) => setKind(e.target.value)} className={field} aria-label="Kind">
          {Object.entries(KIND).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        {kind === "task" ? (
          <select value={taskId} onChange={(e) => { setTaskId(e.target.value); const t = row.open_tasks.find((x) => x.id === e.target.value); if (t && !text) setText(t.title); }} className={field} aria-label="Task">
            <option value="">Pick an open task</option>
            {row.open_tasks.map((t) => <option key={t.id} value={t.id}>#{t.number} {t.title}{t.overdue ? " (overdue)" : ""}</option>)}
          </select>
        ) : null}
        <input aria-label="Instruction" value={text} onChange={(e) => setText(e.target.value)} required maxLength={2000} placeholder={released ? "Add a correction (they will be notified)" : "What should they do or know today?"} className={`${field} flex-1`} />
        <Button type="submit" variant="plain">Add</Button>
      </form>
    </Card>
  );
}

function ReleaseScreen() {
  const [board, setBoard] = useState<Board | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<Board>("/instructions/board").then(setBoard).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  async function release() {
    setError(null);
    try {
      const r = await api.post<{ released: number; skipped_empty: number }>(`/instructions/release?day=${board?.day}`);
      setNote(`Released ${r.released} sheet${r.released === 1 ? "" : "s"}.${r.skipped_empty ? ` ${r.skipped_empty} empty sheet(s) not sent.` : ""}`);
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  if (!board) return <ErrorNote message={error} />;
  const pending = board.rows.filter((r) => r.sheet && r.sheet.status === "draft" && r.sheet.items.length).length;
  return (
    <>
      <PageTitle sub={`${fmtDay(board.day)} · write each sheet, then release all at once by 11:30 WAT`}>Daily Instructions</PageTitle>
      <div className="flex flex-col gap-4">
        <ErrorNote message={error} />
        {note ? <p className="rounded-md bg-ok/10 px-3 py-2 text-sm text-ok">{note}</p> : null}
        {board.rows.length === 0 ? <Empty>No staff accounts yet. Add them under People.</Empty> : board.rows.map((r) => <Composer key={r.user_id} row={r} day={board.day} onChange={load} />)}
        {board.rows.length ? (
          <div className="sticky bottom-20 md:bottom-4">
            <Button className="w-full shadow-lg" disabled={!pending} onClick={release}>
              {pending ? `Release ${pending} sheet${pending === 1 ? "" : "s"}` : "Nothing new to release"}
            </Button>
          </div>
        ) : null}
        <SpecialComposer people={board.rows} />
      </div>
    </>
  );
}

function MyInstructions() {
  const [sheet, setSheet] = useState<Sheet | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  // An email about an earlier day links to that day's sheet.
  const [day, setDay] = useState<string | null>(null);
  useEffect(() => {
    const d = new URLSearchParams(window.location.search).get("day");
    const past = d && /^\d{4}-\d{2}-\d{2}$/.test(d) && d !== new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" }) ? d : null;
    setDay(past);
    api.get<{ sheet: Sheet | null }>(`/instructions/today${past ? `?day=${past}` : ""}`).then((r) => setSheet(r.sheet)).catch((e: Error) => setError(e.message));
  }, []);
  async function confirm() {
    try {
      setSheet((await api.post<{ sheet: Sheet }>(`/instructions/today/read${day ? `?day=${day}` : ""}`)).sheet);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <>
      <PageTitle sub="Released by 11:30 WAT after Bimad's review">Daily Instructions</PageTitle>
      <ErrorNote message={error} />
      <MySpecial />
      {sheet === undefined ? null : !sheet ? (
        <Card title={day ? fmtDay(day) : "Today"} icon="clipboard"><Empty>{day ? "No instructions for you on that day." : "Not released yet. Carry on with your open tasks and weekly commitments."}</Empty></Card>
      ) : (
        <Card title={`${day ? fmtDay(day) : "Today"} · released ${fmtTime(sheet.released_at)}`} icon="clipboard" tone={sheet.read_at ? "ok" : "brand"}>
          <ol className="mb-4 flex flex-col gap-2.5">
            {sheet.items.map((i, n) => (
              <li key={i.id} className="flex gap-3 rounded-xl border border-line/70 bg-raised/40 p-3 text-sm">
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-brand/10 text-xs font-bold text-brand">{n + 1}</span>
                <span className="min-w-0">
                  <span className="mb-0.5 block text-[11px] font-semibold uppercase tracking-[0.1em] text-muted">
                    {KIND[i.kind]}{i.task_number ? ` · task #${i.task_number}` : ""}{i.initiative_number ? ` · S-${i.initiative_number}` : ""}{i.added_after_release ? " · added later" : ""}
                  </span>
                  {i.task_id ? <a className="font-medium text-ink hover:underline" href={`/tasks/${i.task_id}`}>{i.text}</a> : <span className="text-ink">{i.text}</span>}
                </span>
              </li>
            ))}
          </ol>
          {sheet.read_at ? (
            <p className="flex items-center gap-2 text-sm font-medium text-ok"><Icon name="check" size={16} strokeWidth={2.5} />You confirmed reading at {fmtTime(sheet.read_at)}.</p>
          ) : (
            <Button className="h-12 w-full text-[15px]" onClick={confirm}><Icon name="check" size={18} strokeWidth={2.25} />I have read these</Button>
          )}
        </Card>
      )}
    </>
  );
}

export default function InstructionsPage() {
  const me = useMe();
  return me?.role === "founder" ? <ReleaseScreen /> : <MyInstructions />;
}
