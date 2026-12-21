"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote, fieldClass } from "@/components/form";
import { Card, Loading, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { DAYS, hhmm, LEVEL, type Profile, type ProfileFields, type Skill } from "@/lib/profile";

type Person = { id: string; full_name: string; role: string };

const field = fieldClass;

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1 py-2 sm:grid-cols-[12rem_1fr]">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="whitespace-pre-line text-sm">{children}</dd>
    </div>
  );
}

function Areas({ p }: { p: Profile }) {
  if (!p.areas.length) return <span className="text-muted">No areas yet</span>;
  return (
    <ul className="flex flex-col gap-1">
      {p.areas.map((a) => (
        <li key={`${a.hat_id}-${a.role}`}>
          {a.name}{" "}
          <span className="text-xs text-muted">
            {a.role === "owner" ? `owner, ${a.weight}` : "backup"}
          </span>
        </li>
      ))}
    </ul>
  );
}

function View({ p, names }: { p: Profile; names: Record<string, string> }) {
  const dash = <span className="text-muted">Not set</span>;
  return (
    <dl className="divide-y divide-line">
      <Row label="Job title">{p.job_title ?? dash}</Row>
      <Row label="Job description">{p.job_description ?? dash}</Row>
      <Row label="Responsibility areas"><Areas p={p} /></Row>
      <Row label="Other duties">{p.other_duties ?? dash}</Row>
      <Row label="Skills">{p.skills.length ? p.skills.map((s) => `${s.name} (${LEVEL[s.level]})`).join(", ") : dash}</Row>
      <Row label="Experience">{p.experience ?? dash}{p.years_in_role != null ? `\n${p.years_in_role} years in this role` : ""}</Row>
      <Row label="Decision authority">{p.decision_authority ?? dash}</Row>
      <Row label="Spending limit">{p.spend_limit != null ? `${Number(p.spend_limit).toLocaleString("en-GB")} ${p.spend_currency}` : dash}</Row>
      <Row label="Working schedule">{p.working_days.map((d) => DAYS[d - 1]).join(", ")}, {hhmm(p.start_time)} to {hhmm(p.end_time)}</Row>
      <Row label="Reports to">{p.reports_to_name ?? dash}</Row>
      <Row label="May direct">{p.may_direct.length ? p.may_direct.map((id) => names[id] ?? "Someone").join(", ") : dash}</Row>
      <Row label="Outside projects">{p.outside_projects.length ? p.outside_projects.join(", ") : dash}</Row>
      <Row label="Weekly capacity">{p.capacity_points} load points</Row>
      <Row label="Own KPI targets">
        {Object.keys(p.kpi_targets).length ? Object.entries(p.kpi_targets).map(([k, v]) => `${k}: ${v}`).join(", ") : "Company targets"}
      </Row>
    </dl>
  );
}

const fromProfile = (p: Profile): ProfileFields => ({
  job_title: p.job_title, job_description: p.job_description, other_duties: p.other_duties,
  skills: p.skills, experience: p.experience, years_in_role: p.years_in_role,
  decision_authority: p.decision_authority, spend_limit: p.spend_limit, spend_currency: p.spend_currency,
  working_days: p.working_days, start_time: hhmm(p.start_time), end_time: hhmm(p.end_time),
  reports_to: p.reports_to, may_direct: p.may_direct, outside_projects: p.outside_projects,
  capacity_points: p.capacity_points, kpi_targets: p.kpi_targets,
});

function Editor({ p, people, onSaved, onCancel }: { p: Profile; people: Person[]; onSaved: (p: Profile) => void; onCancel: () => void }) {
  const [v, setV] = useState<ProfileFields>(fromProfile(p));
  const [projects, setProjects] = useState(p.outside_projects.join("\n"));
  const [kpis, setKpis] = useState(Object.entries(p.kpi_targets).map(([k, n]) => `${k}=${n}`).join("\n"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = <K extends keyof ProfileFields>(k: K, val: ProfileFields[K]) => setV((x) => ({ ...x, [k]: val }));
  const others = people.filter((x) => x.id !== p.user_id && x.role !== "founder");
  const text = (k: "job_title" | "job_description" | "other_duties" | "experience" | "decision_authority", label: string, rows = 0, max = 4000) => (
    <label className="flex flex-col gap-1 text-sm font-medium">
      {label}
      {rows ? (
        <textarea rows={rows} maxLength={max} value={v[k] ?? ""} onChange={(e) => set(k, e.target.value)} className={`${field} font-normal`} />
      ) : (
        <input maxLength={max} value={v[k] ?? ""} onChange={(e) => set(k, e.target.value)} className={`${field} font-normal`} />
      )}
    </label>
  );

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    const targets: Record<string, number> = {};
    for (const line of kpis.split("\n").map((l) => l.trim()).filter(Boolean)) {
      const [k, n] = line.split("=").map((s) => s.trim());
      if (!k || n === undefined || Number.isNaN(Number(n))) { setError(`KPI target "${line}" should look like done_on_time=85`); return; }
      targets[k] = Number(n);
    }
    const num = (x: string | number | null) => (x === null || x === "" ? null : Number(x));
    setBusy(true);
    try {
      const saved = await api.put<Profile>(`/users/${p.user_id}/profile`, {
        ...v,
        years_in_role: num(v.years_in_role),
        spend_limit: num(v.spend_limit),
        spend_currency: v.spend_currency ? v.spend_currency.toUpperCase() : null,
        skills: v.skills.filter((s) => s.name.trim()),
        outside_projects: projects.split("\n").map((s) => s.trim()).filter(Boolean),
        kpi_targets: targets,
      });
      onSaved(saved);
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(false);
  }

  return (
    <form className="flex flex-col gap-3" onSubmit={save}>
      {text("job_title", "Job title", 0, 120)}
      {text("job_description", "Job description", 6, 8000)}
      <p className="text-xs text-muted">Responsibility areas are set on the Areas screen, where each can be primary or secondary.</p>
      {text("other_duties", "Other duties", 3)}
      <fieldset className="flex flex-col gap-2 text-sm">
        <legend className="mb-1 font-medium">Skills</legend>
        {v.skills.map((s, i) => (
          <div key={i} className="flex gap-2">
            <input aria-label="Skill" value={s.name} maxLength={80} onChange={(e) => set("skills", v.skills.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} className={`${field} flex-1`} />
            <select aria-label="Skill level" value={s.level} onChange={(e) => set("skills", v.skills.map((x, j) => (j === i ? { ...x, level: e.target.value as Skill["level"] } : x)))} className={field}>
              {Object.entries(LEVEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
            <button type="button" className="text-xs text-risk underline" onClick={() => set("skills", v.skills.filter((_, j) => j !== i))}>Remove</button>
          </div>
        ))}
        <button type="button" className="self-start text-xs text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand" onClick={() => set("skills", [...v.skills, { name: "", level: "working" }])}>Add a skill</button>
      </fieldset>
      {text("experience", "Experience", 3)}
      <label className="flex flex-col gap-1 text-sm font-medium">
        Years in this role
        <input type="number" min={0} max={60} step={0.5} value={v.years_in_role ?? ""} onChange={(e) => set("years_in_role", e.target.value)} className={`${field} w-32 font-normal`} />
      </label>
      {text("decision_authority", "Decision authority", 3, 2000)}
      <div className="flex flex-wrap gap-2">
        <label className="flex flex-col gap-1 text-sm font-medium">
          Spending limit
          <input type="number" min={0} step="0.01" value={v.spend_limit ?? ""} onChange={(e) => set("spend_limit", e.target.value)} className={`${field} w-40 font-normal`} />
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium">
          Currency
          <input maxLength={3} placeholder="NGN" value={v.spend_currency ?? ""} onChange={(e) => set("spend_currency", e.target.value || null)} className={`${field} w-24 font-normal uppercase`} />
        </label>
      </div>
      <fieldset className="flex flex-col gap-2 text-sm">
        <legend className="mb-1 font-medium">Working schedule</legend>
        <div className="flex flex-wrap gap-3">
          {DAYS.map((d, i) => (
            <label key={d} className="flex items-center gap-1">
              <input type="checkbox" checked={v.working_days.includes(i + 1)}
                onChange={(e) => set("working_days", e.target.checked ? [...v.working_days, i + 1].sort() : v.working_days.filter((x) => x !== i + 1))} />
              {d}
            </label>
          ))}
        </div>
        <div className="flex items-center gap-2">
          <input type="time" aria-label="Start time" value={v.start_time} onChange={(e) => set("start_time", e.target.value)} className={field} />
          to
          <input type="time" aria-label="End time" value={v.end_time} onChange={(e) => set("end_time", e.target.value)} className={field} />
        </div>
        <p className="text-xs text-muted">Company holidays and Saturdays/Sundays off still apply company-wide.</p>
      </fieldset>
      <label className="flex flex-col gap-1 text-sm font-medium">
        Reports to
        <select value={v.reports_to ?? ""} onChange={(e) => set("reports_to", e.target.value || null)} className={`${field} font-normal`}>
          <option value="">Bimad (default)</option>
          {others.map((x) => <option key={x.id} value={x.id}>{x.full_name}</option>)}
        </select>
      </label>
      <fieldset className="flex flex-col gap-1 text-sm">
        <legend className="mb-1 font-medium">May direct</legend>
        <div className="flex flex-wrap gap-3">
          {others.map((x) => (
            <label key={x.id} className="flex items-center gap-1">
              <input type="checkbox" checked={v.may_direct.includes(x.id)}
                onChange={(e) => set("may_direct", e.target.checked ? [...v.may_direct, x.id] : v.may_direct.filter((y) => y !== x.id))} />
              {x.full_name}
            </label>
          ))}
        </div>
      </fieldset>
      <label className="flex flex-col gap-1 text-sm font-medium">
        Outside projects (one per line)
        <textarea rows={3} value={projects} onChange={(e) => setProjects(e.target.value)} className={`${field} font-normal`} />
      </label>
      <label className="flex flex-col gap-1 text-sm font-medium">
        Weekly capacity (load points; small task 1, medium 3, large 8)
        <input type="number" min={1} max={200} required value={v.capacity_points} onChange={(e) => set("capacity_points", Number(e.target.value))} className={`${field} w-32 font-normal`} />
      </label>
      <label className="flex flex-col gap-1 text-sm font-medium">
        Own KPI targets (optional, one per line, e.g. done_on_time=85; empty uses company targets)
        <textarea rows={2} value={kpis} onChange={(e) => setKpis(e.target.value)} className={`${field} font-normal`} />
      </label>
      <ErrorNote message={error} />
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save profile"}</Button>
        <Button type="button" variant="plain" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

export default function ProfilePage() {
  const me = useMe();
  const founder = me?.role === "founder";
  const [userId, setUserId] = useState<string | null>(null);
  const [p, setP] = useState<Profile | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!me) return;
    const asked = new URLSearchParams(window.location.search).get("user");
    setUserId(founder && asked ? asked : me.id);
  }, [me, founder]);

  const load = useCallback(() => {
    if (!userId) return;
    api.get<Profile>(`/users/${userId}/profile`).then(setP).catch((e: Error) => setError(e.message));
    api.get<Person[]>("/users/directory").then(setPeople).catch(() => null);
  }, [userId]);
  useEffect(load, [load]);

  const names = Object.fromEntries(people.map((x) => [x.id, x.full_name]));
  const own = p?.user_id === me?.id;
  return (
    <>
      <PageTitle sub={founder ? "Job description, skills, authority, schedule and capacity. Imperium uses this to ask the right questions and plan fair workloads." : "Your job description as Bimad recorded it. If anything is wrong or missing, send a correction."}>
        {p ? (own ? "My profile" : `${p.full_name}: profile`) : "Profile"}
      </PageTitle>
      <div className="flex flex-col gap-4">
        <ErrorNote message={error} />
        {saved ? <p className="text-sm text-ok">Profile saved.</p> : null}
        {!p ? <Loading /> : (
          <Card title={p.full_name}>
            {editing ? (
              <Editor p={p} people={people} onCancel={() => setEditing(false)}
                onSaved={(n) => { setP(n); setEditing(false); setSaved(true); }} />
            ) : (
              <>
                <View p={p} names={names} />
                <p className="mt-2 text-xs text-muted">Last changed {new Date(p.updated_at).toLocaleString("en-GB", { timeZone: "Africa/Lagos" })} WAT</p>
                <div className="mt-3 flex flex-wrap gap-2">
                  {founder ? <Button onClick={() => { setSaved(false); setEditing(true); }}>Edit profile</Button> : null}
                  {founder ? <Link href="/people" className="self-center text-sm text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">Back to People</Link> : null}
                  {!founder ? <Link href="/context?kind=profile_update" className="rounded-md bg-brand px-3 py-2 text-sm font-medium text-brand-ink">Suggest a correction</Link> : null}
                  {founder && !own ? <Link href="/context?kind=profile_update" className="self-center text-sm text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">Profile corrections</Link> : null}
                </div>
              </>
            )}
          </Card>
        )}
      </div>
    </>
  );
}
