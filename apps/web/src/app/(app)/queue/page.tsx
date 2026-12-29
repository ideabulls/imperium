"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CorrectionFields, NO_CORRECTION, type Correction } from "@/components/correction-fields";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { StrategyCard } from "@/components/strategy-card";
import { AiTag, Badge, Card, Empty, PageSkeleton, PageTitle, Tabs, type BadgeTone } from "@/components/ui";
import { api } from "@/lib/api";
import type { ProposalRow } from "@/lib/plan-tasks";
import { fmtDay, fmtTime } from "@/lib/tasks";

type Draft = {
  id: string;
  capability_key: string;
  subject_name: string | null;
  risk: "low" | "medium" | "high";
  review_window: number;
  title: string;
  body: Record<string, unknown>;
  rationale: string | null;
  created_at: string;
};
type Followup = { id: string; full_name: string; question: string; ask_on: string; status: string; answer: unknown; answered_at: string | null };
type Person = { id: string; full_name: string; role: string };

const WINDOW: Record<number, string> = { 1: "11:00 window", 2: "13:00 window", 3: "16:00 window" };
const RISK: Record<string, BadgeTone> = { low: "ok", medium: "warn", high: "risk" };
const field = fieldClass;

function mainText(d: Draft) {
  const b = d.body;
  if (d.capability_key === "ask.answer") return String(b.answer ?? "");
  return String(b.text ?? b.question ?? b.title ?? b.answer ?? JSON.stringify(b));
}

function DraftCard({ d, onDone }: { d: Draft; onDone: () => void }) {
  const [mode, setMode] = useState<"view" | "edit" | "reject">("view");
  const [text, setText] = useState(mainText(d));
  const [why, setWhy] = useState("");
  const [fix, setFix] = useState<Correction>(NO_CORRECTION);
  const [error, setError] = useState<string | null>(null);
  const key = d.capability_key === "ask.answer" ? "answer" : "text" in d.body ? "text" : "question" in d.body ? "question" : "title" in d.body ? "title" : "answer" in d.body ? "answer" : null;
  async function decide(decision: "approve" | "reject", extra: Record<string, unknown> = {}) {
    setError(null);
    try {
      await api.post(`/queue/${d.id}/decide`, { decision, ...extra });
      onDone();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <li className="py-4 first:pt-1">
      <p className="mb-2 flex flex-wrap items-center gap-2 text-xs text-muted">
        <AiTag status="draft, waiting for you" />
        <Badge tone={RISK[d.risk] ?? "neutral"}>{d.risk} risk</Badge>
        <span className="font-medium text-ink">{d.title}</span>
      </p>
      {d.capability_key === "ask.answer" ? <p className="mb-1 text-sm text-muted">Question: {String(d.body.question ?? "")}</p> : null}
      {["email.special", "email.exception"].includes(d.capability_key) ? (
        <p className="mb-1 text-sm text-muted">
          To {(d.body.names as string[]).join(", ")} · Subject: <span className="text-ink">{String(d.body.subject)}</span>
        </p>
      ) : null}
      <p className="ai-edge rounded-xl border border-ai/20 bg-ai/[0.04] whitespace-pre-line px-3.5 py-2.5 text-sm leading-relaxed text-ink">{mainText(d)}</p>
      {d.rationale ? <p className="mt-1.5 whitespace-pre-line text-xs text-muted">{d.capability_key === "email.special" ? "" : d.capability_key === "sales.prospect" ? "Flags: " : "Why: "}{d.rationale}</p> : null}
      {d.capability_key === "sales.prospect" ? (
        <a href={`/sales?company=${String(d.body.company_id ?? "")}`} className="text-xs text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">See the evidence and score</a>
      ) : null}
      <ErrorNote message={error} />
      {mode === "view" ? (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button onClick={() => decide("approve")}>Approve</Button>
          {key && d.capability_key !== "sales.prospect" ? <Button variant="plain" onClick={() => setMode("edit")}>Edit</Button> : null}
          <Button variant="danger" onClick={() => { setMode("reject"); setText(""); }}>Reject</Button>
        </div>
      ) : (
        <form className="mt-2 flex flex-col gap-2" onSubmit={(e) => {
          e.preventDefault();
          if (mode === "edit" && key) void decide("approve", { edited_body: { ...d.body, [key]: text }, reason: why || null, ...fix });
          else void decide("reject", { reason: text, ...fix });
        }}>
          <textarea rows={mode === "edit" && text.length > 400 ? 14 : 3} required value={text} onChange={(e) => setText(e.target.value)} className={field} aria-label={mode === "reject" ? "Reason for rejecting" : "Edited text"}
            placeholder={mode === "reject" ? "Why is it rejected?" : undefined} />
          {mode === "reject" || text !== mainText(d) ? <CorrectionFields value={fix} onChange={setFix} /> : null}
          {mode === "edit" && text !== mainText(d) ? (
            <input value={why} onChange={(e) => setWhy(e.target.value)} maxLength={1000} className={field} aria-label="Why did you change it?" placeholder="Why did you change it? (optional)" />
          ) : null}
          <div className="flex gap-2">
            <Button type="submit" variant={mode === "reject" ? "danger" : "primary"}>{mode === "reject" ? "Reject" : "Approve edited"}</Button>
            <Button type="button" variant="plain" onClick={() => { setMode("view"); setText(mainText(d)); setWhy(""); setFix(NO_CORRECTION); }}>Back</Button>
          </div>
        </form>
      )}
    </li>
  );
}

function Approvals() {
  const [drafts, setDrafts] = useState<Draft[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<Draft[]>("/queue").then(setDrafts).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  if (!drafts) return error ? <ErrorNote message={error} /> : <PageSkeleton />;
  if (drafts.length === 0)
    return <Card title="Waiting for you" icon="check" tone="ok"><Empty>Nothing to approve. From Sprint 5, the morning analysis puts its proposals here.</Empty></Card>;
  const groups = new Map<string, Draft[]>();
  for (const d of drafts) {
    const k = `${WINDOW[d.review_window]} · ${d.subject_name ?? "Company"}`;
    groups.set(k, [...(groups.get(k) ?? []), d]);
  }
  const lows = drafts.filter((d) => d.risk === "low").map((d) => d.id);
  async function batch() {
    try {
      await api.post("/queue/batch-approve", { ids: lows });
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <div className="flex flex-col gap-4">
      <ErrorNote message={error} />
      <div className="flex flex-wrap items-center gap-3">
        <p className="text-sm text-muted"><b className="font-semibold text-ink">{drafts.length}</b> waiting for your decision</p>
        {lows.length ? <Button variant="plain" className="ml-auto" onClick={batch}><span className="h-2 w-2 rounded-full bg-ok-fill" aria-hidden="true" />Approve all {lows.length} low-risk items</Button> : null}
      </div>
      {[...groups.entries()].map(([k, ds]) => (
        <Card key={k} title={k} icon="shield">
          <ul className="divide-y divide-line/60">{ds.map((d) => d.capability_key === "strategy.propose"
            ? <StrategyCard key={d.id} d={d} onDone={load} />
            : <DraftCard key={d.id} d={d} onDone={load} />)}</ul>
        </Card>
      ))}
    </div>
  );
}

function Followups() {
  const [show, setShow] = useState<"open" | "answered">("open");
  const [rows, setRows] = useState<Followup[] | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [who, setWho] = useState("");
  const [q, setQ] = useState("");
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<Followup[]>(`/followups?status=${show}`).then(setRows).catch((e: Error) => setError(e.message));
  }, [show]);
  useEffect(load, [load]);
  useEffect(() => {
    api.get<Person[]>("/users/directory").then((p) => setPeople(p.filter((x) => x.role !== "founder"))).catch(() => null);
  }, []);
  async function ask(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api.post("/followups", { user_id: who, question: q });
      setQ("");
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }
  return (
    <div className="flex flex-col gap-4">
      <Card title="Ask someone">
        <form onSubmit={ask} className="flex flex-col gap-2">
          <select required value={who} onChange={(e) => setWho(e.target.value)} className={field} aria-label="Person">
            <option value="">Who?</option>
            {people.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
          </select>
          <input aria-label="Your question" required minLength={3} maxLength={500} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Your question" className={field} />
          <p className="text-xs text-muted">Asked first in their next check-in, or at the top of today&apos;s if it is still open.</p>
          <Button type="submit">Add follow-up</Button>
        </form>
      </Card>
      <ErrorNote message={error} />
      <div>
        <Tabs label="Follow-ups shown" value={show} onChange={setShow} items={[["open", "Waiting"], ["answered", "Answered"]]} />
      </div>
      <Card title={show === "open" ? "Waiting for an answer" : "Answered"}>
        {!rows ? null : rows.length === 0 ? <Empty>None.</Empty> : (
          <ul className="divide-y divide-line text-sm">
            {rows.map((f) => (
              <li key={f.id} className="py-2">
                <p className="text-xs text-muted">{f.full_name} · {f.status === "pending" ? `asks on ${fmtDay(f.ask_on)}` : f.status === "asked" ? "in today's check-in" : `answered ${fmtTime(f.answered_at)}`}</p>
                <p className="font-medium">{f.question}</p>
                {f.answer ? <p>{String(f.answer)}</p> : null}
                {show === "open" ? (
                  <button onClick={() => api.post(`/followups/${f.id}/cancel`).then(load).catch((e: Error) => setError(e.message))} className="text-xs text-risk underline">Cancel</button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

// Task changes are decided on Strategic Planning; this only points there.
function TaskChanges() {
  const [rows, setRows] = useState<ProposalRow[]>([]);
  useEffect(() => { api.get<ProposalRow[]>("/plan-tasks?open_only=true").then((r) => setRows(r.filter((x) => x.status === "pending"))).catch(() => null); }, []);
  if (!rows.length) return null;
  return (
    <div className="mb-4">
      <Card title="Task changes waiting for you" icon="tasks" tone="brand">
        <ul className="flex flex-col gap-2 text-sm">
          {rows.map((r) => (
            <li key={r.id}><Link href={`/planning?tasks=${r.id}`} className="font-medium text-brand hover:underline">{r.kind === "quarter" ? `Employee tasks for ${r.period}: ${r.waiting_for_you} waiting` : `Urgent${r.about_name ? ` for ${r.about_name}` : ""}: ${r.request}`}</Link></li>
          ))}
        </ul>
      </Card>
    </div>
  );
}

export default function QueuePage() {
  const [tab, setTab] = useState<"approvals" | "followups">("approvals");
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("tab") === "followups") setTab("followups");
  }, []);
  return (
    <>
      <PageTitle eyebrow="Executive" sub="Nothing Imperium proposes reaches anyone until you approve it.">Verification Queue</PageTitle>
      <div className="mb-4">
        <Tabs label="Queue sections" value={tab} onChange={setTab} items={[["approvals", "Approvals"], ["followups", "Follow-ups"]]} />
      </div>
      {tab === "approvals" ? <><TaskChanges /><Approvals /></> : <Followups />}
    </>
  );
}
