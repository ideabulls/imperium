"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { FounderRecords } from "@/components/founder-records";
import { Icon, type IconName } from "@/components/icons";
import { MemoryTest } from "@/components/memory-test";
import { AiTag, Badge, Card, Empty, PageTitle, Skeleton, Tabs, type BadgeTone } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/tasks";

type Hit = { kind: "knowledge" | "answer" | "decision" | "area" | "post" | "record" | "other"; id: string; title: string; snippet: string; verified?: boolean | null };
type Question = { id: string; question: string; status: string; mode: string | null; advice: boolean; answer: string | null; draft: string | null; sources: Hit[]; created_at: string };
type Post = { id: string; kind: string; title: string; body: string; tags: string[] };
type Unit = { id: string; kind: string; title: string; body: string; what_happened: string | null; do_next_time: string | null; tags: string[]; status: string; proposed_by_name: string | null; curated_by_name: string | null; reject_reason: string | null; source_post_id: string | null; updated_at: string };
type Gap = { id: string; question: string; raised_by_name: string | null; status: string; created_at: string };

const field = fieldClass;
const UNIT_KIND: Record<string, string> = { fact: "Fact", procedure: "How we do it", policy: "Policy", lesson: "Lesson learned", contact: "Contact", faq: "FAQ" };
const Q_STATUS: Record<string, string> = { pending: "Waiting for Bimad to check the answer", answered: "Answered", no_answer: "Not known yet: sent to Joy as a knowledge gap", rejected: "Not answered" };
const HIT: Record<string, string> = { knowledge: "Knowledge", answer: "Approved answer", decision: "Decision", post: "Shared post", record: "Your record" };
const HIT_ICON: Record<string, IconName> = { knowledge: "brain", answer: "check", decision: "flag", area: "layers", post: "context", record: "crown", other: "clipboard" };
const checked = (h: Hit) => h.verified ?? !["post", "record", "other"].includes(h.kind);
type Mode = "auto" | "knowledge" | "chairman";
const HINT: Record<Mode, string> = {
  auto: "Imperium picks the mode from your wording.",
  knowledge: "What the company knows, straight from its records.",
  chairman: "Connects all records, weighs other explanations and takes a position. It is analysis, not fact.",
};
const beingWritten = (x: Question) => x.status === "pending" && !x.mode;
const stalled = (x: Question) => beingWritten(x) && Date.now() - new Date(x.created_at).getTime() > 10 * 60_000;
const Q_TONE: Record<string, BadgeTone> = { pending: "warn", answered: "ok", no_answer: "neutral", rejected: "risk" };
const UNIT_ICON: Record<string, IconName> = { fact: "context", procedure: "clipboard", policy: "shield", lesson: "notebook", contact: "people", faq: "brain" };
const UNIT_STATUS: Record<string, [string, BadgeTone]> = { draft: ["Draft", "neutral"], submitted: ["With Bimad", "warn"], approved: ["Approved", "ok"], rejected: ["Not approved", "risk"] };

function Loading() {
  return <div className="flex flex-col gap-3"><Skeleton className="h-20" /><Skeleton className="h-20" /></div>;
}

type Tab = "ask" | "knowledge" | "review" | "gaps" | "test";

export default function BrainPage() {
  const me = useMe();
  const curator = me?.role === "founder" || !!me?.is_knowledge_curator;
  const [tab, setTab] = useState<Tab>("ask");
  const [draftFrom, setDraftFrom] = useState<Partial<Unit> & { gap_id?: string } | null>(null);
  const tabs: [Tab, string][] = [["ask", "Ask Imperium"], ["knowledge", "Knowledge"]];
  // "Make it knowledge" on a Company Context post opens here with ?from=<post id>.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const wanted = params.get("tab");
    if (wanted === "test" || wanted === "knowledge") setTab(wanted);
    const from = params.get("from");
    if (!from) return;
    api.get<Post>(`/hub/${from}`).then((p) => {
      setDraftFrom({ kind: p.kind === "lesson" ? "lesson" : "fact", title: p.title, body: p.body, tags: p.tags, source_post_id: p.id });
      setTab("knowledge");
    }).catch(() => null);
  }, []);
  if (curator) tabs.push(["review", me?.role === "founder" ? "To approve" : "To check"], ["gaps", "Gaps"], ["test", "Memory test"]);
  return (
    <>
      <PageTitle eyebrow="Intelligence" sub="Company memory: find what others know, ask a question.">Corporate Brain</PageTitle>
      <p className="-mt-2 mb-4 text-sm text-muted">To share something with the team, use <Link href="/context" className="font-medium text-brand hover:underline">Company Context</Link>.</p>
      <div className="mb-5 overflow-x-auto">
        <Tabs label="Corporate Brain sections" value={tab} onChange={setTab} items={tabs} />
      </div>
      {draftFrom ? (
        <div className="mb-4"><UnitForm initial={draftFrom} onDone={() => setDraftFrom(null)} /></div>
      ) : null}
      {tab === "ask" ? <Ask /> : null}
      {tab === "knowledge" ? <FounderRecords /> : null}
      {tab === "knowledge" ? <KnowledgeList onNew={() => setDraftFrom({})} /> : null}
      {tab === "review" ? <Review founder={me?.role === "founder"} /> : null}
      {tab === "test" && curator ? <MemoryTest founder={me?.role === "founder"} /> : null}
      {tab === "gaps" ? <Gaps onFill={(g) => setDraftFrom({ title: g.question, gap_id: g.id })} /> : null}
    </>
  );
}

function Ask() {
  const founder = useMe()?.role === "founder";
  const [q, setQ] = useState("");
  const [mode, setMode] = useState<Mode>("auto");
  const chairman = founder ? "Strategic Chairman" : "Advice";
  const [rows, setRows] = useState<Question[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => { api.get<Question[]>("/ask/mine").then(setRows).catch((e: Error) => setError(e.message)); }, []);
  useEffect(load, [load]);
  // The answer is written after the question is saved, so look again until it is there.
  const writing = rows?.some((x) => beingWritten(x) && !stalled(x)) ?? false;
  useEffect(() => {
    if (!writing) return;
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [writing, load]);
  async function send(question: string, how: Mode) {
    setBusy(true); setError(null);
    let ok = true;
    try { await api.post("/ask", { question, mode: how }); load(); } catch (err) { setError((err as Error).message); ok = false; }
    setBusy(false);
    return ok;
  }
  return (
    <div className="flex flex-col gap-4">
      <section className="bg-executive relative overflow-hidden rounded-2xl p-5 text-white shadow-lift md:p-6">
        <div className="pointer-events-none absolute -right-20 -top-24 h-64 w-64 rounded-full bg-ai-fill/30 blur-3xl" aria-hidden="true" />
        <div className="relative mb-3 flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-white/60">Ask Imperium</span>
          <AiTag onDark />
        </div>
        <h2 className="relative mb-3 font-display text-xl font-semibold md:text-2xl">What should we think about?</h2>
        <form className="relative flex flex-col gap-3" onSubmit={async (e) => {
          e.preventDefault();
          if (await send(q, mode)) { setQ(""); setMode("auto"); }
        }}>
          <textarea value={q} onChange={(e) => setQ(e.target.value)} required minLength={3} maxLength={1000} rows={2} aria-label="Your question"
            placeholder="e.g. Where should we look for our next three clients?"
            className="min-h-11 w-full rounded-xl border border-white/15 bg-white/[0.08] px-4 py-3 text-[15px] text-white placeholder:text-white/50 focus:border-white/40 focus:outline-none" />
          <fieldset>
            <legend className="sr-only">How should Imperium answer?</legend>
            <div className="flex flex-wrap gap-2">
              {([["auto", "Imperium chooses"], ["knowledge", "Knowledge"], ["chairman", chairman]] as [Mode, string][]).map(([v, label]) => (
                <label key={v} className="flex min-h-10 cursor-pointer items-center gap-2 rounded-lg border border-white/20 bg-white/[0.06] px-3 text-sm text-white transition-colors hover:bg-white/10 has-[:checked]:border-white/60 has-[:checked]:bg-white/20 has-[:checked]:font-medium has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-white">
                  <input type="radio" name="mode" value={v} checked={mode === v} onChange={() => setMode(v)} className="accent-white" />
                  {label}
                </label>
              ))}
            </div>
            <p className="mt-1.5 text-xs text-white/70">{HINT[mode]}</p>
          </fieldset>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="flex items-center gap-1.5 text-xs text-white/70"><Icon name="shield" size={14} />{founder ? "Imperium uses everything shared with it, your records, your private posts and Daily Logs. Only you see these answers." : "Imperium uses approved knowledge and everything shared with the team. Bimad checks every AI answer before you see it."}</p>
            <Button type="submit" variant="ai" disabled={busy}><Icon name="sparkle" size={16} />{busy ? "Looking…" : "Ask"}</Button>
          </div>
          {error ? <div className="rounded-lg bg-white/95 p-1"><ErrorNote message={error} /></div> : null}
        </form>
      </section>
      {!rows ? <Loading /> : rows.length === 0 ? null : (
        <Card title="Your questions" icon="brain">
          <ul className="flex flex-col gap-3">
            {rows.map((x) => (
              <li key={x.id} className={`rounded-xl border p-3.5 text-sm ${x.mode === "ai" && x.answer ? "ai-edge border-ai/25" : "border-line/70"}`}>
                <div className="mb-1 flex flex-wrap items-center gap-2">
                  {beingWritten(x)
                    ? <Badge tone={stalled(x) ? "risk" : "neutral"}>{stalled(x) ? "Not finished: please ask again" : "Imperium is writing the answer"}</Badge>
                    : <Badge tone={Q_TONE[x.status] ?? "neutral"}>{x.advice && x.status === "no_answer" ? "Not answered" : founder && x.status === "pending" ? "Draft: approve it in your queue" : Q_STATUS[x.status] ?? x.status}</Badge>}
                  <Badge tone={x.advice ? "ai" : "neutral"} dot={false}>{x.advice ? chairman : "Knowledge"}</Badge>
                  {x.mode === "ai" ? <AiTag status={x.status === "pending" ? "draft, not yet checked" : x.status === "answered" ? "checked by Bimad" : undefined} /> : null}
                  {x.mode === "library" ? <Badge tone="brand" dot={false}>From company knowledge</Badge> : null}
                  {x.mode === "search" ? <Badge tone="neutral" dot={false}>Search results</Badge> : null}
                  <span className="ml-auto text-xs text-muted">{fmtTime(x.created_at)}</span>
                </div>
                <p className="font-display text-[15px] font-semibold text-ink">{x.question}</p>
                {x.answer ? <p className="mt-1.5 whitespace-pre-line leading-relaxed text-ink">{x.answer}</p> : null}
                {x.draft ? (
                  <>
                    <p className="ai-edge mt-1.5 whitespace-pre-line rounded-xl border border-ai/20 bg-ai/[0.04] px-3.5 py-2.5 leading-relaxed text-ink">{x.draft}</p>
                    <Link href="/queue" className="mt-1.5 inline-block text-xs text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">Approve or correct it in the queue</Link>
                  </>
                ) : null}
                {x.sources.length ? (
                  <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-muted">
                    Based on:
                    {x.sources.map((s) => (
                      <span key={s.kind + s.id} className="inline-flex items-center gap-1 rounded-full bg-raised px-2 py-0.5 text-ink ring-1 ring-inset ring-line/70">
                        <Icon name={HIT_ICON[s.kind] ?? "brain"} size={12} />{s.title}
                        <span className={checked(s) ? "text-ok" : "text-muted"}>({checked(s) ? "confirmed" : s.kind === "record" ? "not confirmed" : "reported, not checked"})</span>
                      </span>
                    ))}
                  </div>
                ) : null}
                {!beingWritten(x) || stalled(x) ? (
                  <button disabled={busy} onClick={() => { window.scrollTo({ top: 0, behavior: "smooth" }); void send(x.question, x.advice ? "knowledge" : "chairman"); }} className="mt-2 text-xs font-medium text-brand hover:underline disabled:opacity-50">
                    {x.advice ? "Ask again for the facts only" : founder ? "Ask again in Strategic Chairman mode" : "Ask again for advice"}
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

function UnitView({ u }: { u: Unit }) {
  return (
    <>
      <p className="mb-1 text-xs text-muted">
        <span className="font-semibold text-brand">{UNIT_KIND[u.kind] ?? u.kind}</span>
        {[u.proposed_by_name ? `from ${u.proposed_by_name}` : null, u.curated_by_name ? `checked by ${u.curated_by_name}` : null, u.tags.length ? u.tags.map((t) => `#${t}`).join(" ") : null]
          .filter(Boolean).map((x) => ` · ${x}`).join("")}
      </p>
      <p className="whitespace-pre-line text-sm leading-relaxed text-ink">{u.body}</p>
      {u.what_happened ? <p className="mt-1.5 text-sm text-ink"><span className="font-semibold">What happened: </span>{u.what_happened}</p> : null}
      {u.do_next_time ? <p className="mt-1 rounded-lg bg-ok/[0.08] px-2.5 py-1.5 text-sm text-ink"><span className="font-semibold text-ok">Next time: </span>{u.do_next_time}</p> : null}
      {u.reject_reason ? <p className="mt-1 text-xs font-medium text-risk">Note: {u.reject_reason}</p> : null}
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
        <label className="relative min-w-0 flex-1">
          <span className="sr-only">Search approved knowledge and decisions</span>
          <Icon name="brain" size={18} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search approved knowledge and decisions"
            className="min-h-12 w-full rounded-xl border border-line bg-surface pl-11 pr-4 text-[15px] text-ink shadow-card placeholder:text-muted focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20" />
        </label>
        <Button variant="plain" className="min-h-12" onClick={onNew}>Write knowledge</Button>
      </div>
      <ErrorNote message={error} />
      {hits ? (
        <Card title={`Search results (${hits.length})`} icon="brain" tone="brand">
          {hits.length === 0 ? <Empty>Nothing found. Try other words, or ask Imperium so Joy hears about the gap.</Empty> : (
            <ul className="divide-y divide-line/60 text-sm">
              {hits.map((h) => (
                <li key={h.kind + h.id} className="py-2.5">
                  <p className="flex flex-wrap items-center gap-2 font-semibold text-ink">{h.title} <Badge tone="neutral" dot={false}>{HIT[h.kind]}</Badge></p>
                  {/* ts_headline marks matches with <b>; render as plain text */}
                  <p className="text-muted">{h.snippet.replace(/<\/?b>/g, "")}</p>
                </li>
              ))}
            </ul>
          )}
        </Card>
      ) : null}
      {mine.length ? (
        <Card title="Your drafts and submissions" icon="notebook">
          <ul className="divide-y divide-line/60">
            {mine.map((u) => {
              const [label, tone] = UNIT_STATUS[u.status] ?? [u.status, "neutral" as BadgeTone];
              return <li key={u.id} className="py-3"><p className="mb-1 flex flex-wrap items-center gap-2 text-sm font-semibold text-ink">{u.title} <Badge tone={tone}>{label}</Badge></p><UnitView u={u} /></li>;
            })}
          </ul>
        </Card>
      ) : null}
      {!rows ? <Loading /> : rows.length === 0 ? <Card title="Approved knowledge" icon="brain"><Empty>No approved knowledge yet.</Empty></Card> : (
        <section>
          <h2 className="mb-2.5 flex items-center gap-2 font-display text-[15px] font-semibold text-ink">Approved knowledge <span className="text-sm font-normal text-muted">{rows.length}</span></h2>
          <ul className="grid gap-3 md:grid-cols-2">
            {rows.map((u) => (
              <li key={u.id} className="flex gap-3 rounded-2xl border border-line/80 bg-surface/95 p-4 shadow-card transition-[transform,box-shadow] duration-200 hover:-translate-y-0.5 hover:shadow-lift">
                <span className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand/10 text-brand"><Icon name={UNIT_ICON[u.kind] ?? "brain"} size={18} /></span>
                <div className="min-w-0"><p className="mb-0.5 font-display text-[15px] font-semibold text-ink">{u.title}</p><UnitView u={u} /></div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function UnitForm({ initial, onDone }: { initial: Partial<Unit> & { gap_id?: string }; onDone: () => void }) {
  const [kind, setKind] = useState(initial.kind ?? "fact");
  const [error, setError] = useState<string | null>(null);
  return (
    <Card title={initial.gap_id ? "Fill a knowledge gap" : initial.source_post_id ? "Turn a shared post into knowledge" : "Write knowledge"} icon="notebook" tone="brand">
      <form className="flex flex-col gap-2.5" onSubmit={async (e) => {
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
        <select value={kind} onChange={(e) => setKind(e.target.value)} className={field} aria-label="Kind">
          {Object.entries(UNIT_KIND).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <input aria-label="Title" name="title" required minLength={3} maxLength={200} defaultValue={initial.title ?? ""} placeholder="Title" className={field} />
        <textarea aria-label="Text" name="body" required minLength={3} maxLength={8000} rows={4} defaultValue={initial.body ?? ""} placeholder={kind === "lesson" ? "The lesson in one or two sentences" : "What everyone should know"} className={field} />
        {kind === "lesson" ? (
          <>
            <input aria-label="What happened" name="what_happened" maxLength={4000} placeholder="What happened" className={field} />
            <input aria-label="What we do next time" name="do_next_time" maxLength={4000} placeholder="What we do next time" className={field} />
          </>
        ) : null}
        <input aria-label="Tags, comma separated" name="tags" defaultValue={(initial.tags ?? []).join(", ")} placeholder="Tags, comma separated" className={field} />
        <label className="flex items-center gap-2 text-sm text-muted">Review again on <input type="date" name="review_on" className={field} /></label>
        <p className="text-xs text-muted">Joy checks it, then Bimad approves it. Approved knowledge counts as confirmed: it wins over a shared post that says something else.</p>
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
      {!rows ? <Loading /> : rows.length === 0 ? <Card title="Waiting" icon="check" tone="ok"><Empty>Nothing waiting.</Empty></Card> : rows.map((u) => (
        <Card key={u.id} title={u.title} icon={UNIT_ICON[u.kind] ?? "brain"}>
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
      <form className="mt-3 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); onAct(back, reason); }}>
        <input value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} placeholder="What needs fixing" aria-label="What needs fixing" className={`${field} min-w-0 flex-1`} />
        <Button type="submit" variant="danger">{founder ? "Don't approve" : "Send back"}</Button>
      </form>
    );
  }
  return (
    <div className="mt-3 flex gap-2 border-t border-line/60 pt-3">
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
    <Card title="Knowledge gaps" icon="alert" tone="warn">
      <p className="mb-2 text-xs text-muted">Questions Imperium could not answer from anything it knows.</p>
      <ErrorNote message={error} />
      {!rows ? <Loading /> : rows.length === 0 ? <Empty>No open gaps.</Empty> : (
        <ul className="divide-y divide-line/60 text-sm">
          {rows.map((g) => (
            <li key={g.id} className="py-3">
              <p className="font-semibold text-ink">{g.question}</p>
              <p className="text-xs text-muted">{g.raised_by_name ?? "someone"} · {fmtTime(g.created_at)}</p>
              <div className="mt-1.5 flex gap-4 text-xs">
                <button onClick={() => onFill(g)} className="font-semibold text-brand hover:underline">Write the answer</button>
                <button onClick={async () => { try { await api.post(`/knowledge/gaps/${g.id}/close`, { status: "dismissed" }); load(); } catch (e) { setError((e as Error).message); } }} className="text-muted underline">Dismiss</button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
