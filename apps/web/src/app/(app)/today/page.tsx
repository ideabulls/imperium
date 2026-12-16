"use client";

import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/form";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";

type Item = { id: string; kind: string; hat_name: string | null; prompt: string; answer_type: string; choices: string[] | null; answer: { value: unknown } | null };
type Today = {
  day: string;
  status: "open" | "submitted" | "missed" | "none";
  reason: string | null;
  late: boolean;
  submitted_at: string | null;
  items: Item[];
  pulse: { moved: string | null; blocked: string | null } | null;
  founder_away_until: string | null;
};

const REASON: Record<string, string> = {
  weekend: "No check-in at the weekend.",
  holiday: "Today is a holiday. No check-in.",
  leave: "You are on leave today. Your areas' questions go to your backup.",
  founder: "Check-ins are for staff. Your overview is on Radar.",
};
const LABEL: Record<string, string> = {
  follow_up: "Follow-up", week_start: "Week start", mid_week: "Mid-week", week_close: "Week close", standing: "Every day",
};

function Question({ item, disabled, onSaved }: { item: Item; disabled: boolean; onSaved: () => void }) {
  const [value, setValue] = useState(String(item.answer?.value ?? ""));
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  async function save(next: string = value) {
    if (next === String(item.answer?.value ?? "")) return;
    setState("saving");
    try {
      const answer = item.answer_type === "number" && next !== "" ? Number(next) : next;
      await api.put(`/checkins/today/items/${item.id}`, { answer });
      setState("saved");
      onSaved();
    } catch {
      setState("error");
    }
  }
  const options = item.answer_type === "yes_no" ? ["Yes", "No"] : item.answer_type === "choice" ? item.choices ?? [] : null;
  const field = "rounded-md border border-line bg-surface px-3 py-2 text-sm";
  return (
    <li className="flex flex-col gap-1 py-3">
      <span className="text-xs font-medium uppercase tracking-wide text-muted">{item.hat_name ?? LABEL[item.kind] ?? ""}</span>
      <label className="text-sm font-medium" htmlFor={item.id}>{item.prompt}</label>
      {options ? (
        <div className="flex flex-wrap gap-2">
          {options.map((o) => (
            <button key={o} type="button" disabled={disabled}
              onClick={() => { setValue(o); void save(o); }}
              className={`rounded-md border px-3 py-1.5 text-sm ${value === o ? "border-brand bg-brand text-white" : "border-line bg-surface"}`}>
              {o}
            </button>
          ))}
        </div>
      ) : item.answer_type === "number" || item.answer_type === "money" || item.answer_type === "date" ? (
        <input id={item.id} type={item.answer_type === "date" ? "date" : "number"} value={value} disabled={disabled}
          onChange={(e) => { setValue(e.target.value); setState("idle"); }} onBlur={() => save()} className={field} />
      ) : (
        <textarea id={item.id} rows={2} value={value} disabled={disabled}
          onChange={(e) => { setValue(e.target.value); setState("idle"); }} onBlur={() => save()} className={field} />
      )}
      <span className="h-4 text-xs text-muted">
        {state === "saving" ? "Saving…" : state === "saved" ? "Saved" : state === "error" ? "Not saved. Try again." : ""}
      </span>
    </li>
  );
}

export default function TodayPage() {
  const [t, setT] = useState<Today | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    api.get<Today>("/checkins/today").then(setT).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      setT(await api.post<Today>("/checkins/today/submit"));
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }

  async function savePulse(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    try {
      await api.put("/checkins/pulse", { moved: f.get("moved") || null, blocked: f.get("blocked") || null });
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (!t) return <><PageTitle>Today</PageTitle><ErrorNote message={error} /></>;
  const dayLabel = new Date(t.day + "T12:00:00").toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
  const answered = t.items.filter((i) => i.answer).length;

  return (
    <>
      <PageTitle sub={`${dayLabel} · check-in due 10:30 WAT`}>Today</PageTitle>
      <div className="flex flex-col gap-4">
        <ErrorNote message={error} />
        {t.status === "none" ? (
          <Card title="Check-in"><Empty>{REASON[t.reason ?? ""] ?? "No check-in today."}</Empty></Card>
        ) : (
          <Card title={t.status === "submitted" ? `Submitted${t.late ? " (late)" : ""}` : t.status === "missed" ? "Missed" : `Check-in · ${answered} of ${t.items.length} answered`}>
            {t.status === "submitted" ? (
              <p className="mb-2 text-sm text-ok">
                Thank you. You can still correct an answer today. Your Daily Instructions arrive after Bimad&apos;s review.
              </p>
            ) : null}
            <ul className="divide-y divide-line">
              {t.items.map((i) => <Question key={i.id} item={i} disabled={t.status === "missed"} onSaved={() => null} />)}
            </ul>
            {t.status === "open" ? (
              <Button className="mt-2 w-full" onClick={submit} disabled={busy}>{busy ? "Submitting…" : "Submit check-in"}</Button>
            ) : null}
          </Card>
        )}
        {t.status === "submitted" ? (
          <Card title="End-of-day pulse (optional, from 17:30)">
            <form className="flex flex-col gap-2" onSubmit={savePulse}>
              <label className="text-sm font-medium" htmlFor="moved">What moved today?</label>
              <textarea id="moved" name="moved" rows={2} defaultValue={t.pulse?.moved ?? ""} className="rounded-md border border-line bg-surface px-3 py-2 text-sm" />
              <label className="text-sm font-medium" htmlFor="blocked">What is blocked for tomorrow?</label>
              <textarea id="blocked" name="blocked" rows={2} defaultValue={t.pulse?.blocked ?? ""} className="rounded-md border border-line bg-surface px-3 py-2 text-sm" />
              <Button type="submit" variant="plain">Save pulse</Button>
            </form>
          </Card>
        ) : null}
      </div>
    </>
  );
}
