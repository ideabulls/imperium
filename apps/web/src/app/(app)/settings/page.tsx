"use client";

import { useEffect, useState } from "react";
import { EmailSettings } from "@/components/email-settings";
import { Button, ErrorNote } from "@/components/form";
import { RecordAccess } from "@/components/record-access";
import { Card, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";

type Settings = {
  escalation_thresholds: Record<string, number[]>;
  kpi_targets: Record<string, number>;
  current_phase: number;
  ai_model: string;
  ai_effort: string;
  brief_reruns_per_day: number;
  corrections_from: string;
  _options: { ai_model: string[]; ai_effort: string[]; kpi_labels: Record<string, string> };
};

const RULES: Record<string, string> = {
  task_overdue: "Task overdue (working days late)",
  task_ack_late: "Task not acknowledged (working days)",
  task_blocked: "Task blocked (working days)",
  checkin_missed: "Missed check-ins in the last 5 working days",
};
const PHASES = ["", "1 · Learning", "2 · Recommendation", "3 · Task suggestion", "4 · Operational coordination", "5 · Executive intelligence"];
const field = "w-16 rounded-md border border-line px-2 py-1 text-sm tabular-nums";

export default function SettingsPage() {
  const [s, setS] = useState<Settings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  useEffect(() => {
    api.get<Settings>("/settings").then(setS).catch((e: Error) => setError(e.message));
  }, []);
  async function save(key: string, value: unknown, extra: Record<string, unknown> = {}) {
    setError(null);
    setSaved(null);
    try {
      await api.put(`/settings/${key}`, { value, ...extra });
      setSaved("Saved.");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  if (!s) return <ErrorNote message={error} />;
  return (
    <>
      <PageTitle sub="Changes take effect at the next run. Every change is in the audit log.">Settings</PageTitle>
      <div className="flex flex-col gap-4">
        <ErrorNote message={error} />
        {saved ? <p className="text-sm text-ok">{saved}</p> : null}
        <Card title="Escalation ladder">
          <p className="mb-3 text-xs text-muted">Each problem starts at L0 (the person is reminded) and climbs to L1 (coordinator), L2 (you) and L3 (top of your brief) when it reaches these numbers.</p>
          <div className="flex flex-col gap-2">
            {Object.entries(RULES).map(([k, label]) => (
              <div key={k} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <span>{label}</span>
                <span className="flex gap-1">
                  {[0, 1, 2].map((i) => (
                    <label key={i} className="flex items-center gap-1 text-xs text-muted">L{i + 1}
                      <input type="number" min={0} max={30} className={field} value={s.escalation_thresholds[k]?.[i] ?? 0}
                        onChange={(e) => setS({ ...s, escalation_thresholds: { ...s.escalation_thresholds, [k]: (s.escalation_thresholds[k] ?? [0, 0, 0]).map((x, j) => (j === i ? Number(e.target.value) : x)) } })} />
                    </label>
                  ))}
                </span>
              </div>
            ))}
          </div>
          <Button className="mt-3" variant="plain" onClick={() => save("escalation_thresholds", s.escalation_thresholds)}>Save ladder</Button>
        </Card>
        <Card title="Scorecard targets (%)">
          <div className="flex flex-col gap-2">
            {Object.entries(s._options.kpi_labels).map(([k, label]) => (
              <label key={k} className="flex items-center justify-between gap-2 text-sm">{label}
                <input type="number" min={0} max={100} className={field} value={s.kpi_targets[k] ?? 0}
                  onChange={(e) => setS({ ...s, kpi_targets: { ...s.kpi_targets, [k]: Number(e.target.value) } })} />
              </label>
            ))}
          </div>
          <Button className="mt-3" variant="plain" onClick={() => save("kpi_targets", s.kpi_targets)}>Save targets</Button>
        </Card>
        <Card title="Imperium's AI">
          <div className="flex flex-col gap-3 text-sm">
            <label className="flex items-center justify-between gap-2">Model
              <select className="rounded-md border border-line px-2 py-1" value={s.ai_model} onChange={(e) => { setS({ ...s, ai_model: e.target.value }); void save("ai_model", e.target.value); }}>
                {s._options.ai_model.map((m) => <option key={m}>{m}</option>)}
              </select>
            </label>
            <label className="flex items-center justify-between gap-2">Thinking effort
              <select className="rounded-md border border-line px-2 py-1" value={s.ai_effort} onChange={(e) => { setS({ ...s, ai_effort: e.target.value }); void save("ai_effort", e.target.value); }}>
                {s._options.ai_effort.map((m) => <option key={m}>{m}</option>)}
              </select>
            </label>
            <label className="flex items-center justify-between gap-2">Brief re-runs allowed per day
              <input type="number" min={0} max={10} className={field} value={s.brief_reruns_per_day}
                onChange={(e) => setS({ ...s, brief_reruns_per_day: Number(e.target.value) })} onBlur={() => save("brief_reruns_per_day", s.brief_reruns_per_day)} />
            </label>
            <label className="flex items-center justify-between gap-2">Learn from your corrections from
              <input type="date" required className="rounded-md border border-line px-2 py-1" value={s.corrections_from}
                onChange={(e) => setS({ ...s, corrections_from: e.target.value })} onBlur={(e) => { if (e.target.value) void save("corrections_from", e.target.value); }} />
            </label>
            <p className="text-xs text-muted">From this day the daily brief reads your past corrections, approved knowledge and decisions, and strategy reviews read your corrections. It starts after the 30-day baseline so you can compare before and after.</p>
          </div>
        </Card>
        <Card title={`Phase · now ${PHASES[s.current_phase]}`}>
          <form className="flex flex-col gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); void save("current_phase", Number(f.get("phase")), { reason }); }}>
            <select aria-label="Phase" name="phase" defaultValue={s.current_phase} className="rounded-md border border-line px-2 py-1">
              {[1, 2, 3, 4, 5].map((p) => <option key={p} value={p}>{PHASES[p]}</option>)}
            </select>
            <input aria-label="Why change the phase?" required value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why change the phase?" className="rounded-md border border-line px-3 py-2" />
            <Button type="submit" variant="plain">Change phase</Button>
          </form>
        </Card>
        <RecordAccess />
        <EmailSettings />
      </div>
    </>
  );
}
