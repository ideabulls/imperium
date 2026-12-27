"use client";

import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Badge, Card, Empty, Loading, type BadgeTone } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/tasks";

type Section =
  | "confirmed_facts" | "business_objectives" | "employee_responsibilities" | "business_opportunities"
  | "strategic_recommendations" | "open_questions" | "sensitive_information";
type Details = Record<string, string | number>;
type Row = {
  id: string; section: Section; title: string; body: string; details: Details; answer: string | null;
  created_by_name: string; can_edit: boolean; updated_at: string;
};
type Access = { can_add: boolean; sensitive: boolean };
type Result = {
  counts: Partial<Record<Section, number>>; duplicates: number; errors: { where: string; message: string }[];
  records: { section: Section; title: string }[]; loaded: number;
};
type FieldDef = { key: string; label: string; placeholder?: string; required?: boolean; number?: boolean };

const SECTIONS: { key: Section; label: string; hint: string; title: string; text: string; fields: FieldDef[] }[] = [
  { key: "confirmed_facts", label: "Confirmed facts", hint: "What you know to be true. Imperium treats it as confirmed.", title: "The fact in one line", text: "More detail (optional)", fields: [] },
  { key: "business_objectives", label: "Business objectives", hint: "Targets Afroshine wants to achieve. This informs Imperium; it does not create an objective on the Objectives page.", title: "The objective", text: "Why it matters (optional)",
    fields: [{ key: "target", label: "Target", placeholder: "e.g. NGN 200 million in sales" }, { key: "due", label: "By when", placeholder: "e.g. December 2027" }] },
  { key: "employee_responsibilities", label: "Employee responsibilities", hint: "Role, authority and accountability. This does not change the person's profile or areas.", title: "The responsibility", text: "More detail (optional)",
    fields: [{ key: "person", label: "Employee", required: true }, { key: "role", label: "Role" }, { key: "authority", label: "Authority", placeholder: "What they may decide alone" }, { key: "accountability", label: "Accountable for" }] },
  { key: "business_opportunities", label: "Business opportunities", hint: "Prospects. Imperium treats the value as an estimate, never as income.", title: "The opportunity", text: "More detail (optional)",
    fields: [{ key: "prospect", label: "Prospect" }, { key: "deal_status", label: "Deal status", placeholder: "e.g. Proposal sent" }, { key: "amount", label: "Estimated value", placeholder: "e.g. 4500000", number: true }, { key: "currency", label: "Currency", placeholder: "NGN" }] },
  { key: "strategic_recommendations", label: "Strategic recommendations", hint: "Suggestions only. Imperium never treats one as a decision; approved decisions stay in the Decision Log.", title: "The recommendation", text: "Why (optional)", fields: [] },
  { key: "open_questions", label: "Open questions", hint: "What still needs Bimad's clarification. Once answered, the answer counts as confirmed.", title: "The question", text: "Background (optional)", fields: [] },
  { key: "sensitive_information", label: "Sensitive information", hint: "Seen only by Bimad and people with the separate sensitive switch in Settings. Imperium uses it only to answer Bimad's own questions.", title: "Title", text: "The information", fields: [] },
];
const LABEL = Object.fromEntries(SECTIONS.map((s) => [s.key, s.label])) as Record<Section, string>;
const area = `${fieldClass} w-full`;

const TEMPLATE = {
  confirmed_facts: [{ title: "Example: Afroshine is registered for VAT", text: "Optional detail" }],
  business_objectives: [{ title: "Example: Double yearly sales", target: "NGN 200 million", due: "December 2027", text: "" }],
  employee_responsibilities: [{ title: "Example: Client coordination", person: "Queen", role: "Coordinator", authority: "May approve up to NGN 50,000", accountability: "Every client gets an answer within a day" }],
  business_opportunities: [{ title: "Example: Solar for a hotel", prospect: "Example Hotel", amount: 4500000, currency: "NGN", deal_status: "Proposal sent" }],
  strategic_recommendations: [{ title: "Example: Hire a second sales person", text: "Why" }],
  open_questions: [{ title: "Example: Who signs client contracts?", text: "Background" }],
  sensitive_information: [{ title: "Example: Loan terms", text: "The information" }],
};

function download() {
  const url = URL.createObjectURL(new Blob([JSON.stringify(TEMPLATE, null, 2)], { type: "application/json" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = "imperium-records-template.json";
  a.click();
  URL.revokeObjectURL(url);
}

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

// Shown on the Knowledge tab to Bimad and to the people Bimad gave access in Settings.
export function FounderRecords() {
  const founder = useMe()?.role === "founder";
  const [access, setAccess] = useState<Access | null>(null);
  const [rows, setRows] = useState<Row[] | null>(null);
  const [section, setSection] = useState<Section>("confirmed_facts");
  const [open, setOpen] = useState<"add" | "upload" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(
    () => api.get<Row[]>("/records").then(setRows).catch((e: Error) => setError(e.message)),
    [],
  );
  useEffect(() => {
    const wanted = new URLSearchParams(window.location.search).get("section");
    const known = SECTIONS.find((s) => s.key === wanted);
    if (known) setSection(known.key);
    api.get<Access>("/records/access/me").then((a) => {
      setAccess(a);
      if (a.can_add) void load();
    }).catch(() => null);
  }, [load]);
  if (!access?.can_add) return null;

  const shown = SECTIONS.filter((s) => access.sensitive || s.key !== "sensitive_information");
  const now = shown.find((s) => s.key === section) ?? shown[0];
  const mine = rows?.filter((r) => r.section === now.key);
  return (
    <div className="mb-5">
      <Card title={founder ? "Your records" : "Bimad's records"} icon="crown" tone="brand">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <Button onClick={() => setOpen(open === "add" ? null : "add")} aria-expanded={open === "add"}>Add a record</Button>
          <Button variant="plain" onClick={() => setOpen(open === "upload" ? null : "upload")} aria-expanded={open === "upload"}>Upload JSON</Button>
          <p className="text-xs text-muted">{founder ? "Only you and people you switch on in Settings see this." : "Bimad gave you access. You can change what you added yourself."}</p>
        </div>
        <ErrorNote message={error} />
        {open === "upload" ? <Upload onLoaded={load} /> : null}
        <div role="group" aria-label="Sections" className="mb-3 flex flex-wrap gap-2">
          {shown.map((s) => (
            <button key={s.key} aria-pressed={s.key === now.key} onClick={() => setSection(s.key)}
              className={`inline-flex min-h-10 items-center gap-1.5 rounded-lg border px-3 text-sm font-medium transition-colors ${s.key === now.key ? "border-brand bg-brand/10 text-brand" : "border-line bg-surface text-muted hover:text-ink"}`}>
              {s.label}<span className="text-xs tabular-nums">{rows ? rows.filter((r) => r.section === s.key).length : ""}</span>
            </button>
          ))}
        </div>
        <p className="mb-3 text-sm text-muted">{now.hint}</p>
        {open === "add" ? <RecordForm key={now.key} section={now.key} onDone={() => { setOpen(null); void load(); }} onCancel={() => setOpen(null)} /> : null}
        {!mine ? (error ? null : <Loading rows={2} />) : mine.length === 0 ? <Empty>Nothing here yet.</Empty> : (
          <ul className="divide-y divide-line/60">
            {mine.map((r) => <Item key={r.id} r={r} founder={founder} onChange={load} />)}
          </ul>
        )}
      </Card>
    </div>
  );
}

function RecordForm({ section, row, onDone, onCancel }: { section: Section; row?: Row; onDone: () => void; onCancel: () => void }) {
  const def = SECTIONS.find((s) => s.key === section)!;
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <form className="mb-3 flex flex-col gap-2.5 rounded-xl border border-line/80 bg-raised/50 p-3.5" onSubmit={async (e) => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      const s = (k: string) => String(f.get(k) ?? "").trim();
      const data = { title: s("title"), body: s("body"), details: Object.fromEntries(def.fields.map((x) => [x.key, s(x.key)]).filter(([, v]) => v)) };
      setBusy(true); setError(null);
      try {
        if (row) await api.put(`/records/${row.id}`, data);
        else await api.post("/records", { section, ...data });
        onDone();
      } catch (err) { setError((err as Error).message); setBusy(false); }
    }}>
      <p className="text-sm font-semibold text-ink">{row ? "Change record" : `Add to ${def.label}`}</p>
      <ErrorNote message={error} />
      <label className="flex flex-col gap-1 text-xs text-muted">{def.title}
        <input name="title" required maxLength={200} defaultValue={row?.title} className={area} />
      </label>
      {def.fields.length ? (
        <div className="grid gap-2.5 sm:grid-cols-2">
          {def.fields.map((x) => (
            <label key={x.key} className="flex flex-col gap-1 text-xs text-muted">{x.label}{x.required ? "" : " (optional)"}
              <input name={x.key} required={x.required} maxLength={x.key === "currency" ? 3 : 500} inputMode={x.number ? "decimal" : undefined} defaultValue={row?.details[x.key]} placeholder={x.placeholder} className={area} />
            </label>
          ))}
        </div>
      ) : null}
      <label className="flex flex-col gap-1 text-xs text-muted">{def.text}
        <textarea name="body" maxLength={8000} rows={3} defaultValue={row?.body} className={area} />
      </label>
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save"}</Button>
        <Button type="button" variant="plain" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

function status(r: Row): [BadgeTone, string] | null {
  if (r.section === "strategic_recommendations") return ["warn", "Suggestion, not decided"];
  if (r.section === "open_questions") return r.answer ? ["ok", "Answered"] : ["warn", "Needs Bimad's answer"];
  if (r.section === "business_opportunities" && r.details.deal_status) return ["brand", String(r.details.deal_status)];
  if (r.section === "sensitive_information") return ["risk", "Restricted"];
  return null;
}

function Item({ r, founder, onChange }: { r: Row; founder: boolean; onChange: () => void }) {
  const [mode, setMode] = useState<"view" | "edit" | "answer" | "remove">("view");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const def = SECTIONS.find((s) => s.key === r.section)!;
  const badge = status(r);
  const d = r.details;
  const lines = def.fields
    .filter((x) => d[x.key] !== undefined && !["currency", "deal_status"].includes(x.key))
    .map((x) => [x.label, x.number ? `${d.currency} ${Number(d[x.key]).toLocaleString("en-GB")}` : String(d[x.key])]);
  async function run(work: () => Promise<unknown>) {
    setBusy(true); setError(null);
    try { await work(); setMode("view"); onChange(); } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }
  if (mode === "edit") return <li className="py-3"><RecordForm section={r.section} row={r} onDone={() => { setMode("view"); onChange(); }} onCancel={() => setMode("view")} /></li>;
  const act = "min-h-8 font-medium hover:underline";
  return (
    <li className="py-3 text-sm">
      <p className="flex flex-wrap items-center gap-2 font-semibold text-ink"><span className="min-w-0 break-words">{r.title}</span>{badge ? <Badge tone={badge[0]}>{badge[1]}</Badge> : null}</p>
      {lines.length ? (
        <dl className="mt-1 flex flex-wrap gap-x-5 gap-y-0.5">
          {lines.map(([k, v]) => <div key={k} className="flex min-w-0 gap-1.5"><dt className="shrink-0 text-muted">{k}:</dt><dd className="min-w-0 whitespace-pre-line break-words text-ink">{v}</dd></div>)}
        </dl>
      ) : null}
      {r.body ? <p className="mt-1 whitespace-pre-line break-words leading-relaxed text-ink">{r.body}</p> : null}
      {r.answer ? <p className="mt-1.5 whitespace-pre-line break-words rounded-lg bg-ok/[0.08] px-2.5 py-1.5 text-ink"><span className="font-semibold text-ok">Bimad&apos;s answer: </span>{r.answer}</p> : null}
      <ErrorNote message={error} />
      {mode === "answer" ? (
        <form className="mt-2 flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); const answer = String(new FormData(e.currentTarget).get("answer") ?? ""); void run(() => api.put(`/records/${r.id}/answer`, { answer })); }}>
          <textarea name="answer" aria-label="Your answer" autoFocus maxLength={4000} rows={2} defaultValue={r.answer ?? ""} placeholder={r.answer ? "Leave empty to open the question again" : "Your answer"} required={!r.answer} className={area} />
          <div className="flex gap-2"><Button type="submit" disabled={busy}>Save answer</Button><Button type="button" variant="plain" onClick={() => setMode("view")}>Cancel</Button></div>
        </form>
      ) : mode === "remove" ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span>Remove this record? Imperium stops using it.</span>
          <Button variant="danger" disabled={busy} onClick={() => run(() => api.del(`/records/${r.id}`))}>Remove</Button>
          <Button variant="plain" onClick={() => setMode("view")}>Keep</Button>
        </div>
      ) : (
        <p className="mt-1 flex flex-wrap items-center gap-x-4 text-xs text-muted">
          <span>{r.created_by_name} · {fmtTime(r.updated_at)}</span>
          {founder && r.section === "open_questions" ? <button className={`${act} text-brand`} onClick={() => setMode("answer")}>{r.answer ? "Change answer" : "Answer"}</button> : null}
          {r.can_edit ? <button className={`${act} text-brand`} aria-label={`Change ${r.title}`} onClick={() => setMode("edit")}>Change</button> : null}
          {r.can_edit ? <button className={act} aria-label={`Remove ${r.title}`} onClick={() => setMode("remove")}>Remove</button> : null}
        </p>
      )}
    </li>
  );
}

function Upload({ onLoaded }: { onLoaded: () => void }) {
  const [text, setText] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  function change(v: string) { setText(v); setResult(null); setError(null); }
  async function send(commit: boolean) {
    setBusy(true); setError(null);
    try {
      const r = await api.post<Result>("/records/import", { text, commit });
      setResult(r);
      if (r.loaded) { setText(""); onLoaded(); }
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }
  const fresh = result?.records.length ?? 0;
  const link = "min-h-8 cursor-pointer font-medium text-brand hover:underline";
  return (
    <div className="mb-4 rounded-xl border border-line/80 bg-raised/50 p-3.5 text-sm">
      <p className="mb-2 text-muted">One file can hold all sections, up to 500 records. Check it first: nothing is saved until you press Save.</p>
      <div className="mb-2 flex flex-wrap items-center gap-4">
        <label className={`${link} inline-flex items-center rounded focus-within:outline focus-within:outline-2 focus-within:outline-brand`}>Choose JSON file
          <input type="file" accept=".json,application/json" className="sr-only" onChange={async (e) => {
            const input = e.currentTarget;
            const file = input.files?.[0];
            if (file) change(await file.text());
            input.value = "";
          }} />
        </label>
        <button className={link} onClick={download}>Download template</button>
      </div>
      <textarea aria-label="Or paste the JSON here" value={text} onChange={(e) => change(e.target.value)} disabled={busy} rows={6} placeholder="Or paste the JSON here" className={`${area} font-mono text-xs`} />
      <ErrorNote message={error} />
      <div role="status" className="my-2">
        {!result ? null : result.loaded ? <p className="font-medium text-ok">Saved {plural(result.loaded, "record")}.</p> : result.errors.length ? (
          <>
            <p className="font-medium text-risk">Fix this first. Nothing was saved.</p>
            <ul className="mt-1 list-disc pl-5 text-risk">{result.errors.map((e, i) => <li key={i}>{e.where}: {e.message}</li>)}</ul>
          </>
        ) : fresh ? (
          <>
            <p className="font-medium text-ok">Ready to save {plural(fresh, "record")}:</p>
            <ul className="mt-1 max-h-60 overflow-y-auto pl-1">
              {result.records.map((x, i) => <li key={i} className="break-words"><span className="text-muted">{LABEL[x.section]}:</span> {x.title}</li>)}
            </ul>
          </>
        ) : <p>Every record in this file is already here.</p>}
        {result?.duplicates && fresh ? <p className="text-muted">{plural(result.duplicates, "record")} already here, skipped.</p> : null}
      </div>
      <div className="flex gap-2">
        <Button variant="plain" disabled={busy || !text.trim()} onClick={() => send(false)}>Check</Button>
        <Button disabled={busy || !text.trim() || !fresh || !!result?.errors.length} onClick={() => send(true)}>Save</Button>
      </div>
    </div>
  );
}
