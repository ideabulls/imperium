"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ChoiceRow } from "@/components/choice-row";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Icon, type IconName } from "@/components/icons";
import { AiTag, Badge, Card, Empty, Loading } from "@/components/ui";
import { api } from "@/lib/api";
import type { Source } from "@/lib/strategy";
import { fmtDay, fmtTime } from "@/lib/tasks";

type Mark = "useful" | "partly_useful" | "not_useful";
type Item = { kind: string; text: string; why: string; sources: Source[]; hypothesis_id: string | null; mark: Mark | null };
type Question = { person: string; question: string; state: "waiting_for_bimad" | "asked" | "answered" | "refused" | "cancelled"; answer: string | null };
type Hypothesis = {
  id: string; number: number; kind: string; statement: string; status: "unproven" | "supported" | "weakened" | "confirmed" | "rejected";
  rivals: string[]; evidence_for: Source[]; evidence_against: Source[]; missing: { what: string; person: string | null; question: string }[];
  first_seen: string; last_seen: string; verdict_note: string | null; questions: Question[]; proposal: string | null;
};
type Note = { day: string; status: "none" | "running" | "ready" | "off"; headline: string | null; reason: string | null; items: Item[]; hypotheses: Hypothesis[]; generated_at: string | null; cost_usd: number; read: number; new: number };

// In the order Bimad asked for.
const KINDS: [string, string, IconName][] = [
  ["signal", "New business signals", "radar"],
  ["pattern", "Emerging patterns", "layers"],
  ["opportunity", "Strategic opportunities", "growth"],
  ["contradiction", "Contradictions", "alert"],
  ["missing_evidence", "Missing evidence", "notebook"],
  ["investigation", "Recommended investigations", "target"],
  ["action", "Proposed actions", "rocket"],
];
const MARKS: [Mark, string][] = [["useful", "Useful"], ["partly_useful", "Partly useful"], ["not_useful", "Not useful"]];
const RECORD: Record<string, string> = {
  checkin_item: "Check-in", daily_log: "Daily Log", hub_post: "Company Context", task: "Task", meeting: "Meeting", decision: "Decision",
  knowledge_unit: "Approved knowledge", objective: "Objective", initiative: "Strategy", sales_company: "Prospect",
  founder_fact: "Your record", founder_note: "Your record",
  plan_figure: "Your planning figure", plan_target: "Target you approved",
};
const STANDING: Record<Hypothesis["status"], [string, "neutral" | "ok" | "warn" | "brand" | "risk"]> = {
  unproven: ["Unproven", "neutral"], supported: ["Supported, not proven", "brand"], weakened: ["Weakened", "warn"], confirmed: ["Confirmed by you", "ok"], rejected: ["Rejected by you", "risk"],
};

const ASKED: Record<Question["state"], string> = {
  waiting_for_bimad: "waiting for your approval", asked: "asked, no answer yet", answered: "answered", refused: "you refused this question", cancelled: "cancelled",
};
const PROPOSAL: Record<string, string> = { draft: "Its strategy proposal is in your queue.", approved: "It became an approved strategy.", rejected: "You rejected its strategy proposal." };

const href = (s: Source) => (s.record === "task" ? `/tasks/${s.id}` : s.record === "hub_post" ? `/context#${s.id}` : null);

export function Sources({ rows }: { rows: Source[] }) {
  return (
    <ul className="flex flex-col gap-2 text-sm">
      {rows.map((s) => {
        const to = href(s);
        const name = [RECORD[s.record] ?? s.record, s.who, s.day ? fmtDay(s.day) : null].filter(Boolean).join(" · ");
        return (
          <li key={s.id} className="rounded-lg border border-line/70 bg-surface p-3">
            <p className="flex flex-wrap items-center gap-2 text-xs text-muted">
              <Badge tone={s.label === "verified" ? "ok" : "neutral"} dot={false}>{s.label === "verified" ? "Confirmed" : "Reported, not checked"}</Badge>
              {to ? <Link href={to} className="font-medium text-brand hover:underline">{name}</Link> : name}
            </p>
            {s.shows ? <p className="mt-1.5 text-ink">{s.shows}</p> : null}
            <p className={`mt-1.5 ${s.shows ? "text-xs text-muted" : "text-ink"}`}>{s.text || s.title}</p>
          </li>
        );
      })}
    </ul>
  );
}

function HypothesisCard({ h, onChange }: { h: Hypothesis; onChange: (h: Hypothesis) => void }) {
  const [rejecting, setRejecting] = useState(false);
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  async function propose() {
    setBusy(true); setError(null);
    try {
      setSent((await api.post<{ message: string }>(`/strategy/hypotheses/${h.id}/propose`)).message);
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }
  const decided = h.status === "confirmed" || h.status === "rejected";
  async function decide(verdict: "confirmed" | "rejected" | "reopen") {
    setBusy(true); setError(null);
    try {
      onChange(await api.post<Hypothesis>(`/strategy/hypotheses/${h.id}/verdict`, { verdict, note: verdict === "rejected" ? why : null }));
      setRejecting(false); setWhy("");
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }
  return (
    <div className="flex flex-col gap-3 rounded-xl border border-ai/25 bg-ai/[0.05] p-4 text-sm">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
        <Badge tone={STANDING[h.status][1]}>{STANDING[h.status][0]}</Badge>
        <span>Hypothesis {h.number} · first seen {fmtDay(h.first_seen)}{h.last_seen !== h.first_seen ? `, last changed ${fmtDay(h.last_seen)}` : ""}</span>
      </div>
      <p className="font-medium text-ink">{h.statement}</p>
      {h.rivals.length ? (
        <div>
          <p className="font-medium text-ink">What else could explain it</p>
          <ul className="mt-1 list-disc pl-5 text-ink">{h.rivals.map((r) => <li key={r}>{r}</li>)}</ul>
        </div>
      ) : null}
      {h.missing.length ? (
        <div>
          <p className="font-medium text-ink">What is still missing</p>
          <ul className="mt-1 list-disc pl-5 text-ink">
            {h.missing.map((m, n) => <li key={n}>{m.what}</li>)}
          </ul>
        </div>
      ) : null}
      {h.questions.length ? (
        <div>
          <p className="font-medium text-ink">Questions to staff</p>
          <ul className="mt-1 flex flex-col gap-1.5">
            {h.questions.map((q, n) => (
              <li key={n} className="text-ink">
                {q.person}: {q.question} <span className="text-muted">({ASKED[q.state]})</span>
                {q.answer ? <span className="mt-0.5 block border-l-2 border-line pl-2.5">{q.answer}</span> : null}
              </li>
            ))}
          </ul>
          {h.questions.some((q) => q.state === "waiting_for_bimad") ? <Link href="/queue" className="mt-1.5 inline-block font-medium text-brand hover:underline">Approve in the queue</Link> : null}
        </div>
      ) : null}
      <details>
        <summary className="cursor-pointer font-medium text-brand">
          Evidence: {h.evidence_for.length} for, {h.evidence_against.length} against
        </summary>
        <div className="mt-2 flex flex-col gap-3">
          {h.evidence_for.length ? <div><p className="mb-1.5 text-xs font-medium text-muted">For</p><Sources rows={h.evidence_for} /></div> : null}
          {h.evidence_against.length ? <div><p className="mb-1.5 text-xs font-medium text-muted">Against</p><Sources rows={h.evidence_against} /></div> : null}
        </div>
      </details>
      {h.verdict_note ? <p className="text-ink"><span className="font-medium">Your reason:</span> {h.verdict_note}</p> : null}
      {h.proposal && PROPOSAL[h.proposal] ? <p className="text-ink">{PROPOSAL[h.proposal]}</p> : null}
      {sent ? <p role="status" className="text-ink">{sent}</p> : null}
      <ErrorNote message={error} />
      {rejecting ? (
        <form className="flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); void decide("rejected"); }}>
          <textarea required minLength={3} maxLength={1000} rows={2} value={why} onChange={(e) => setWhy(e.target.value)} className={fieldClass} aria-label="Why you reject it" placeholder="Why? Imperium reads this, so it does not suggest it again." />
          <div className="flex gap-2">
            <Button type="submit" variant="danger" disabled={busy}>Reject it</Button>
            <Button type="button" variant="plain" onClick={() => setRejecting(false)}>Back</Button>
          </div>
        </form>
      ) : (
        <div className="flex flex-wrap gap-2">
          {h.status !== "rejected" && !sent && h.proposal !== "draft" && h.proposal !== "approved" ? (
            <Button variant="ai" disabled={busy} onClick={propose}><Icon name="sparkle" size={16} />Make a strategy proposal</Button>
          ) : null}
          {decided ? (
            <Button variant="plain" disabled={busy} onClick={() => decide("reopen")}>Open it again</Button>
          ) : (
            <>
              <Button variant="plain" disabled={busy} onClick={() => decide("confirmed")}>It is true</Button>
              <Button variant="plain" disabled={busy} onClick={() => setRejecting(true)}>It is wrong</Button>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export function IntelligenceNote() {
  const [note, setNote] = useState<Note | null>(null);
  const [watched, setWatched] = useState<Hypothesis[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<Note>("/strategy/note").then(setNote).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  const running = note?.status === "running";
  // After the brief, the note takes a minute or two more: keep looking while it is written.
  useEffect(() => {
    if (!running) return;
    const t = setInterval(load, 8000);
    return () => clearInterval(t);
  }, [running, load]);

  async function send(path: string, body?: unknown) {
    setError(null);
    try {
      setNote(await api.post<Note>(path, body));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  function changed(h: Hypothesis) {
    const swap = (rows: Hypothesis[]) => rows.map((x) => (x.id === h.id ? h : x));
    setNote((n) => (n ? { ...n, hypotheses: swap(n.hypotheses) } : n));
    setWatched((w) => (w ? swap(w) : w));
  }
  async function watch() {
    setError(null);
    try {
      setWatched(await api.get<Hypothesis[]>("/strategy/hypotheses"));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (!note) return error ? <ErrorNote message={error} /> : <Loading />;
  const hyp = new Map(note.hypotheses.map((h) => [h.id, h]));
  const shown = new Set<string>();
  return (
    <Card title="Strategic Intelligence Note" icon="sparkle" tone="ai">
      <div className="flex flex-col gap-5">
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
          <AiTag status={running ? "Writing now" : note.status === "ready" ? "Analysis, not fact" : undefined} running={running} />
          <span>Only you see this.</span>
          {note.status === "ready" && note.generated_at ? <span>Written {fmtTime(note.generated_at)}{note.new ? ` from ${note.new} new and ${note.read - note.new} older records` : ""}{note.cost_usd ? ` · cost USD ${note.cost_usd.toFixed(2)}` : ""}</span> : null}
        </div>
        <ErrorNote message={error} />
        {running ? <p className="text-sm text-ink">Comparing today&apos;s reports with everything else the company knows. This takes a minute or two.</p> : null}
        {note.status === "none" ? <Empty>Written after the 10:30 brief on working days.</Empty> : null}
        {note.status === "off" ? <p className="text-sm text-ink">Not written today: {note.reason}.</p> : null}
        {note.headline ? <p className="font-display text-lg font-semibold leading-snug text-ink">{note.headline}</p> : null}

        {KINDS.map(([kind, title, icon]) => {
          const rows = note.items.map((i, n) => [i, n] as const).filter(([i]) => i.kind === kind);
          if (!rows.length) return null;
          return (
            <section key={kind}>
              <h3 className="mb-2 flex items-center gap-2 font-display text-sm font-semibold text-ink"><Icon name={icon} size={16} className="text-ai" />{title}</h3>
              <ul className="flex flex-col gap-4">
                {rows.map(([i, n]) => {
                  const h = i.hypothesis_id && !shown.has(i.hypothesis_id) ? hyp.get(i.hypothesis_id) : undefined;
                  if (h) shown.add(h.id);
                  return (
                    <li key={n} className="flex flex-col gap-3 rounded-xl border border-line/70 bg-canvas/60 p-4">
                      <div>
                        <p className="leading-relaxed text-ink">{i.text}</p>
                        <p className="mt-1 text-sm text-muted">{i.why}</p>
                      </div>
                      <details className="text-sm">
                        <summary className="cursor-pointer font-medium text-brand">Based on {i.sources.length} record{i.sources.length === 1 ? "" : "s"}</summary>
                        <div className="mt-2"><Sources rows={i.sources} /></div>
                      </details>
                      {h ? <HypothesisCard h={h} onChange={changed} /> : null}
                      <ChoiceRow legend="Was this worth your time?" options={MARKS} value={i.mark} onChange={(mark) => send(`/strategy/note/items/${n}/mark`, { day: note.day, mark })} />
                    </li>
                  );
                })}
              </ul>
            </section>
          );
        })}

        {watched ? (
          <section>
            <h3 className="mb-2 font-display text-sm font-semibold text-ink">Open hypotheses</h3>
            {watched.length ? <div className="flex flex-col gap-3">{watched.map((h) => <HypothesisCard key={h.id} h={h} onChange={changed} />)}</div> : <Empty>None yet. Imperium adds one when a signal could matter.</Empty>}
          </section>
        ) : null}
        <div className="flex flex-wrap gap-2">
          {!watched ? <Button variant="plain" onClick={watch}>Show all open hypotheses</Button> : null}
          {!running ? <Button variant="ghost" onClick={() => send("/strategy/note/run")}>{note.status === "none" ? "Write the note now" : "Write it again"}</Button> : null}
        </div>
      </div>
    </Card>
  );
}
