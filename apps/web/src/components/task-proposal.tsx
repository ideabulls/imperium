"use client";

import { useEffect, useState } from "react";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Icon } from "@/components/icons";
import { AiTag, Badge, Card, Empty } from "@/components/ui";
import { api } from "@/lib/api";
import { ready, shifts, SIZE, type Proposal, type ProposalItem, type Shift } from "@/lib/plan-tasks";
import type { Member } from "@/lib/plans";
import { fmtDay } from "@/lib/tasks";

const area = `${fieldClass} w-full`;
const PRIORITIES = ["low", "normal", "high", "urgent"];

export function Shifts({ before, after, names }: { before: Shift; after: Shift; names?: Record<string, string> }) {
  return (
    <ul className="flex flex-col gap-1 text-sm">
      {shifts(before, after, names).map((s) => (
        <li key={s.label} className="flex flex-wrap items-center gap-x-2 text-ink">
          <span className="w-16 text-muted">{s.label}</span>
          <s className="text-muted">{s.from}</s><Icon name="arrowRight" size={14} className="text-muted" /><b className="font-semibold">{s.to}</b>
        </li>
      ))}
    </ul>
  );
}

function Edit({ item, proposal, team, onSaved, onClose }: { item: ProposalItem; proposal: Proposal; team: Member[]; onSaved: (p: Proposal) => void; onClose: () => void }) {
  const c = item.content;
  const fresh = item.action === "new";
  const [v, setV] = useState<Record<string, string>>(() => Object.fromEntries(
    (fresh ? ["title", "description", "definition_of_done", "supports", "priority", "effort_size", "starts_on", "due_on", "kpi", "kpi_target", "needs"] : ["priority", "starts_on", "due_on", "owner_id"])
      .map((k) => [k, String(c[k as keyof typeof c] ?? "")]),
  ));
  const [owner, setOwner] = useState(fresh ? item.owner_id ?? "" : "");
  const [reason, setReason] = useState(item.reason ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const put = (k: string) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value });

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    const dates = { starts_on: v.starts_on || null, due_on: v.due_on || null };
    try {
      onSaved(await api.patch<Proposal>(`/plan-tasks/${proposal.id}/items/${item.id}`, fresh
        ? { ...v, ...dates, owner_id: owner || null }
        : { ...dates, priority: v.priority || null, owner_id: v.owner_id || null, reason }));
      onClose();
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }

  const people = team.filter((m) => m.status === "active");
  const label = "flex flex-col gap-1 font-medium text-ink";
  return (
    <form onSubmit={save} className="animate-enter mt-3 flex flex-col gap-3 rounded-xl border border-brand/30 bg-canvas/60 p-3 text-sm md:p-4">
      {fresh ? (
        <>
          <label className={label}>Task<input required minLength={3} maxLength={200} value={v.title} onChange={put("title")} className={area} /></label>
          <label className={label}>What to do<textarea rows={3} maxLength={4000} value={v.description} onChange={put("description")} className={area} /></label>
          <label className={label}>Done means<textarea rows={2} maxLength={1000} value={v.definition_of_done} onChange={put("definition_of_done")} className={area} /></label>
        </>
      ) : <p className="text-muted">Leave a field empty to keep it as it is on the task.</p>}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className={label}>Person
          <select value={fresh ? owner : v.owner_id} onChange={(e) => (fresh ? setOwner(e.target.value) : setV({ ...v, owner_id: e.target.value }))} className={area}>
            <option value="">{fresh ? "Nobody yet" : "Keep"}</option>
            {people.map((m) => <option key={m.user_id} value={m.user_id}>{m.name}</option>)}
          </select>
        </label>
        <label className={label}>Priority
          <select value={v.priority} onChange={put("priority")} className={area}>
            {fresh ? null : <option value="">Keep</option>}
            {PRIORITIES.map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </label>
        <label className={label}>Starts<input type="date" value={v.starts_on} onChange={put("starts_on")} className={area} /></label>
        <label className={label}>Due<input type="date" value={v.due_on} onChange={put("due_on")} className={area} /></label>
      </div>
      {fresh ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <label className={label}>Size
            <select value={v.effort_size} onChange={put("effort_size")} className={area}>{Object.entries(SIZE).map(([k, s]) => <option key={k} value={k}>{s}</option>)}</select>
          </label>
          <label className={label}>Objective it serves<input maxLength={300} value={v.supports} onChange={put("supports")} className={area} /></label>
          <label className={label}>What is measured<input maxLength={200} value={v.kpi} onChange={put("kpi")} className={area} /></label>
          <label className={label}>Target<input maxLength={200} value={v.kpi_target} onChange={put("kpi_target")} className={area} /></label>
          <label className={`${label} sm:col-span-2`}>Needs from others<input maxLength={1000} value={v.needs} onChange={put("needs")} className={area} /></label>
        </div>
      ) : <label className={label}>Reason the person will read<input maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} className={area} /></label>}
      <ErrorNote message={error} />
      <div className="flex gap-2"><Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save changes"}</Button><Button type="button" variant="plain" onClick={onClose}>Cancel</Button></div>
    </form>
  );
}

function Rewrite({ proposal, personId, itemId, what, onStarted, onClose }: { proposal: Proposal; personId: string; itemId?: string; what: string; onStarted: () => void; onClose: () => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <form className="animate-enter mt-3 flex flex-col gap-2 rounded-xl border border-ai/30 bg-ai/[0.05] p-3 text-sm" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true); setError(null);
      try {
        await api.post(`/plan-tasks/${proposal.id}/regenerate`, { person_id: personId, item_id: itemId ?? null, instructions: text });
        onClose(); onStarted();
      } catch (err) { setError((err as Error).message); setBusy(false); }
    }}>
      <label className="flex flex-col gap-1 font-medium text-ink">What should Imperium change?
        <textarea required minLength={3} maxLength={2000} rows={2} value={text} onChange={(e) => setText(e.target.value)} className={area} />
      </label>
      <ErrorNote message={error} />
      <div className="flex gap-2"><Button type="submit" variant="ai" disabled={busy}><Icon name="sparkle" size={16} />{what}</Button><Button type="button" variant="plain" onClick={onClose}>Cancel</Button></div>
    </form>
  );
}

const DECIDED = { approved: ["Approved", "ok"], rejected: ["Rejected", "risk"] } as const;

function Row({ item, proposal, team, chosen, canDecide, onToggle, onSaved, onStarted }: {
  item: ProposalItem; proposal: Proposal; team: Member[]; chosen: boolean; canDecide: boolean; onToggle: () => void; onSaved: (p: Proposal) => void; onStarted: () => void;
}) {
  const [mode, setMode] = useState<"view" | "edit" | "rewrite">("view");
  const [open, setOpen] = useState(false);
  const c = item.content;
  const fresh = item.action === "new";
  const title = fresh ? c.title : item.task_title;
  const waiting = item.decision === "pending";
  const facts: [string, string | null | undefined][] = [
    ["What to do", c.description], ["Done means", c.definition_of_done], ["Needs from others", c.needs],
    ["Size", c.effort_size ? SIZE[c.effort_size] : null], ["Part of the plan", item.part_title], ["Why (only you see this)", item.reason],
  ];
  return (
    <li className="py-4 first:pt-1 last:pb-0">
      <div className="flex items-start gap-3">
        {waiting && canDecide ? <input type="checkbox" aria-label={`Choose ${title}`} checked={chosen} onChange={onToggle} className="mt-1 h-4 w-4 shrink-0 accent-brand" /> : null}
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-2">
            <b className="text-[15px] font-semibold leading-snug text-ink">{item.task_number ? <span className="font-normal text-muted">#{item.task_number} </span> : null}{title}</b>
            {fresh ? null : <Badge dot={false}>Change</Badge>}
            {fresh && proposal.kind === "realign" ? <Badge tone="brand" dot={false}>New task</Badge> : null}
            {c.priority === "urgent" || c.priority === "high" ? <Badge tone="risk" dot={false}>{c.priority}</Badge> : null}
            {item.edited ? <Badge dot={false}>Edited by you</Badge> : null}
            {waiting ? null : <Badge tone={DECIDED[item.decision as "approved" | "rejected"][1]}>{DECIDED[item.decision as "approved" | "rejected"][0]}</Badge>}
          </p>
          {fresh ? (
            <>
              <p className="mt-1 text-sm text-muted">
                {proposal.kind === "realign" ? <><b className="font-medium text-ink">{item.owner_name ?? "Nobody yet"}</b> · </> : null}
                {c.starts_on ? `${fmtDay(c.starts_on)} to ` : "Due "}{c.due_on ? fmtDay(c.due_on) : "no date yet"}
                {c.country ? ` · ${c.country}, ${c.division}` : ""}{c.kpi ? ` · ${c.kpi}${c.kpi_target ? `: ${c.kpi_target}` : ""}` : ""}
              </p>
              {c.supports ? <p className="mt-1 text-sm text-ink">{c.supports}</p> : null}
            </>
          ) : (
            <div className="mt-1.5 flex flex-col gap-1.5">
              <p className="text-sm text-muted">Now with <b className="font-medium text-ink">{item.owner_name}</b></p>
              <Shifts before={item.before ?? {}} after={c} names={item.names} />
              {item.reason ? <p className="text-sm text-ink">{item.reason}</p> : null}
            </div>
          )}
          {item.flags.length && waiting ? <p className="mt-2 flex items-start gap-1.5 text-sm text-risk"><Icon name="shield" size={15} className="mt-0.5" />{item.flags.join(" ")} Staff would read this.</p> : null}
          {item.checks.length ? <p className="mt-1.5 flex items-start gap-1.5 text-sm text-warn"><Icon name="alert" size={15} className="mt-0.5" />{item.checks.join(" ")}</p> : null}
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm font-semibold text-brand">
            {fresh ? <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="py-1 hover:underline">{open ? "Hide details" : "Details"}</button> : null}
            {waiting && canDecide ? <button type="button" onClick={() => setMode(mode === "edit" ? "view" : "edit")} className="py-1 hover:underline">Edit</button> : null}
            {waiting && canDecide && proposal.kind === "quarter" && item.owner_id ? <button type="button" onClick={() => setMode(mode === "rewrite" ? "view" : "rewrite")} className="py-1 hover:underline">Regenerate</button> : null}
          </div>
          {open ? (
            <dl className="animate-enter mt-2 grid gap-x-6 gap-y-2 rounded-xl bg-canvas/70 p-3 text-sm sm:grid-cols-2">
              {facts.filter(([, v]) => v).map(([k, v]) => <div key={k}><dt className="text-xs font-semibold text-muted">{k}</dt><dd className="whitespace-pre-line text-ink">{v}</dd></div>)}
            </dl>
          ) : null}
          {mode === "edit" ? <Edit item={item} proposal={proposal} team={team} onSaved={onSaved} onClose={() => setMode("view")} /> : null}
          {mode === "rewrite" && item.owner_id ? <Rewrite proposal={proposal} personId={item.owner_id} itemId={item.id} what="Rewrite this task" onStarted={onStarted} onClose={() => setMode("view")} /> : null}
        </div>
      </div>
    </li>
  );
}

// One proposal with its decision: used for the tasks of a quarter and for urgent changes.
export function ProposalReview({ proposal: p, team, onChange, onReload }: { proposal: Proposal; team: Member[]; onChange: (p: Proposal) => void; onReload: () => void }) {
  const [picked, setPicked] = useState<Record<string, boolean>>({});
  const [again, setAgain] = useState<string | null>(null);
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { setPicked({}); setSure(false); setError(null); }, [p.id]);

  const waiting = p.items.filter((i) => i.decision === "pending");
  const canDecide = p.status === "pending" && !p.writing;
  const chosen = waiting.filter((i) => picked[i.id] ?? ready(i));
  const thing = p.kind === "quarter" ? "task" : "change";
  const many = (n: number) => `${n} ${thing}${n === 1 ? "" : "s"}`;

  async function send(path: string, body?: unknown) {
    setBusy(true); setError(null);
    try { onChange(await api.post<Proposal>(`/plan-tasks/${p.id}/${path}`, body)); } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }
  const decide = (decision: "approve" | "reject") => send("decide", { decision, seen: p.updated_at, item_ids: chosen.map((i) => i.id) });

  const groups: [string, string, ProposalItem[]][] = p.kind === "realign" ? (p.items.length ? [["all", "What would change", p.items]] : []) : (() => {
    const by = new Map<string, ProposalItem[]>();
    for (const i of p.items) by.set(i.owner_id ?? "", [...(by.get(i.owner_id ?? "") ?? []), i]);
    return [...by].map(([id, items]) => [id, items[0].owner_name ?? "Nobody yet", items]);
  })();

  return (
    <div className="flex flex-col gap-4">
      {canDecide && waiting.length && p.move_to_version ? (
        <Card title={`Plan version ${p.move_to_version} is in force now`} icon="alert" tone="warn">
          <p className="mb-3 text-sm text-ink">{p.blocked_because} You can keep the {many(waiting.length)} that wait here and use them for version {p.move_to_version}. Nothing is written again and nothing goes to staff yet. If the new version differs much, write new tasks instead.</p>
          <Button disabled={busy} onClick={() => send("move")}><Icon name="check" size={16} />Keep these tasks for version {p.move_to_version}</Button>
        </Card>
      ) : null}
      {canDecide && waiting.length ? (
        <Card title="Your decision" icon="shield" tone="brand">
          <div className="flex flex-wrap items-center gap-2">
            <Button disabled={busy || !chosen.length || !!p.blocked_because} onClick={() => decide("approve")}><Icon name="check" size={16} />{chosen.length === waiting.length ? `Approve all ${many(waiting.length)}` : `Approve ${chosen.length} of ${many(waiting.length)}`}</Button>
            <Button variant="danger" disabled={busy || !chosen.length} onBlur={() => setSure(false)} onClick={() => { if (sure) void decide("reject"); setSure(!sure); }}>{sure ? `Yes, reject ${many(chosen.length)}` : `Reject ${chosen.length === waiting.length ? "all" : chosen.length}`}</Button>
            {chosen.length < waiting.length ? <Button variant="ghost" onClick={() => setPicked(Object.fromEntries(waiting.map((i) => [i.id, true])))}>Choose all</Button> : <Button variant="ghost" onClick={() => setPicked(Object.fromEntries(waiting.map((i) => [i.id, false])))}>Choose none</Button>}
          </div>
          <p className="mt-2 text-sm text-muted">{p.blocked_because ?? "Only what you approve reaches staff, at once. The rest keeps waiting here."}</p>
          <div className="mt-2"><ErrorNote message={error} /></div>
        </Card>
      ) : <ErrorNote message={error} />}
      {canDecide && !p.items.length ? (
        <Card title="Nothing has to change" icon="check" tone="ok"><Button variant="plain" disabled={busy} onClick={() => send("close")}>Close</Button></Card>
      ) : null}
      {p.checks.length && p.status === "pending" ? (
        <Card title="Look at these first" icon="alert" tone="warn"><ul className="flex flex-col gap-1.5 text-sm text-ink">{p.checks.map((c) => <li key={c}>{c}</li>)}</ul></Card>
      ) : null}
      {groups.map(([id, name, items]) => {
        const load = p.people.find((x) => x.user_id === id);
        return (
          <Card key={id} title={name} icon={p.kind === "quarter" ? "user" : "tasks"} action={load?.peak_week && p.status === "pending" ? <span className={load.peak_points > load.capacity_points ? "text-risk" : "text-muted"}>Busiest week {load.peak_points} of {load.capacity_points} points</span> : null}>
            {load?.note ? <p className="mb-3 flex items-start gap-2 rounded-xl border border-ai/20 bg-ai/[0.04] px-3 py-2 text-sm text-ink"><AiTag />{load.note}</p> : null}
            <ul className="divide-y divide-line/60">
              {items.map((i) => (
                <Row key={i.id} item={i} proposal={p} team={team} canDecide={canDecide} chosen={picked[i.id] ?? ready(i)} onToggle={() => setPicked({ ...picked, [i.id]: !(picked[i.id] ?? ready(i)) })} onSaved={onChange} onStarted={onReload} />
              ))}
            </ul>
            {canDecide && p.kind === "quarter" && id ? (
              again === id
                ? <Rewrite proposal={p} personId={id} what={`Rewrite ${name}'s tasks`} onStarted={onReload} onClose={() => setAgain(null)} />
                : <Button variant="plain" className="mt-3" onClick={() => setAgain(id)}><Icon name="sparkle" size={15} />Regenerate all for {name}</Button>
            ) : null}
          </Card>
        );
      })}
      {p.status === "closed" && !p.items.length ? <Empty>Closed without a change.</Empty> : null}
    </div>
  );
}
