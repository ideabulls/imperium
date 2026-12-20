"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote } from "@/components/form";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { MAX_MB, size } from "@/lib/dailylog";
import { fmtTime } from "@/lib/tasks";

type Comment = { id: string; author_name: string; body: string; created_at: string };
type PostFile = { id: string; file_name: string; note: string | null; content_type: string | null; size_bytes: number; status: string };
type Post = {
  id: string; kind: string; title: string; body: string; tags: string[]; author_id: string; author_name: string;
  status: string; visibility: "everyone" | "bimad"; unit_count: number; comments: Comment[]; files: PostFile[]; created_at: string;
};

const field = "rounded-md border border-line bg-surface px-3 py-2 text-sm";
const KIND: Record<string, string> = {
  context: "Context", happening: "Happening", experience: "Experience", idea: "Idea",
  concern: "Concern", discussion: "Discussion", lesson: "Lesson learned", question: "Question",
};

async function upload(postId: string, file: File): Promise<void> {
  const start = await api.post<{ file: PostFile; upload_url: string }>(`/hub/${postId}/files`, {
    file_name: file.name, content_type: file.type || null, size_bytes: file.size,
  });
  const form = new FormData();
  form.append("cacheControl", "3600");
  form.append("", file);
  let res: Response;
  try {
    res = await fetch(start.upload_url, { method: "PUT", body: form, headers: { "x-upsert": "false" } });
  } catch {
    await api.del(`/hub/files/${start.file.id}`).catch(() => null);
    throw new Error(`${file.name}: the upload could not reach file storage. Check your connection and try again.`);
  }
  if (!res.ok) {
    await api.del(`/hub/files/${start.file.id}`).catch(() => null);
    throw new Error(`${file.name}: file storage refused the upload (${res.status}).`);
  }
  await api.post(`/hub/files/${start.file.id}/confirm`);
}

export default function ContextPage() {
  const me = useMe();
  const founder = me?.role === "founder";
  const curator = founder || !!me?.is_knowledge_curator;
  const [rows, setRows] = useState<Post[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");
  const [onlyMe, setOnlyMe] = useState(false);

  const load = useCallback(() => {
    const p = new URLSearchParams();
    if (q.trim()) p.set("q", q.trim());
    if (kind) p.set("kind", kind);
    if (onlyMe) p.set("visibility", "bimad");
    const s = p.toString();
    api.get<Post[]>(`/hub${s ? `?${s}` : ""}`).then(setRows).catch((e: Error) => setError(e.message));
  }, [q, kind, onlyMe]);
  useEffect(load, [load]);
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (id && rows) document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [rows]);
  const replace = (p: Post) => setRows((r) => (r ?? []).map((x) => (x.id === p.id ? p : x)));

  return (
    <>
      <PageTitle sub="Share anything, any time: what happened, what you heard, an idea, a worry. Bimad sees every post, and Imperium reads them each morning to understand the company better.">
        Company Context
      </PageTitle>
      <div className="flex flex-col gap-4">
        <Compose onPosted={load} founder={founder} />
        <div className="flex flex-wrap gap-2">
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search" className={`${field} min-w-40 flex-1`} />
          <select value={kind} onChange={(e) => setKind(e.target.value)} className={field}>
            <option value="">All kinds</option>
            {Object.entries(KIND).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <label className="flex items-center gap-1 text-sm text-muted">
            <input type="checkbox" checked={onlyMe} onChange={(e) => setOnlyMe(e.target.checked)} />
            {founder ? "Shared with me only" : "Only my Bimad-only posts"}
          </label>
        </div>
        <ErrorNote message={error} />
        {!rows ? <Empty>Loading…</Empty> : rows.length === 0 ? <Empty>Nothing shared yet.</Empty> : rows.map((p) => (
          <PostCard key={p.id} p={p} founder={founder} curator={curator} mine={p.author_id === me?.id} onChange={replace} />
        ))}
      </div>
    </>
  );
}

function Compose({ onPosted, founder }: { onPosted: () => void; founder?: boolean }) {
  const [open, setOpen] = useState(!founder);
  const [body, setBody] = useState("");
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState("context");
  const [tags, setTags] = useState("");
  const [visibility, setVisibility] = useState<"everyone" | "bimad">("everyone");
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  if (!open) return <div><Button variant="plain" onClick={() => setOpen(true)}>Share something with the team</Button></div>;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const big = files.find((f) => f.size > MAX_MB * 1024 * 1024);
    if (big) { setError(`${big.name} is over ${MAX_MB} MB. Share bigger files as a Google Drive link in the text.`); return; }
    setBusy(true); setError(null); setDone(null);
    let post: Post;
    try {
      post = await api.post<Post>("/hub", {
        kind, body, title: title.trim() || null, visibility,
        tags: tags.split(",").map((t) => t.trim()).filter(Boolean),
      });
    } catch (err) { setError((err as Error).message); setBusy(false); return; }
    const failed: string[] = [];
    for (const f of files) {
      try { await upload(post.id, f); } catch (err) { failed.push((err as Error).message); }
    }
    setBody(""); setTitle(""); setTags(""); setFiles([]); setKind("context");
    setBusy(false);
    if (failed.length) setError(`Posted, but some files did not upload. ${failed.join(" ")}`);
    else setDone(visibility === "bimad" ? "Shared with Bimad." : "Shared with everyone.");
    if (founder) setOpen(false);
    onPosted();
  }

  return (
    <Card title="Share context">
      <form className="flex flex-col gap-2" onSubmit={submit}>
        <textarea value={body} onChange={(e) => setBody(e.target.value)} required minLength={3} maxLength={8000} rows={4}
          placeholder="What happened, what you heard or noticed, an idea, a concern. Anything the company should know." className={field} />
        <div className="flex flex-wrap gap-2">
          <select value={kind} onChange={(e) => setKind(e.target.value)} className={field}>
            {Object.entries(KIND).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} placeholder="Short title (optional)" className={`${field} min-w-40 flex-1`} />
        </div>
        <input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="Tags, comma separated (optional), e.g. client x, lagos" className={field} />
        <input type="file" multiple onChange={(e) => setFiles(Array.from(e.target.files ?? []))} className="text-sm" />
        {files.length ? <p className="text-xs text-muted">{files.map((f) => `${f.name} (${size(f.size)})`).join(", ")}</p> : null}
        {founder ? null : (
          <fieldset className="flex flex-col gap-1 text-sm">
            <legend className="mb-1 font-medium">Who sees this</legend>
            <label className="flex items-center gap-2">
              <input type="radio" name="vis" checked={visibility === "everyone"} onChange={() => setVisibility("everyone")} />
              Everyone in the company (Bimad included)
            </label>
            <label className="flex items-center gap-2">
              <input type="radio" name="vis" checked={visibility === "bimad"} onChange={() => setVisibility("bimad")} />
              Only Bimad
            </label>
          </fieldset>
        )}
        <p className="text-xs text-muted">
          No deadline and no limit: post whenever something comes up. Any file type, up to {MAX_MB} MB each.
        </p>
        <ErrorNote message={error} />
        {done ? <p className="text-sm text-ok">{done}</p> : null}
        <div className="flex gap-2">
          <Button type="submit" disabled={busy}>{busy ? "Sharing…" : "Share"}</Button>
          {founder ? <Button type="button" variant="plain" onClick={() => setOpen(false)}>Cancel</Button> : null}
        </div>
      </form>
    </Card>
  );
}

function PostCard({ p, founder, curator, mine, onChange }: { p: Post; founder: boolean; curator: boolean; mine: boolean; onChange: (p: Post) => void }) {
  const router = useRouter();
  const [reply, setReply] = useState("");
  const [error, setError] = useState<string | null>(null);
  async function open(id: string) {
    setError(null);
    try {
      const r = await api.get<{ url: string }>(`/hub/files/${id}/download`);
      window.open(r.url, "_blank", "noopener");
    } catch (err) { setError((err as Error).message); }
  }
  const privateNote = p.visibility === "bimad" ? (founder ? "Shared with you only" : "Only you and Bimad") : null;
  return (
    <div id={p.id} className="scroll-mt-4">
      <Card title={p.title}>
        <p className="mb-2 text-xs text-muted">
          {KIND[p.kind] ?? p.kind} · {p.author_name} · {fmtTime(p.created_at)}
          {p.tags.length ? ` · ${p.tags.map((t) => `#${t}`).join(" ")}` : ""}
          {p.status === "curated" ? " · turned into knowledge" : ""}
          {p.status === "archived" ? " · archived" : ""}
        </p>
        {privateNote ? <p className="mb-2 inline-block rounded bg-warn/10 px-2 py-0.5 text-xs">{privateNote}</p> : null}
        <p className="whitespace-pre-line text-sm">{p.body}</p>
        {p.files.length ? (
          <ul className="mt-2 flex flex-col gap-1">
            {p.files.map((f) => (
              <li key={f.id} className="flex flex-wrap items-center gap-2 text-sm">
                {f.status === "stored"
                  ? <button type="button" className="text-brand underline" onClick={() => void open(f.id)}>{f.file_name}</button>
                  : <span>{f.file_name} <span className="text-warn">(upload not finished)</span></span>}
                <span className="text-muted">{size(f.size_bytes)}</span>
                {mine ? (
                  <button type="button" className="text-xs text-risk underline" onClick={async () => {
                    try { await api.del(`/hub/files/${f.id}`); onChange({ ...p, files: p.files.filter((x) => x.id !== f.id) }); } catch (err) { setError((err as Error).message); }
                  }}>Remove</button>
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}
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
          {curator && p.status === "open" && (p.visibility === "everyone" || founder) ? (
            <button onClick={() => router.push(`/brain?from=${p.id}`)} className="text-brand underline">Make it knowledge</button>
          ) : null}
          {(curator || mine) && p.status !== "archived" ? (
            <button onClick={async () => { try { onChange(await api.post<Post>(`/hub/${p.id}/status`, { status: "archived" })); } catch (err) { setError((err as Error).message); } }} className="text-muted underline">Archive</button>
          ) : null}
        </div>
      </Card>
    </div>
  );
}
