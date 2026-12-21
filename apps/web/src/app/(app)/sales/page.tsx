"use client";

import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/tasks";

type Company = {
  id: string;
  name: string;
  website: string | null;
  industry: string | null;
  location: string | null;
  status: string;
  source: string;
  priority: string | null;
  fit: number | null;
  intent: number | null;
  combined: number | null;
  products: string[];
  flags: string[];
  last_researched_at: string | null;
  pushed_at: string | null;
};
type Evidence = { kind: string; signal_type: string | null; claim: string; url: string; source_title: string | null; published_on: string | null; accessed_on: string; label: string };
type Contact = { name: string | null; title: string | null; channel: string; value: string | null; source_url: string | null; verification: string };
type Detail = Company & {
  profile: string | null;
  unverified_notes: string | null;
  requirements: { need: string; product: string; strength: string }[];
  next_action: string | null;
  score_detail: { detail: { score: string; factor: string; points: number; max: number; why: string }[] } | null;
  reject_reason: string | null;
  crm_note: string | null;
  duplicate_of_name: string | null;
  evidence: Evidence[];
  contacts: Contact[];
  runs: { mode: string; status: string; searches: number; cost_usd: number; error: string | null; created_at: string }[];
};
type Settings = { enabled: boolean; push_enabled: boolean; research_per_day: number; monthly_cap_usd: number; mode: string; validator_name: string; owner_name: string };
type Summary = {
  summary: { waiting_approval: number; approved_not_pushed: number; to_validate: number; researched_7d: number; pushed_7d: number; by_status: Record<string, number>; by_priority: Record<string, number> };
  settings: Settings;
  month_spent_usd: number;
  month_cap_usd: number;
  crm_configured: boolean;
  industries: string[];
};
type Dnc = { id: string; label: string; domain: string | null; reason: string | null; added_by: string | null };

const field = fieldClass;
const STATUS: Record<string, string> = {
  candidate: "Candidate",
  queued: "Queued",
  researching: "Researching",
  researched: "Researched",
  pending_approval: "Waiting for Bimad",
  approved: "Approved, not in CRM yet",
  rejected: "Rejected",
  pushed: "In CRM, to validate",
  validated: "Validated",
  duplicate: "Duplicate",
  in_crm: "Already in CRM",
  do_not_contact: "Do not contact",
  failed: "Research failed",
};
const PRI: Record<string, string> = { A: "bg-ok/15 text-ok", B: "bg-brand/10 text-brand", C: "bg-warn/15 text-warn", D: "bg-line text-muted" };
const LABEL: Record<string, string> = { fact: "text-ok", assumption: "text-warn", unverified: "text-risk" };

function Pill({ p }: { p: string | null }) {
  if (!p) return null;
  return <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${PRI[p]}`}>{p}</span>;
}

function CompanyView({ id, isFounder, isValidator, onChange }: { id: string; isFounder: boolean; isValidator: boolean; onChange: () => void }) {
  const [d, setD] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<Detail>(`/sales/companies/${id}`).then(setD).catch((e: Error) => setError(e.message));
  }, [id]);
  useEffect(load, [load]);
  async function act(path: string, msg: string) {
    setError(null);
    try {
      await api.post(path);
      setNote(msg);
      load();
      onChange();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  if (!d) return <ErrorNote message={error} />;
  return (
    <Card title={d.name}>
      <div className="flex flex-col gap-3 text-sm">
        <p className="flex flex-wrap items-center gap-2 text-xs text-muted">
          <Pill p={d.priority} />
          <span>{STATUS[d.status] ?? d.status}</span>
          {d.combined !== null ? <span>Fit {d.fit} · Intent {d.intent} · Combined {d.combined}</span> : null}
          {d.website ? <a className="underline" href={d.website.startsWith("http") ? d.website : `https://${d.website}`} target="_blank" rel="noreferrer">{d.website}</a> : null}
        </p>
        <p className="text-xs text-muted">{[d.industry, d.location].filter(Boolean).join(" · ")}</p>
        {d.profile ? <p>{d.profile}</p> : null}
        {d.duplicate_of_name ? <p className="text-warn">Duplicate of {d.duplicate_of_name}.</p> : null}
        {d.reject_reason ? <p className="text-risk">Rejected: {d.reject_reason}</p> : null}
        {d.crm_note ? <p className="text-muted">CRM: {d.crm_note} {d.pushed_at ? `(${fmtTime(d.pushed_at)})` : ""}</p> : null}
        {d.next_action ? <p><span className="font-medium">Next action:</span> {d.next_action}</p> : null}
        {d.flags.length ? (
          <ul className="list-disc pl-5 text-xs text-warn">{d.flags.map((f) => <li key={f}>{f}</li>)}</ul>
        ) : null}
        {d.requirements.length ? (
          <div>
            <p className="font-medium">Likely needs</p>
            <ul className="list-disc pl-5">{d.requirements.map((r) => <li key={r.need}>{r.need} → {r.product} ({r.strength})</li>)}</ul>
          </div>
        ) : null}
        {d.score_detail ? (
          <div>
            <p className="font-medium">How the score was built</p>
            <table className="w-full text-xs">
              <tbody>
                {d.score_detail.detail.map((x) => (
                  <tr key={x.score + x.factor} className="border-t border-line">
                    <td className="py-1 pr-2 capitalize text-muted">{x.score}</td>
                    <td className="py-1 pr-2">{x.factor}</td>
                    <td className="py-1 pr-2 text-right tabular-nums">{x.points}/{x.max}</td>
                    <td className="py-1 text-muted">{x.why}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        <div>
          <p className="font-medium">Decision-makers and contacts</p>
          {d.contacts.length === 0 ? <Empty>No sourced contacts.</Empty> : (
            <ul className="flex flex-col gap-1">
              {d.contacts.map((c, i) => (
                <li key={i}>
                  {c.name ? <span className="font-medium">{c.name}</span> : <span>Company channel</span>}
                  {c.title ? `, ${c.title}` : ""}
                  {c.value ? ` · ${c.value}` : ""}
                  {" · "}
                  <span className={c.verification === "verified" ? "text-ok" : "text-risk"}>{c.verification}</span>
                  {c.source_url ? <> · <a className="underline" href={c.source_url} target="_blank" rel="noreferrer">source</a></> : null}
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <p className="font-medium">Evidence</p>
          {d.evidence.length === 0 ? <Empty>Not researched yet.</Empty> : (
            <ul className="flex flex-col gap-1">
              {d.evidence.map((e, i) => (
                <li key={i}>
                  <span className={`text-xs font-medium ${LABEL[e.label]}`}>{e.label}</span>
                  {e.signal_type ? <span className="ml-1 rounded bg-brand/10 px-1 text-xs text-brand">{e.signal_type}</span> : null}{" "}
                  {e.claim}{" "}
                  <a className="text-xs underline" href={e.url} target="_blank" rel="noreferrer">{e.source_title || "source"}</a>
                  <span className="text-xs text-muted"> · published {e.published_on ?? "undated"} · read {e.accessed_on}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        {d.unverified_notes ? <p className="text-xs text-muted">Unverified: {d.unverified_notes}</p> : null}
        {d.runs.length ? (
          <p className="text-xs text-muted">
            Research runs: {d.runs.map((r) => `${fmtTime(r.created_at)} ${r.mode} ${r.status}, ${r.searches} searches, USD ${r.cost_usd.toFixed(2)}${r.error ? ` (${r.error})` : ""}`).join("; ")}
          </p>
        ) : null}
        <ErrorNote message={error} />
        {note ? <p className="text-xs text-ok">{note}</p> : null}
        <div className="flex flex-wrap gap-2">
          {isFounder && !["researching", "queued", "do_not_contact"].includes(d.status) ? (
            <Button variant="plain" onClick={() => act(`/sales/companies/${d.id}/research`, "Research started. It takes a few minutes; refresh to see it.")}>
              {d.last_researched_at ? "Research again now" : "Research now"}
            </Button>
          ) : null}
          {isFounder && ["researched", "rejected", "pending_approval", "pushed", "validated", "in_crm"].includes(d.status) ? (
            <Button onClick={() => act(`/sales/companies/${d.id}/approve`, "Approved. It goes to the CRM pool as JoyV within a few minutes if the CRM push is on in Settings; otherwise click Push approved now after turning it on.")}>
              {["pushed", "validated", "in_crm"].includes(d.status) ? "Send to CRM pool again (delete the old record first)" : "Approve and send to CRM pool"}
            </Button>
          ) : null}
          {isValidator && d.status === "pushed" ? (
            <Button onClick={() => act(`/sales/companies/${d.id}/validated`, "Marked validated.")}>Mark validated in CRM</Button>
          ) : null}
        </div>
      </div>
    </Card>
  );
}

function AddCompany({ industries, onDone }: { industries: string[]; onDone: () => void }) {
  const [f, setF] = useState({ name: "", website: "", industry: "", location: "" });
  const [error, setError] = useState<string | null>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api.post("/sales/companies", {
        name: f.name,
        website: f.website || null,
        industry: f.industry || null,
        location: f.location || null,
      });
      setF({ name: "", website: "", industry: "", location: "" });
      onDone();
    } catch (err) {
      setError((err as Error).message);
    }
  }
  return (
    <Card title="Add a company to research">
      <form onSubmit={submit} className="flex flex-col gap-2">
        <input aria-label="Company name" required minLength={2} placeholder="Company name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} className={field} />
        <input aria-label="Website" placeholder="Website (optional)" value={f.website} onChange={(e) => setF({ ...f, website: e.target.value })} className={field} />
        <select value={f.industry} onChange={(e) => setF({ ...f, industry: e.target.value })} className={field} aria-label="Industry">
          <option value="">Industry (optional)</option>
          {industries.map((i) => <option key={i}>{i}</option>)}
        </select>
        <input aria-label="Location" placeholder="Location (optional)" value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} className={field} />
        <ErrorNote message={error} />
        <Button type="submit">Add candidate</Button>
      </form>
    </Card>
  );
}

function SettingsCard({ s, onDone }: { s: Summary; onDone: () => void }) {
  const [v, setV] = useState<Settings>(s.settings);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [industry, setIndustry] = useState("");
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api.put("/sales/settings", v);
      setMsg("Saved.");
      onDone();
    } catch (err) {
      setError((err as Error).message);
    }
  }
  async function run(path: string, body: unknown, done: string) {
    setError(null);
    try {
      const r = await api.post<{ message?: string }>(path, body);
      setMsg(r?.message ?? done);
    } catch (err) {
      setError((err as Error).message);
    }
  }
  return (
    <Card title="Settings (Bimad)">
      <form onSubmit={save} className="flex flex-col gap-2 text-sm">
        <label className="flex items-center gap-2"><input type="checkbox" checked={!!v.enabled} onChange={(e) => setV({ ...v, enabled: e.target.checked })} /> Daily research and weekly discovery on</label>
        <label className="flex items-center gap-2"><input type="checkbox" checked={!!v.push_enabled} onChange={(e) => setV({ ...v, push_enabled: e.target.checked })} /> Push approved prospects to the CRM as JoyV</label>
        <label className="flex items-center gap-2">Companies per working day <input type="number" min={0} max={30} value={v.research_per_day} onChange={(e) => setV({ ...v, research_per_day: Number(e.target.value) })} className={`${field} w-20`} /></label>
        <label className="flex items-center gap-2">Monthly cap (USD) <input type="number" min={0} max={100} value={v.monthly_cap_usd} onChange={(e) => setV({ ...v, monthly_cap_usd: Number(e.target.value) })} className={`${field} w-24`} /></label>
        <label className="flex items-center gap-2">Research mode
          <select value={v.mode} onChange={(e) => setV({ ...v, mode: e.target.value })} className={field}>
            <option value="batch">Overnight batch (half price)</option>
            <option value="live">Live (one at a time)</option>
          </select>
        </label>
        <label className="flex items-center gap-2">Validator <input value={v.validator_name} onChange={(e) => setV({ ...v, validator_name: e.target.value })} className={`${field} w-32`} /></label>
        <label className="flex items-center gap-2">Outreach owner <input value={v.owner_name} onChange={(e) => setV({ ...v, owner_name: e.target.value })} className={`${field} w-32`} /></label>
        <Button type="submit">Save settings</Button>
      </form>
      <div className="mt-3 flex flex-col gap-2 border-t border-line pt-3 text-sm">
        <p className="text-xs text-muted">CRM link: {s.crm_configured ? "JoyV password is set on the server." : "JoyV password not set yet (OPERAPLEX_JOYV_PASSWORD on Render)."}</p>
        <div className="flex flex-wrap gap-2">
          <Button variant="plain" onClick={() => run("/sales/crm-check", undefined, "Checked")}>Test JoyV sign-in</Button>
          <Button variant="plain" onClick={() => run("/sales/push", undefined, "Collecting results and pushing approved prospects…")}>Push approved now</Button>
          <a className="rounded-md border border-line px-3 py-2 text-sm font-medium" href="/api/proxy/sales/export.csv" download="sales-prospects.csv">Download approved as CSV</a>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select value={industry} onChange={(e) => setIndustry(e.target.value)} className={field} aria-label="Industry to discover">
            <option value="">Next industry in rotation</option>
            {s.industries.filter((i) => i !== "Other").map((i) => <option key={i}>{i}</option>)}
          </select>
          <Button variant="plain" onClick={() => run("/sales/discover", { industry: industry || null, count: 10 }, "Discovery started. New candidates appear in a few minutes.")}>Find 10 candidates</Button>
        </div>
      </div>
      <ErrorNote message={error} />
      {msg ? <p className="mt-2 text-xs text-ok">{msg}</p> : null}
    </Card>
  );
}

function DoNotContact({ isFounder }: { isFounder: boolean }) {
  const [rows, setRows] = useState<Dnc[]>([]);
  const [f, setF] = useState({ label: "", website: "", reason: "" });
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<Dnc[]>("/sales/do-not-contact").then(setRows).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  async function add(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api.post("/sales/do-not-contact", { label: f.label, website: f.website || null, reason: f.reason || null });
      setF({ label: "", website: "", reason: "" });
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }
  return (
    <Card title="Do not contact">
      <form onSubmit={add} className="flex flex-col gap-2">
        <input aria-label="Company name" required minLength={2} placeholder="Company name" value={f.label} onChange={(e) => setF({ ...f, label: e.target.value })} className={field} />
        <input aria-label="Website" placeholder="Website (optional)" value={f.website} onChange={(e) => setF({ ...f, website: e.target.value })} className={field} />
        <input aria-label="Reason" placeholder="Reason (opt-out, existing client…)" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} className={field} />
        <Button type="submit" variant="plain">Add to list</Button>
      </form>
      <ErrorNote message={error} />
      <ul className="mt-2 divide-y divide-line text-sm">
        {rows.map((r) => (
          <li key={r.id} className="flex items-center justify-between py-1">
            <span>{r.label}{r.domain ? ` (${r.domain})` : ""}{r.reason ? <span className="text-xs text-muted"> · {r.reason}</span> : null}</span>
            {isFounder ? <button className="text-xs text-risk underline" onClick={() => api.del(`/sales/do-not-contact/${r.id}`).then(load).catch((e: Error) => setError(e.message))}>Remove</button> : null}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function PoolImport() {
  const [text, setText] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function go(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const r = await api.post<{ added: number; already_known: number }>("/sales/pool-import", { csv: text });
      setMsg(`${r.added} added as already in the CRM, ${r.already_known} were known.`);
      setText("");
    } catch (err) {
      setError((err as Error).message);
    }
  }
  return (
    <Card title="Companies already in the CRM pool">
      <form onSubmit={go} className="flex flex-col gap-2">
        <p className="text-xs text-muted">Paste a CSV export of the pool (columns: Name, and Website or Email if you have them). Imperium will never research these again.</p>
        <textarea aria-label="Text" required rows={4} value={text} onChange={(e) => setText(e.target.value)} className={field} placeholder={"Name,Email\nAcme Ltd,info@acme.com"} />
        <Button type="submit" variant="plain">Import</Button>
      </form>
      <ErrorNote message={error} />
      {msg ? <p className="mt-2 text-xs text-ok">{msg}</p> : null}
    </Card>
  );
}

export default function SalesPage() {
  const me = useMe();
  const [s, setS] = useState<Summary | null>(null);
  const [rows, setRows] = useState<Company[] | null>(null);
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    const p = new URLSearchParams();
    if (status) p.set("status", status);
    if (priority) p.set("priority", priority);
    if (q) p.set("q", q);
    api.get<Company[]>(`/sales/companies?${p}`).then(setRows).catch((e: Error) => setError(e.message));
    api.get<Summary>("/sales/summary").then(setS).catch((e: Error) => setError(e.message));
  }, [status, priority, q]);
  useEffect(load, [load]);
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("company");
    if (id) setOpen(id);
  }, []);
  const isFounder = me?.role === "founder";
  const validator = s?.settings.validator_name ?? "Joy";
  const first = (me?.full_name ?? "").split(" ")[0]?.toLowerCase();
  const isValidator = isFounder || first === validator.toLowerCase() || me?.full_name.toLowerCase() === validator.toLowerCase();
  const sum = s?.summary;
  return (
    <>
      <PageTitle sub="Evidence-backed Nigerian B2B prospects. Bimad approves each one before it reaches the CRM.">Sales Intelligence</PageTitle>
      <ErrorNote message={error} />
      {sum ? (
        <div className="mb-4 grid grid-cols-2 gap-2 text-sm sm:grid-cols-5">
          {[
            ["Waiting for Bimad", sum.waiting_approval],
            ["Approved, not pushed", sum.approved_not_pushed],
            [`To validate (${validator})`, sum.to_validate],
            ["Researched, 7 days", sum.researched_7d],
            ["Pushed, 7 days", sum.pushed_7d],
          ].map(([k, v]) => (
            <div key={k} className="rounded-xl border border-line bg-surface p-3">
              <p className="text-xs text-muted">{k}</p>
              <p className="text-xl font-semibold tabular-nums">{v}</p>
            </div>
          ))}
        </div>
      ) : null}
      {s ? (
        <p className="mb-4 text-xs text-muted">
          {s.settings.enabled ? "Daily research is on." : "Daily research is off: only research you start runs."} Research spend this month: USD {s.month_spent_usd.toFixed(2)} of {s.month_cap_usd.toFixed(0)}.
        </p>
      ) : null}
      <div className="grid gap-4 lg:grid-cols-[1fr_22rem]">
        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap gap-2">
            <input aria-label="Search name" placeholder="Search name" value={q} onChange={(e) => setQ(e.target.value)} className={field} />
            <select value={status} onChange={(e) => setStatus(e.target.value)} className={field} aria-label="Status">
              <option value="">All statuses</option>
              {Object.entries(STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
            <select value={priority} onChange={(e) => setPriority(e.target.value)} className={field} aria-label="Priority">
              <option value="">All priorities</option>
              {["A", "B", "C", "D"].map((p) => <option key={p}>{p}</option>)}
            </select>
          </div>
          {open ? (
            <div>
              <button className="mb-2 text-xs underline" onClick={() => setOpen(null)}>← Back to the list</button>
              <CompanyView id={open} isFounder={isFounder} isValidator={isValidator} onChange={load} />
            </div>
          ) : (
            <Card title="Prospect register">
              {!rows ? null : rows.length === 0 ? <Empty>No companies yet. Add one, or let discovery find candidates.</Empty> : (
                <ul className="divide-y divide-line text-sm">
                  {rows.map((c) => (
                    <li key={c.id} className="py-2">
                      <button className="flex w-full flex-wrap items-center gap-2 text-left" onClick={() => setOpen(c.id)}>
                        <Pill p={c.priority} />
                        <span className="font-medium">{c.name}</span>
                        <span className="text-xs text-muted">{[c.industry, c.location].filter(Boolean).join(" · ")}</span>
                        {c.combined !== null ? <span className="text-xs tabular-nums text-muted">Fit {c.fit} · Intent {c.intent} · {c.combined}</span> : null}
                        <span className="ml-auto text-xs text-muted">{STATUS[c.status] ?? c.status}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}
        </div>
        <div className="flex flex-col gap-4">
          {s ? <AddCompany industries={s.industries} onDone={load} /> : null}
          {isFounder && s ? <SettingsCard s={s} onDone={load} /> : null}
          <DoNotContact isFounder={isFounder} />
          {isValidator ? <PoolImport /> : null}
        </div>
      </div>
    </>
  );
}
