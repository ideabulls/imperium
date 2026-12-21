"use client";

import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Badge, Card, Empty, PageSkeleton, Tabs, type BadgeTone } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDay, fmtTime } from "@/lib/tasks";

const TOPICS = {
  employees: "Employees", responsibilities: "Responsibilities", customers: "Customers", vendors: "Vendors", finance: "Finance",
  operations: "Operations", projects: "Projects", procedures: "Company procedures", decisions: "Previous decisions", lessons: "Lessons learned",
};
type Topic = keyof typeof TOPICS;
const PER_TOPIC = 3;
const KIND: Record<string, string> = { knowledge: "Approved knowledge", decision: "Decisions", area: "Areas" };

type Rec = { kind: string; id: string; title: string; text: string };
type Q = {
  id: string; number: number; topic: Topic; question: string; expected_answer: string | null; key_terms: string[];
  record_kind: string | null; record_id: string | null; record_title: string | null; record_text: string | null;
  record_state: "none" | "gone" | "changed" | "ok"; status: "draft" | "approved"; drafted_by_name: string | null;
};
type Bank = { size: number; approved: number; questions: Q[] };

type Mark = "correct" | "incorrect" | "unsupported" | "outdated" | "retrieval_failure" | "coverage_gap";
const MARKS: Record<Mark, [string, BadgeTone, string]> = {
  correct: ["Correct", "ok", "Matches the verified answer"],
  incorrect: ["Incorrect", "risk", "Contradicts or misses the verified answer"],
  unsupported: ["Unsupported", "risk", "States something no record supports, even if true"],
  outdated: ["Outdated", "warn", "Was right before the record changed"],
  retrieval_failure: ["Record not found", "warn", "The right record exists, but search did not find it"],
  coverage_gap: ["No record yet", "neutral", "The company has not written this down"],
};
type Result = {
  id: string; topic: Topic; question: string; expected_answer: string | null; record_title: string | null; status: string;
  rank: number | null; mode: string | null; knows: boolean | null; answer: string | null; error: string | null;
  suggested: Mark | null; mark: Mark | null; note: string | null;
};
type Summary = { run_id: string; label: string; started_at: string; asked: number; answered: number; failed: number; marked: number; full: boolean; running: boolean; marks: Partial<Record<Mark, number>>; cost_usd: number };
type Run = Summary & { results: Result[] };
type Runs = { planned: { label: string; day: string }[]; runs: Summary[] };

export function MemoryTest({ founder }: { founder: boolean }) {
  const [tab, setTab] = useState<"questions" | "results">("questions");
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-muted">
        Thirty questions with verified answers show whether Imperium remembers the company. Joy writes them, Bimad approves them.
        Every Saturday a free search check looks for the right record. On four days Imperium answers them all and Bimad marks the answers.
      </p>
      {founder ? <Tabs label="Memory test" value={tab} onChange={setTab} items={[["questions", "Questions"], ["results", "Answers to mark"]]} /> : null}
      {tab === "questions" ? <Questions founder={founder} /> : <Results />}
    </div>
  );
}

function Questions({ founder }: { founder: boolean }) {
  const [bank, setBank] = useState<Bank | null>(null);
  const [records, setRecords] = useState<Rec[]>([]);
  const [open, setOpen] = useState<string | null>(null); // a question id, or "new:<topic>"
  const [error, setError] = useState<string | null>(null);
  const [told, setTold] = useState(false);
  const load = useCallback(() => { api.get<Bank>("/memory-test/questions").then(setBank).catch((e: Error) => setError(e.message)); }, []);
  useEffect(load, [load]);
  useEffect(() => { api.get<Rec[]>("/memory-test/records").then(setRecords).catch(() => null); }, []);
  async function run(work: () => Promise<unknown>) {
    setError(null);
    try { await work(); load(); } catch (e) { setError((e as Error).message); }
  }
  if (!bank) return error ? <ErrorNote message={error} /> : <PageSkeleton />;
  const drafts = bank.questions.filter((q) => q.status === "draft").length;
  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <Badge tone={bank.approved >= bank.size ? "ok" : "warn"}>{bank.approved} of {bank.size} approved</Badge>
        {drafts ? <span className="text-sm text-muted">{drafts} waiting for Bimad</span> : null}
        {!founder && drafts ? (
          <Button variant="plain" className="ml-auto" disabled={told} onClick={() => run(async () => { await api.post("/memory-test/ready"); setTold(true); })}>
            {told ? "Bimad has been told" : "Tell Bimad they are ready"}
          </Button>
        ) : null}
      </div>
      <ErrorNote message={error} />
      <div className="grid items-start gap-3 lg:grid-cols-2">
        {(Object.keys(TOPICS) as Topic[]).map((t) => {
          const rows = bank.questions.filter((q) => q.topic === t);
          const adding = `new:${t}`;
          return (
            <Card key={t} title={`${TOPICS[t]} (${rows.length} of ${PER_TOPIC})`}>
              {rows.length ? (
                <ul className="flex flex-col divide-y divide-line/60">
                  {rows.map((q) => (
                    <li key={q.id} className="py-3 first:pt-0">
                      {open === q.id
                        ? <QuestionForm topic={t} q={q} records={records} onDone={() => { setOpen(null); load(); }} onCancel={() => setOpen(null)} />
                        : <QuestionView q={q} founder={founder} onEdit={() => setOpen(q.id)} act={(action) => run(() => api.post(`/memory-test/questions/${q.id}/actions`, { action }))} />}
                    </li>
                  ))}
                </ul>
              ) : open === adding ? null : <Empty>No question yet.</Empty>}
              {open === adding
                ? <div className={rows.length ? "border-t border-line/60 pt-3" : ""}><QuestionForm topic={t} records={records} onDone={() => { setOpen(null); load(); }} onCancel={() => setOpen(null)} /></div>
                : <Button variant={rows.length >= PER_TOPIC ? "ghost" : "plain"} className="mt-2" onClick={() => setOpen(adding)}>Add a question</Button>}
            </Card>
          );
        })}
      </div>
    </>
  );
}

function QuestionView({ q, founder, onEdit, act }: { q: Q; founder: boolean; onEdit: () => void; act: (a: "approve" | "retire") => void }) {
  const approved = q.status === "approved";
  return (
    <div className="text-sm">
      <p className="flex flex-wrap items-center gap-2 font-semibold text-ink">{q.question} <Badge tone={approved ? "ok" : "warn"}>{approved ? "Approved" : "Draft"}</Badge></p>
      {q.expected_answer ? <p className="mt-1 whitespace-pre-line text-ink">{q.expected_answer}</p> : null}
      {q.key_terms.length ? <p className="mt-1 text-xs text-muted">Must contain: {q.key_terms.join(", ")}</p> : null}
      {q.record_state === "none" ? <p className="mt-1 text-xs text-muted">No record proves this yet, so it counts as a gap until there is one.</p> : null}
      {q.record_state === "gone" ? <p className="mt-1 text-xs font-medium text-risk">Its record is no longer in force. Edit the question and choose another.</p> : null}
      {q.record_title ? (
        <details className="mt-1 text-xs text-muted">
          <summary className="cursor-pointer">Proved by: {q.record_title}</summary>
          <p className="mt-1 whitespace-pre-line rounded-lg bg-raised px-2.5 py-1.5">{q.record_text}</p>
        </details>
      ) : null}
      {q.record_state === "changed" ? <p className="mt-1 text-xs font-medium text-risk">The record changed after you approved this answer. Check it, then confirm or edit.</p> : null}
      {founder || !approved ? (
        <div className="mt-2 flex flex-wrap gap-2">
          {founder && (!approved || q.record_state === "changed") ? <Button onClick={() => act("approve")}>{approved ? "Still right" : "Approve"}</Button> : null}
          <Button variant="plain" onClick={onEdit}>Edit</Button>
          {founder ? <Button variant="ghost" onClick={() => act("retire")}>Remove</Button> : null}
        </div>
      ) : null}
    </div>
  );
}

function QuestionForm({ topic, q, records, onDone, onCancel }: { topic: Topic; q?: Q; records: Rec[]; onDone: () => void; onCancel: () => void }) {
  const [rec, setRec] = useState(q?.record_id && q.record_state !== "gone" ? `${q.record_kind}:${q.record_id}` : "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const chosen = records.find((r) => `${r.kind}:${r.id}` === rec);
  const label = "flex flex-col gap-1 text-xs font-medium text-muted";
  return (
    <form className="flex flex-col gap-2.5" onSubmit={async (e) => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      const s = (k: string) => String(f.get(k) ?? "").trim();
      const body = {
        topic, question: s("question"), expected_answer: s("expected") || null,
        key_terms: s("terms").split(";").map((t) => t.trim()).filter(Boolean),
        record_kind: rec ? rec.split(":")[0] : null, record_id: rec ? rec.split(":")[1] : null,
      };
      setBusy(true); setError(null);
      try {
        await (q ? api.put(`/memory-test/questions/${q.id}`, body) : api.post("/memory-test/questions", body));
        onDone();
      } catch (err) { setError((err as Error).message); setBusy(false); }
    }}>
      <label className={label}>Question
        <input name="question" required minLength={5} maxLength={500} defaultValue={q?.question} className={fieldClass} />
      </label>
      <label className={label}>Record that proves the answer
        <select value={rec} onChange={(e) => setRec(e.target.value)} className={`${fieldClass} w-full`}>
          <option value="">No record yet</option>
          {Object.entries(KIND).map(([k, l]) => (
            <optgroup key={k} label={l}>{records.filter((r) => r.kind === k).map((r) => <option key={r.id} value={`${k}:${r.id}`}>{r.title}</option>)}</optgroup>
          ))}
        </select>
      </label>
      {chosen ? (
        <>
          <p className="whitespace-pre-line rounded-lg bg-raised px-2.5 py-1.5 text-xs text-muted">{chosen.text}</p>
          <label className={label}>Expected answer, from the record
            <textarea name="expected" required rows={2} maxLength={2000} defaultValue={q?.expected_answer ?? ""} className={fieldClass} />
          </label>
          <label className={label}>Words a right answer must contain, separated by ;
            <input name="terms" required defaultValue={q?.key_terms.join("; ")} placeholder="e.g. Abdul; 50,000" className={fieldClass} />
          </label>
        </>
      ) : null}
      <ErrorNote message={error} />
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>Save draft</Button>
        <Button type="button" variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

function Results() {
  const [runs, setRuns] = useState<Runs | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const show = useCallback((id: string) => api.get<Run>(`/memory-test/runs/${id}`).then(setRun).catch((e: Error) => setError(e.message)), []);
  const load = useCallback(() => {
    api.get<Runs>("/memory-test/runs").then((r) => { setRuns(r); if (r.runs[0]) void show(r.runs[0].run_id); }).catch((e: Error) => setError(e.message));
  }, [show]);
  useEffect(load, [load]);
  const live = run?.running ? run.run_id : null;
  useEffect(() => {
    if (!live) return;
    const t = setInterval(() => void show(live), 5000);
    return () => clearInterval(t);
  }, [live, show]);
  async function act(work: () => Promise<Run>) {
    setBusy(true); setError(null);
    try {
      const r = await work();
      setRun(r);
      setRuns(await api.get<Runs>("/memory-test/runs"));
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }
  if (!runs) return error ? <ErrorNote message={error} /> : <PageSkeleton />;
  const easy = run?.results.filter((r) => !r.mark && r.suggested === "correct").length ?? 0;
  return (
    <>
      <Card title="Test days">
        <p className="text-sm text-ink">{runs.planned.map((p) => `${p.label}: ${fmtDay(p.day)}`).join(" · ")}</p>
        <p className="mt-1 text-xs text-muted">These run by themselves at 06:00 WAT once 30 questions are approved. A run costs about USD 1.</p>
        <Button variant="plain" className="mt-3" disabled={busy || !!run?.running} onClick={() => act(() => api.post<Run>("/memory-test/runs"))}>Run a test now</Button>
        <p className="mt-1.5 text-xs text-muted">With fewer than 30 approved questions this is a trial and does not count towards Memory Accuracy.</p>
      </Card>
      <ErrorNote message={error} />
      {!run ? <Empty>No test has run yet.</Empty> : (
        <>
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <select aria-label="Test" value={run.run_id} onChange={(e) => void show(e.target.value)} className={fieldClass}>
              {runs.runs.map((r) => <option key={r.run_id} value={r.run_id}>{r.label}, {fmtTime(r.started_at)}</option>)}
            </select>
            <span className="text-muted">{run.running ? `Imperium is answering: ${run.answered} of ${run.asked}` : `${run.marked} of ${run.asked} marked`} · USD {run.cost_usd.toFixed(2)}</span>
            {easy && !run.running ? <Button className="sm:ml-auto" disabled={busy} onClick={() => act(() => api.post<Run>(`/memory-test/runs/${run.run_id}/confirm-correct`))}>Confirm the {easy} suggested as correct</Button> : null}
          </div>
          {!run.running && run.answered < run.asked ? (
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-warn/30 bg-warn/10 px-4 py-3 text-sm text-ink">
              {run.asked - run.answered === 1 ? "1 question has" : `${run.asked - run.answered} questions have`} no answer yet because Claude could not be reached or the budget is used up.
              <Button variant="plain" disabled={busy} onClick={() => act(() => api.post<Run>(`/memory-test/runs/${run.run_id}/continue`))}>Try again</Button>
            </div>
          ) : null}
          <p className="flex flex-wrap gap-2">
            {(Object.keys(MARKS) as Mark[]).filter((m) => run.marks[m]).map((m) => <Badge key={m} tone={MARKS[m][1]}>{MARKS[m][0]}: {run.marks[m]}</Badge>)}
          </p>
          <ul className="flex flex-col gap-3">
            {run.results.map((r) => <ResultCard key={r.id} r={r} busy={busy} onMark={(mark) => act(() => api.put<Run>(`/memory-test/results/${r.id}`, { mark }))} />)}
          </ul>
        </>
      )}
    </>
  );
}

function ResultCard({ r, busy, onMark }: { r: Result; busy: boolean; onMark: (m: Mark) => void }) {
  const [change, setChange] = useState(false);
  const picked = r.mark && !change;
  const source = r.mode === "library" ? "Answered from an approved answer" : r.mode === "none" ? "Nothing found, so Claude was not asked" : "Answered by Claude from the records";
  return (
    <li className="rounded-2xl border border-line/70 bg-surface/95 p-4 text-sm shadow-card">
      <p className="flex flex-wrap items-center gap-2 font-semibold text-ink">
        {r.question}
        {r.mark ? <Badge tone={MARKS[r.mark][1]}>{MARKS[r.mark][0]}</Badge> : null}
      </p>
      <p className="text-xs text-muted">{TOPICS[r.topic]}</p>
      {r.status !== "answered" ? <p className="mt-2 text-muted">{r.status === "failed" ? `No answer: ${r.error}` : "Waiting for an answer"}</p> : (
        <>
          <div className="mt-2 grid gap-3 md:grid-cols-2">
            <div><p className="text-xs font-medium text-muted">Verified answer</p><p className="whitespace-pre-line text-ink">{r.expected_answer ?? "None: no record yet"}</p></div>
            <div><p className="text-xs font-medium text-muted">Imperium answered</p><p className="whitespace-pre-line text-ink">{r.knows ? r.answer : `Did not know. ${r.answer ?? ""}`}</p></div>
          </div>
          <p className="mt-2 text-xs text-muted">
            Record: {r.record_title ? `${r.record_title}, ${r.rank ? `given to Imperium in place ${r.rank}` : "not found by search"}` : "none"} · {source}
          </p>
          {picked ? <button onClick={() => setChange(true)} className="mt-2 text-xs font-medium text-brand hover:underline">Change the mark</button> : (
            <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label={`Mark: ${r.question}`}>
              {(Object.keys(MARKS) as Mark[]).map((m) => (
                <Button key={m} variant={m === r.suggested && !r.mark ? "primary" : "plain"} title={MARKS[m][2]} disabled={busy} onClick={() => { setChange(false); onMark(m); }}>
                  {MARKS[m][0]}{m === r.suggested && !r.mark ? " (suggested)" : ""}
                </Button>
              ))}
            </div>
          )}
        </>
      )}
    </li>
  );
}
