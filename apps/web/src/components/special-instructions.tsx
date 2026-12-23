"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Icon } from "@/components/icons";
import { Badge, Card } from "@/components/ui";
import { api } from "@/lib/api";

type Special = { id: string; user_id: string; full_name: string; subject: string; text: string; source: string; task_id: string | null; created_at: string; read_at: string | null };

const when = (s: string) =>
  new Date(s).toLocaleString("en-GB", { timeZone: "Africa/Lagos", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

// Bimad: one message to chosen people, in Bimad's own words or worded by Claude.
export function SpecialComposer({ people }: { people: { user_id: string; full_name: string }[] }) {
  const [to, setTo] = useState<string[]>([]);
  const [subject, setSubject] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<"send" | "draft" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<"sent" | "drafted" | null>(null);
  const [recent, setRecent] = useState<Special[]>([]);
  const load = useCallback(() => {
    api.get<Special[]>("/instructions/special").then(setRecent).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const draft = (e.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "draft";
    setError(null);
    setNote(null);
    if (!to.length) return setError("Choose at least one person.");
    setBusy(draft ? "draft" : "send");
    try {
      await api.post("/instructions/special", { user_ids: to, subject, text, draft });
      setNote(draft ? "drafted" : "sent");
      setTo([]);
      setSubject("");
      setText("");
      load();
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(null);
  }
  if (!people.length) return null;
  return (
    <Card title="Special instruction">
      <form onSubmit={submit} className="flex flex-col gap-3 text-sm">
        <p className="text-muted">A message to the people you choose, separate from today&apos;s sheets.</p>
        <fieldset>
          <legend className="mb-1.5 font-medium">To</legend>
          <div className="flex flex-wrap gap-2">
            {people.map((p) => (
              <label key={p.user_id} className="flex min-h-10 cursor-pointer items-center gap-2 rounded-lg border border-line px-3 has-[:checked]:border-brand has-[:checked]:bg-brand/10">
                <input type="checkbox" className="accent-brand" checked={to.includes(p.user_id)} onChange={(e) => setTo(e.target.checked ? [...to, p.user_id] : to.filter((x) => x !== p.user_id))} />
                {p.full_name}
              </label>
            ))}
          </div>
        </fieldset>
        <input aria-label="Subject" required minLength={3} maxLength={120} value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="Subject" className={fieldClass} />
        <textarea aria-label="Your instruction or points" required minLength={3} maxLength={4000} rows={4} value={text} onChange={(e) => setText(e.target.value)} placeholder="Your instruction, or the points for Claude to word" className={fieldClass} />
        <ErrorNote message={error} />
        {note === "sent" ? <p role="status" className="text-ok">Sent. They see it in Imperium now.</p> : null}
        {note === "drafted" ? <p role="status" className="text-ok">Claude&apos;s draft is in the <a className="underline" href="/queue">Queue</a>. Nobody sees it until you approve it.</p> : null}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" value="send" disabled={!!busy}>{busy === "send" ? "Sending…" : "Send my words now"}</Button>
          <Button type="submit" value="draft" variant="plain" disabled={!!busy}>{busy === "draft" ? "Claude is writing…" : "Let Claude word it"}</Button>
        </div>
      </form>
      {recent.length ? (
        <details className="mt-4 border-t border-line pt-3 text-sm">
          <summary className="cursor-pointer text-muted">Sent before, and who has read them</summary>
          <ul className="divide-y divide-line">
            {recent.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span className="min-w-0"><span className="block break-words">{r.subject}</span><span className="text-xs text-muted">{r.full_name}, {when(r.created_at)}</span></span>
                <Badge tone={r.read_at ? "ok" : "warn"}>{r.read_at ? `Read ${when(r.read_at)}` : "Not read yet"}</Badge>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </Card>
  );
}

// Staff: their own special instructions, unread first.
export function MySpecial() {
  const [rows, setRows] = useState<Special[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<Special[]>("/instructions/special").then(setRows).catch((e: Error) => setError(e.message));
  }, []);
  async function confirm(id: string) {
    setError(null);
    try {
      const r = await api.post<Special>(`/instructions/special/${id}/read`);
      setRows((all) => all.map((x) => (x.id === id ? r : x)));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  if (!rows.length && !error) return null;
  const sorted = [...rows].sort((a, b) => Number(!!a.read_at) - Number(!!b.read_at));
  return (
    <div className="mb-4 flex flex-col gap-4">
      <ErrorNote message={error} />
      {sorted.map((r) => (
        <Card key={r.id} title={`Special instruction · ${r.subject}`} icon="clipboard" tone={r.read_at ? "ok" : "brand"}>
          <p className="mb-1 text-xs text-muted">From your Digital CEO, {when(r.created_at)}</p>
          <p className="mb-4 whitespace-pre-line text-sm text-ink">{r.text}</p>
          {r.task_id ? <p className="mb-3 text-sm"><Link className="font-medium text-brand hover:underline" href={`/tasks/${r.task_id}?answer=delay`}>Open the task and explain the delay</Link></p> : null}
          {r.read_at ? (
            <p className="flex items-center gap-2 text-sm font-medium text-ok"><Icon name="check" size={16} strokeWidth={2.5} />You confirmed reading on {when(r.read_at)}.</p>
          ) : (
            <Button className="h-12 w-full text-[15px]" onClick={() => confirm(r.id)}><Icon name="check" size={18} strokeWidth={2.25} />I have read this</Button>
          )}
        </Card>
      ))}
    </div>
  );
}
