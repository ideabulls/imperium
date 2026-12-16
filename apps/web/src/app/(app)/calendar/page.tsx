"use client";

import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote, Field } from "@/components/form";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";

type Holiday = { id: string; day: string; name: string };
type Leave = { id: string; user_id: string; user_name: string; kind: string; starts_on: string; ends_on: string; half_day: string | null; note: string | null };
type FounderLeave = { id: string; starts_on: string; ends_on: string; note: string | null };
type User = { id: string; full_name: string; role: string };

const KINDS: Record<string, string> = { annual: "Annual", casual: "Casual", sick: "Sick", travel: "Travel", field_day: "Field day" };
const fmt = (d: string) => new Date(d + "T12:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
const span = (a: string, b: string) => (a === b ? fmt(a) : `${fmt(a)} to ${fmt(b)}`);
const select = "rounded-md border border-line bg-surface px-3 py-2";

export default function Calendar() {
  const me = useMe();
  const canManage = !!me && (me.role === "founder" || me.is_coordinator);
  const isFounder = me?.role === "founder";
  const [year, setYear] = useState(new Date().getFullYear() + (new Date().getMonth() === 11 ? 1 : 0));
  const [holidays, setHolidays] = useState<Holiday[]>([]);
  const [leave, setLeave] = useState<Leave[]>([]);
  const [mine, setMine] = useState<FounderLeave[]>([]);
  const [people, setPeople] = useState<User[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.get<Holiday[]>(`/availability/holidays?year=${year}`).then(setHolidays).catch((e: Error) => setError(e.message));
    const today = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
    api.get<Leave[]>(`/availability/leave?from=${today}`).then(setLeave).catch(() => null);
    api.get<FounderLeave[]>("/availability/founder-leave").then(setMine).catch(() => null);
  }, [year]);
  useEffect(load, [load]);
  useEffect(() => {
    if (canManage)
      api.get<User[]>("/users/directory").then((u) => setPeople(u.filter((x) => x.role !== "founder"))).catch(() => null);
  }, [canManage]);

  async function act(fn: () => Promise<unknown>, form?: HTMLFormElement) {
    setError(null);
    try {
      await fn();
      form?.reset();
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <>
      <PageTitle sub="No check-ins, reminders or overdue clocks on holidays or during someone's leave.">Calendar</PageTitle>
      <div className="flex flex-col gap-4">
        <ErrorNote message={error} />

        <Card title={`Holidays ${year}`}>
          <div className="mb-3 flex gap-2 text-sm">
            <Button variant="plain" onClick={() => setYear(year - 1)}>{year - 1}</Button>
            <Button variant="plain" onClick={() => setYear(year + 1)}>{year + 1}</Button>
          </div>
          {holidays.length === 0 ? <Empty>No holidays entered for {year} yet.</Empty> : (
            <ul className="mb-3 divide-y divide-line text-sm">
              {holidays.map((h) => (
                <li key={h.id} className="flex items-center justify-between py-2">
                  <span><span className="text-muted">{fmt(h.day)}</span> · {h.name}</span>
                  {canManage ? <button className="text-xs text-risk underline" onClick={() => act(() => api.del(`/availability/holidays/${h.id}`))}>Remove</button> : null}
                </li>
              ))}
            </ul>
          )}
          {canManage ? (
            <form className="grid gap-2 sm:grid-cols-[10rem_1fr_auto] sm:items-end"
              onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); act(() => api.post("/availability/holidays", { day: f.get("day"), name: f.get("name") }), e.currentTarget); }}>
              <Field id="day" name="day" label="Date" type="date" required />
              <Field id="hname" name="name" label="Holiday" placeholder="e.g. Independence Day" required minLength={2} />
              <Button type="submit">Add</Button>
            </form>
          ) : null}
        </Card>

        <Card title={canManage ? "Staff leave (today onward)" : "My leave"}>
          {leave.length === 0 ? <Empty>No leave entered.</Empty> : (
            <ul className="mb-3 divide-y divide-line text-sm">
              {leave.map((l) => (
                <li key={l.id} className="flex items-center justify-between gap-2 py-2">
                  <span>
                    <span className="font-medium">{l.user_name}</span> · {KINDS[l.kind]}{l.half_day ? ` (${l.half_day})` : ""} · {span(l.starts_on, l.ends_on)}
                    {l.note ? <span className="text-muted"> · {l.note}</span> : null}
                  </span>
                  {canManage ? <button className="text-xs text-risk underline" onClick={() => act(() => api.post(`/availability/leave/${l.id}/cancel`))}>Cancel</button> : null}
                </li>
              ))}
            </ul>
          )}
          {canManage ? (
            <form className="grid gap-2 sm:grid-cols-2"
              onSubmit={(e) => {
                e.preventDefault();
                const f = new FormData(e.currentTarget);
                const start = String(f.get("starts_on"));
                const half = String(f.get("half_day") ?? "");
                act(() => api.post("/availability/leave", {
                  user_id: f.get("user_id"), kind: f.get("kind"), starts_on: start,
                  ends_on: half ? start : f.get("ends_on") || start, half_day: half || null, note: f.get("note") || null,
                }), e.currentTarget);
              }}>
              <label className="flex flex-col gap-1 text-sm font-medium">Person
                <select name="user_id" required className={select}>
                  <option value="">Choose…</option>
                  {people.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-sm font-medium">Type
                <select name="kind" required className={select}>
                  {Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </label>
              <Field id="starts_on" name="starts_on" label="From" type="date" required />
              <Field id="ends_on" name="ends_on" label="To (leave empty for one day)" type="date" />
              <label className="flex flex-col gap-1 text-sm font-medium">Half day?
                <select name="half_day" className={select}>
                  <option value="">No, full day(s)</option>
                  <option value="morning">Morning only</option>
                  <option value="afternoon">Afternoon only</option>
                </select>
              </label>
              <Field id="note" name="note" label="Note (optional)" />
              <Button type="submit" className="sm:col-span-2">Add leave</Button>
            </form>
          ) : null}
        </Card>

        {isFounder ? (
          <Card title="My leave (Bimad)">
            <p className="mb-3 text-sm text-muted">Staff see a banner while you are away. Check-ins and the brief keep running; Daily Instructions pause and decisions wait for your return.</p>
            {mine.length ? (
              <ul className="mb-3 divide-y divide-line text-sm">
                {mine.map((l) => (
                  <li key={l.id} className="flex items-center justify-between py-2">
                    <span>{span(l.starts_on, l.ends_on)}{l.note ? ` · ${l.note}` : ""}</span>
                    <button className="text-xs text-risk underline" onClick={() => act(() => api.post(`/availability/founder-leave/${l.id}/cancel`))}>Cancel</button>
                  </li>
                ))}
              </ul>
            ) : null}
            <form className="grid gap-2 sm:grid-cols-[1fr_1fr_1fr_auto] sm:items-end"
              onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); act(() => api.post("/availability/founder-leave", { starts_on: f.get("fs"), ends_on: f.get("fe"), note: f.get("fn") || null }), e.currentTarget); }}>
              <Field id="fs" name="fs" label="From" type="date" required />
              <Field id="fe" name="fe" label="To" type="date" required />
              <Field id="fn" name="fn" label="Note (optional)" />
              <Button type="submit">Add</Button>
            </form>
          </Card>
        ) : null}
      </div>
    </>
  );
}
