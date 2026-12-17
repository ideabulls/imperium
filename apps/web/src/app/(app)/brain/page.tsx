"use client";

import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote } from "@/components/form";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/tasks";

type Hit = { kind: "knowledge" | "answer" | "decision"; id: string; title: string; snippet: string };
type Question = { id: string; question: string; status: string; mode: string | null; answer: string | null; sources: Hit[]; created_at: string };
type Comment = { id: string; author_name: string; body: string; created_at: string };
type Post = { id: string; kind: string; title: string; body: string; tags: string[]; author_id: string; author_name: string; status: string; unit_count: number; comments: Comment[]; created_at: string };
type Unit = { id: string; kind: string; title: string; body: string; what_happened: string | null; do_next_time: string | null; tags: string[]; status: string; proposed_by_name: string | null; curated_by_name: string | null; reject_reason: string | null; source_post_id: string | null; updated_at: string };
type Gap = { id: string; question: string; raised_by_name: string | null; status: string; created_at: string };

const field = "rounded-md border border-line bg-surface px-3 py-2 text-sm";
const POST_KIND: Record<string, string> = { experience: "Experience", happening: "Happening", discussion: "Discussion", lesson: "Lesson learned", question: "Question" };
const UNIT_KIND: Record<string, string> = { fact: "Fact", procedure: "How we do it", policy: "Policy", lesson: "Lesson learned", contact: "Contact", faq: "FAQ" };
const Q_STATUS: Record<string, string> = { pending: "Waiting for Bimad to check the answer", answered: "Answered", no_answer: "Not known yet: sent to Joy as a knowledge gap", rejected: "Not answered" };
const HIT: Record<string, string> = { knowledge: "Knowledge", answer: "Approved answer", decision: "Decision" };

type Tab = "ask" | "hub" | "knowledge" | "review" | "gaps";

export default function BrainPage() {
  const me = useMe();
  const curator = me?.role === "founder" || !!me?.is_knowledge_curator;
  const [tab, setTab] = useState<Tab>("ask");
  const [draftFrom, setDraftFrom] = useState<Partial<Unit> & { gap_id?: string } | null>(null);
  const tabs: [Tab, string][] = [["ask", "Ask Imperium"], ["hub", "Hub"], ["knowledge", "Knowledge"]];
  if (curator) tabs.push(["review", me?.role === "founder" ? "To approve" : "To check"], ["gaps", "Gaps"]);
  return (
    <>
      <PageTitle sub="Company memory: share what you learn, find what others know, ask a question.">Corporate Brain</PageTitle>
      <div className="mb-4 flex flex-wrap gap-2">
        {tabs.map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} className={`rounded-md px-3 py-1.5 text-sm ${tab === k ? "bg-brand text-white" : "text-muted"}`}>{l}</button>
        ))}
      </div>
      {draftFrom ? (
        <div className="mb-4"><UnitForm initial={draftFrom} onDone={() => setDraftFrom(null)} /></div>
      ) : null}
      {tab === "ask" ? <Ask /> : null}
      {tab === "hub" ? <Hub curator={curator} meId={me?.id ?? ""} onMakeKnowledge={(p) => setDraftFrom({ kind: p.kind === "lesson" ? "lesson" : "fact", title: p.title, body: p.body, tags: p.tags, source_post_id: p.id })} /> : null}
      {tab === "knowledge" ? <KnowledgeList onNew={() => setDraftFrom({})} /> : null}
      {tab === "review" ? <Review founder={me?.role === "founder"} /> : null}
      {tab === "gaps" ? <Gaps onFill={(g) => setDraftFrom({ title: g.question, gap_id: g.id })} /> : null}
    </>
  );
}

function Ask() {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<Question[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => { api.get<Question[]>("/ask/mine").then(setRows).catch((e: Error) => setError(e.message)); }, []);
  useEffect(load, [load]);
  return (
    <div className="flex flex-col gap-4">
      <Card title="Ask Imperium">
        <form className="flex flex-col gap-2" onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true); setError(null);
          try { await api.post("/ask", { question: q }); setQ(""); load(); } catch (err) { setError((err as Error).message); }
          setBusy(false);
        }}>
          <textarea value={q} onChange={(e) => setQ(e.target.value)} required minLength={3} maxLength={1000} rows={2} placeholder="e.g. What do I need to bring to a ministry visit?" className={field} />
          <p className="text-xs text-muted">Answers come only from approved company knowledge. Bimad checks every AI answer before you see it.</p>
          <ErrorNote message={error} />
          <Button type="submit" disabled={busy}>{busy ? "Looking…" : "Ask"}</Button>
        </form>
      </Card>
      {!rows ? <Empty>Loading…</Empty> : rows.length === 0 ? null : (
        <Card title="Your questions">
          <ul className="divide-y divide-line">
            {rows.map((x) => (
              <li key={x.id} className="py-3 text-sm">
                <p className="font-medium">{x.question}</p>
                <p className="text-xs text-muted">{fmtTime(x.created_at)} · {Q_STATUS[x.status] ?? x.status}</p>
                {x.answer ? <p className="mt-1 whitespace-pre-line">{x.answer}</p> : null}
                {x.sources.length ? <p className="mt-1 text-xs text-muted">Based on: {x.sources.map((s) => s.title).join("; ")}</p> : null}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

function Hub({ curator, meId, onMakeKnowledge }: { curator: boolean; meId: string; onMakeKnowledge: (p: Post) => void }) {
  const [rows, setRows] = useState<Post[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [writing, setWriting] = useState(false);
  const [q, setQ] = useState("");
  const load = useCallback(() => {
    api.get<Post[]>(`/hub${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ""}`).then(setRows).catch((e: Error) => setError(e.message));
  }, [q]);
  useEffect(load, [load]);
  const replace = (p: Post) => setRows((r) => (r ?? []).map((x) => (x.id === p.id ? p : x)));
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap gap-2">
        {!writing ? <Button onClick={() => setWriting(true)}>Share something</Button> : null}
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search the Hub" className={`${field} flex-1`} />
      </div>
      {writing ? (
        <Card title="Share with the team">
          <form className="flex flex-col gap-2" onSubmit={async (e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            try {
              const p = await api.post<Post>("/hub", {
                kind: f.get("kind"), title: f.get("title"), body: f.get("body"),
                tags: String(f.get("tags") ?? "").split(",").map((t) => t.trim()).filter(Boolean),
              });
              setRows((r) => [p, ...(r ?? [])]);
              setWriting(false);
            } catch (err) { setError((err as Error).message); }
          }}>
            <select name="kind" defaultValue="experience" className={field}>
              {Object.entries(POST_KIND).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
            <input name="title" required minLength={3} maxLength={200} placeholder="Title" className={field} />
            <textarea name="body" required minLength={3} maxLength={8000} rows={4} placeholder="What happened, what you learned, what others should know" className={field} />
            <input name="tags" placeholder="Tags, comma separated (optional)" className={field} />
            <p className="text-xs text-muted">Everyone in the company sees this at once. Joy may turn it into approved knowledge.</p>
            <div className="flex gap-2"><Button type="submit">Post</Button><Button type="button" variant="plain" onClick={() => setWriting(false)}>Cancel</Button></div>
          </form>
        </Card>
      ) : null}
      <ErrorNote message={error} />
      {!rows ? <Empty>Loading…</Empty> : rows.length === 0 ? <Empty>Nothing shared yet.</Empty> : rows.map((p) => (
        <PostCard key={p.id} p={p} curator={curator} mine={p.author_id === meId} onChange={replace} onMakeKnowledge={onMakeKnowledge} />
      ))}
    </div>
  );
}

function PostCard({ p, curator, mine, onChange, onMakeKnowledge }: { p: Post; curator: boolean; mine: boolean; onChange: (p: Post) => void; onMakeKnowledge: (p: Post) => void }) {
  const [reply, setReply] = useState("");
  const [error, setError] = useState<string | null>(null);
  return (
    <Card title={p.title}>
      <p className="mb-2 text-xs text-muted">
        {POST_KIND[p.kind] ?? p.kind} · {p.author_name} · {fmtTime(p.created_at)}
        {p.tags.length ? ` · ${p.tags.map((t) => `#${t}`).join(" ")}` : ""}
        {p.status === "curated" ? " · turned into knowledge" : ""}
      </p>
      <p className="whitespace-pre-line text-sm">{p.body}</p>
      {p.comments.length ? (
        <ul className="mt-3 flex flex-col gap-2 border-l-2 border-line pl-3 text-sm">
          {p.comments.map((c) => <li key={c.id}><span className="font-medium">{c.author_name}: </span>{c.body}</li>)}
        </ul>
      ) : null}
      <ErrorNote message={error} />
      <form className="mt-3 flex gap-2" onSubmit={async (e) => {
        e.preventDefault();
        try { onChange(await api.post<Post>(`/hub/${p.id}/comments`, { body: reply })); setReply(""); } catch (err) { setError((err as Error).message); }
      }}>
        <input value={reply} onChange={(e) => setReply(e.target.value)} required placeholder="Reply" className={`${field} flex-1`} />
        <Button type="submit" variant="plain">Reply</Button>
      </form>
      <div className="mt-2 flex gap-3 text-xs">
        {curator && p.status === "open" ? <button onClick={() => onMakeKnowledge(p)} className="text-brand underline">Make it knowledge</button> : null}
        {(curator || mine) && p.status !== "archived" ? (
          <button onClick={async () => { try { onChange(await api.post<Post>(`/hub/${p.id}/status`, { status: "archived" })); } catch (err) { setError((err as Error).message); } }} className="text-muted underline">Archive</button>
        ) : null}
      </div>
    </Card>
  );
}

function UnitView({ u }: { u: Unit }) {
  return (
    <>
      <p className="text-xs text-muted">
        {UNIT_KIND[u.kind] ?? u.kind}{u.proposed_by_name ? ` · from ${u.proposed_by_name}` : ""}{u.curated_by_name ? ` · checked by ${u.curated_by_name}` : ""}
        {u.tags.length ? ` · ${u.tags.map((t) => `#${t}`).join(" ")}` : ""}
      </p>
      <p className="whitespace-pre-line text-sm">{u.body}</p>
      {u.what_happened ? <p className="text-sm"><span className="font-medium">What happened: </span>{u.what_happened}</p> : null}
      {u.do_next_time ? <p className="text-sm"><span className="font-medium">Next time: </span>{u.do_next_time}</p> : null}
      {u.reject_reason ? <p className="text-xs text-risk">Note: {u.reject_reason}</p> : null}
    </>
  );
}

function KnowledgeList({ onNew }: { onNew: () => void }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [rows, setRows] = useState<Unit[] | null>(null);
  const [mine, setMine] = useState<Unit[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<Unit[]>("/knowledge").then(setRows).catch((e: Error) => setError(e.message));
    api.get<Unit[]>("/knowledge?status=mine").then((m) => setMine(m.filter((x) => x.status !== "approved"))).catch(() => null);
  }, []);
  useEffect(() => {
    if (q.trim().length < 3) { setHits(null); return; }
    const t = setTimeout(() => {
      api.get<Hit[]>(`/knowledge/search?q=${encodeURIComponent(q.trim())}`).then(setHits).catch(() => null);
    }, 300);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search approved knowledge and decisions" className={`${field} flex-1`} />
        <Button variant="plain" onClick={onNew}>Write knowledge</Button>
      </div>
      <ErrorNote message={error} />
      {hits ? (
        <Card title={`Search results (${hits.length})`}>
          {hits.length === 0 ? <Empty>Nothing found. Try other words, or ask Imperium so Joy hears about the gap.</Empty> : (
            <ul className="divide-y divide-line text-sm">
              {hits.map((h) => (
                <li key={h.kind + h.id} className="py-2">
                  <p className="font-medium">{h.title} <span className="text-xs text-muted">· {HIT[h.kind]}</span></p>
                  {/* ts_headline marks matches with <b>; render as plain text */}
                  <p className="text-muted">{h.snippet.replace(/<\/?b>/g, "")}</p>
                </li>
              ))}
            </ul>
          )}
        </Card>
      ) : null}
      {mine.length ? (
        <Card title="Your drafts and submissions">
          <ul className="divide-y divide-line">{mine.map((u) => <li key={u.id} className="py-2"><p className="font-medium text-sm">{u.title} <span className="text-xs text-muted">· {u.status}</span></p><UnitView u={u} /></li>)}</ul>
        </Card>
      ) : null}
      {!rows ? <Empty>Loading…</Empty> : rows.length === 0 ? <Empty>No approved knowledge yet.</Empty> : (
        <Card title="Approved knowledge">
          <ul className="divide-y divide-line">{rows.map((u) => <li key={u.id} className="py-3"><p className="font-medium text-sm">{u.title}</p><UnitView u={u} /></li>)}</ul>
        </Card>
      )}
    </div>
  );
}

function UnitForm({ initial, onDone }: { initial: Partial<Unit> & { gap_id?: string }; onDone: () => void }) {
  const [kind, setKind] = useState(initial.kind ?? "fact");
  const [error, setError] = useState<string | null>(null);
  return (
    <Card title={initial.gap_id ? "Fill a knowledge gap" : initial.source_post_id ? "Turn a Hub post into knowledge" : "Write knowledge"}>
      <form className="flex flex-col gap-2" onSubmit={async (e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        const s = (k: string) => String(f.get(k) ?? "").trim() || null;
        try {
          await api.post("/knowledge", {
            kind, title: s("title"), body: s("body"), what_happened: s("what_happened"), do_next_time: s("do_next_time"),
            tags: String(f.get("tags") ?? "").split(",").map((t) => t.trim()).filter(Boolean),
            review_on: s("review_on"), source_post_id: initial.source_post_id ?? null, gap_id: initial.gap_id ?? null,
          });
          onDone();
        } catch (err) { setError((err as Error).message); }
      }}>
        <ErrorNote message={error} />
        <select value={kind} onChange={(e) => setKind(e.target.value)} className={field}>
          {Object.entries(UNIT_KIND).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <input name="title" required minLength={3} maxLength={200} defaultValue={initial.title ?? ""} placeholder="Title" className={field} />
        <textarea name="body" required minLength={3} maxLength={8000} rows={4} defaultValue={initial.body ?? ""} placeholder={kind === "lesson" ? "The lesson in one or two sentences" : "What everyone should know"} className={field} />
        {kind === "lesson" ? (
          <>
            <input name="what_happened" maxLength={4000} placeholder="What happened" className={field} />
            <input name="do_next_time" maxLength={4000} placeholder="What we do next time" className={field} />
          </>
        ) : null}
        <input name="tags" defaultValue={(initial.tags ?? []).join(", ")} placeholder="Tags, comma separated" className={field} />
        <label className="flex items-center gap-2 text-sm text-muted">Review again on <input type="date" name="review_on" className={field} /></label>
        <p className="text-xs text-muted">Joy checks it, then Bimad approves it. Only approved knowledge is searched and used in answers.</p>
        <div className="flex gap-2"><Button type="submit">Save</Button><Button type="button" variant="plain" onClick={onDone}>Cancel</Button></div>
      </form>
    </Card>
  );
}

function Review({ founder }: { founder: boolean }) {
  const [rows, setRows] = useState<Unit[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    const status = founder ? "submitted" : "draft";
    api.get<Unit[]>(`/knowledge?status=${status}`).then(setRows).catch((e: Error) => setError(e.message));
  }, [founder]);
  useEffect(load, [load]);
  async function act(id: string, action: string, reason?: string) {
    setError(null);
    try { await api.post(`/knowledge/${id}/actions`, { action, reason }); load(); } catch (e) { setError((e as Error).message); }
  }
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-muted">{founder ? "Items Joy has checked. Approve them one by one, or all at once on Saturday." : "Drafts from the team. Check them and send them to Bimad."}</p>
      <ErrorNote message={error} />
      {founder && rows && rows.length > 1 ? (
        <div><Button onClick={async () => { try { await api.post("/knowledge/batch-approve", { ids: rows.map((r) => r.id) }); load(); } catch (e) { setError((e as Error).message); } }}>Approve all {rows.length}</Button></div>
      ) : null}
      {!rows ? <Empty>Loading…</Empty> : rows.length === 0 ? <Empty>Nothing waiting.</Empty> : rows.map((u) => (
        <Card key={u.id} title={u.title}>
          <UnitView u={u} />
          <ReviewButtons founder={founder} onAct={(a, r) => act(u.id, a, r)} />
        </Card>
      ))}
    </div>
  );
}

function ReviewButtons({ founder, onAct }: { founder: boolean; onAct: (a: string, r?: string) => void }) {
  const [reason, setReason] = useState<string | null>(null);
  const back = founder ? "reject" : "send_back";
  if (reason !== null) {
    return (
      <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); onAct(back, reason); }}>
        <input value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} placeholder="What needs fixing" className={`${field} flex-1`} />
        <Button type="submit" variant="danger">{founder ? "Don't approve" : "Send back"}</Button>
      </form>
    );
  }
  return (
    <div className="mt-2 flex gap-2">
      <Button onClick={() => onAct(founder ? "approve" : "submit")}>{founder ? "Approve" : "Send to Bimad"}</Button>
      <Button variant="plain" onClick={() => setReason("")}>{founder ? "Don't approve" : "Send back"}</Button>
    </div>
  );
}

function Gaps({ onFill }: { onFill: (g: Gap) => void }) {
  const [rows, setRows] = useState<Gap[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => { api.get<Gap[]>("/knowledge/gaps/open").then(setRows).catch((e: Error) => setError(e.message)); }, []);
  useEffect(load, [load]);
  return (
    <Card title="Knowledge gaps">
      <p className="mb-2 text-xs text-muted">Questions Imperium could not answer from approved knowledge.</p>
      <ErrorNote message={error} />
      {!rows ? <Empty>Loading…</Empty> : rows.length === 0 ? <Empty>No open gaps.</Empty> : (
        <ul className="divide-y divide-line text-sm">
          {rows.map((g) => (
            <li key={g.id} className="py-3">
              <p className="font-medium">{g.question}</p>
              <p className="text-xs text-muted">{g.raised_by_name ?? "someone"} · {fmtTime(g.created_at)}</p>
              <div className="mt-1 flex gap-3 text-xs">
                <button onClick={() => onFill(g)} className="text-brand underline">Write the answer</button>
                <button onClick={async () => { try { await api.post(`/knowledge/gaps/${g.id}/close`, { status: "dismissed" }); load(); } catch (e) { setError((e as Error).message); } }} className="text-muted underline">Dismiss</button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
