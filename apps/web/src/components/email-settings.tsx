"use client";

import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/form";
import { Badge, Card, type BadgeTone } from "@/components/ui";
import { api } from "@/lib/api";

type Email = {
  id: string; category: string; to_address: string; subject: string; status: string;
  last_error: string | null; created_at: string; sent_at: string | null; attempts: number;
};
type Switch = { key: string; is_on: boolean; on_since: string | null; only_user_id: string | null };
type Person = { id: string; full_name: string; role: string };
type Status = {
  state: "not_configured" | "not_connected" | "connected" | "reconnect";
  missing: string[];
  mailbox: string;
  region: string | null;
  connected_at: string | null;
  last_error: string | null;
  test_goes_to: string;
  regions: { key: string; label: string }[];
  recent: Email[];
  switches: Switch[];
};

const STATE: Record<Status["state"], [BadgeTone, string]> = {
  not_configured: ["neutral", "Not set up"],
  not_connected: ["neutral", "Not connected"],
  connected: ["ok", "Connected"],
  reconnect: ["warn", "Connect again"],
};
const SENT: Record<string, [BadgeTone, string]> = {
  waiting: ["neutral", "Waiting"],
  held: ["neutral", "Claude is drafting"],
  sending: ["neutral", "Sending"],
  sent: ["ok", "Sent"],
  unconfirmed: ["warn", "Not confirmed"],
  failed: ["risk", "Failed"],
  skipped: ["neutral", "Skipped"],
};
const KINDS: [string, string, string][] = [
  ["daily_instructions", "Daily Instructions", "When you release a sheet, or add to a released one"],
  ["special_instructions", "Special instructions", "When you send one, or approve Claude's draft in the Queue"],
  ["new_tasks", "New tasks", "When a task is assigned to someone"],
  ["task_reminders", "Task reminders", "The working day before the due date, and when a task is not acknowledged or stays blocked"],
  ["overdue_tasks", "Overdue tasks", "Once when a task passes its due date, with a link to explain the delay"],
  ["escalations", "Escalations", "To the coordinator, and to you from level 2"],
  ["missed_checkins", "Missed check-ins", "At 10:30 when a check-in is not in, and when check-ins or Daily Logs keep being missed"],
  ["chairman_brief", "Chairman Brief", "To you, once, when the day's brief is ready after 10:30"],
  ["weekly_report", "Weekly report", "To you, once, on Friday after 19:00"],
  ["weekly_ideas", "Weekly ideas", "Asks staff for 1 or 2 ideas on Wednesday at 14:00, with one reminder on Friday"],
];
// What Zoho's sign-in came back with.
const RESULT: Record<string, string> = {
  expired: "That Zoho sign-in was too old or already used. Press Connect Zoho again.",
  declined: "Zoho was not given permission, so nothing was connected.",
  region: "Zoho answered from a region Imperium doesn't know, so nothing was connected.",
  wrong_mailbox: "That was a different mailbox. Sign out of Zoho, then connect again and sign in as the Imperium mailbox.",
  failed: "Zoho could not be connected.",
};

const when = (s: string) =>
  new Date(s).toLocaleString("en-GB", { timeZone: "Africa/Lagos", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function Toggle({ label, hint, on, disabled, onChange }: { label: string; hint: string; on: boolean; disabled: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex w-full min-w-0 cursor-pointer items-start gap-3 sm:w-auto">
      <input type="checkbox" role="switch" checked={on} disabled={disabled} onChange={(e) => onChange(e.target.checked)} className="mt-0.5 h-5 w-5 shrink-0 accent-brand" />
      <span>
        <span className="block font-medium text-ink">{label}: {on ? "on" : "off"}</span>
        <span className="block text-xs text-muted">{hint}</span>
      </span>
    </label>
  );
}

export function EmailSettings() {
  const [s, setS] = useState<Status | null>(null);
  const [region, setRegion] = useState("us");
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [people, setPeople] = useState<Person[]>([]);

  const load = useCallback(
    () => api.get<Status>("/email/status").then(setS).catch((e: Error) => setError(e.message)),
    [],
  );
  useEffect(() => {
    api.get<Person[]>("/users/directory").then(setPeople).catch(() => null);
  }, []);
  useEffect(() => {
    void load();
    const result = new URLSearchParams(window.location.search).get("email");
    if (!result) return;
    if (result === "connected") setNote("Zoho is connected. Now send yourself a test email.");
    else setError(RESULT[result] ?? RESULT.failed);
    window.history.replaceState(null, "", "/settings");
    document.getElementById("email")?.scrollIntoView({ block: "start" });
  }, [load]);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      await work();
    } catch (e) {
      setError((e as Error).message);
    }
    await load();
    setBusy(false);
  }
  const connect = () =>
    run(async () => {
      const { url } = await api.post<{ url: string }>("/email/connect", { region });
      window.location.assign(url);
    });
  const test = (sample: string | null = null) =>
    run(async () => {
      const m = await api.post<Email>("/email/test", { sample });
      if (m.status === "sent") setNote(`Zoho accepted the test email to ${m.to_address}. Check your inbox and your spam folder.`);
      else if (m.status === "unconfirmed") setError("Zoho did not confirm the test email. Check your inbox before you send another.");
      else setError(`The test email was not sent. ${m.last_error ?? ""}`);
    });
  const flip = (key: string, is_on: boolean, only_user_id: string | null = null) =>
    run(async () => {
      await api.put(`/email/switches/${key}`, { is_on, only_user_id });
    });
  const resend = (m: Email) =>
    run(async () => {
      const r = await api.post<Email>(`/email/messages/${m.id}/resend`);
      if (r.status === "sent") setNote(`Sent to ${r.to_address}.`);
      else setError(`Not sent. ${r.last_error ?? ""}`);
    });
  const disconnect = () =>
    run(async () => {
      const { revoked } = await api.post<{ revoked: boolean }>("/email/disconnect");
      setNote(revoked ? "Zoho is disconnected." : "Zoho is disconnected here, but Zoho did not confirm it. Also remove Imperium under Connected Apps in your Zoho account.");
    });

  const [tone, label] = s ? STATE[s.state] : (["neutral", "Loading"] as [BadgeTone, string]);
  const auto = s?.switches.find((x) => x.key === "automatic");
  const linked = s?.state === "connected" || s?.state === "reconnect";
  return (
    <div id="email" className="scroll-mt-20">
      <Card title="Email" action={<Badge tone={tone}>{label}</Badge>}>
        <div className="flex flex-col gap-3 text-sm">
          <ErrorNote message={error} />
          {note ? <p role="status" className="text-ok">{note}</p> : null}
          {s ? (
            <>
              <p className="text-muted">
                Imperium sends from <span className="font-medium text-ink">{s.mailbox}</span>
                {s.region ? <> through Zoho, {s.region}</> : null}. {auto?.is_on ? "Automatic emails are on." : "Automatic emails are off, so staff receive nothing."}
              </p>
              {s.last_error && s.state !== "connected" ? <p className="text-risk">{s.last_error}</p> : null}
              {s.state === "not_configured" ? <p>Add these in Render first: {s.missing.join(", ")}.</p> : null}
              {s.state === "not_connected" || s.state === "reconnect" ? (
                <div className="flex flex-wrap items-end gap-3">
                  <label className="flex flex-col gap-1">
                    <span className="text-xs text-muted">Zoho region, as in your Zoho Mail address</span>
                    <select className="min-h-10 rounded-md border border-line px-2 py-1" value={region} onChange={(e) => setRegion(e.target.value)}>
                      {s.regions.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
                    </select>
                  </label>
                  <Button disabled={busy} onClick={connect}>Connect Zoho</Button>
                </div>
              ) : null}
              {linked ? (
                <div className="flex flex-wrap items-center gap-3">
                  {s.state === "connected" ? <Button disabled={busy} onClick={() => test()}>{busy ? "Working…" : "Send test email"}</Button> : null}
                  <Button disabled={busy} variant="danger" onClick={disconnect}>Disconnect</Button>
                  <span className="text-xs text-muted">The test goes to {s.test_goes_to}.</span>
                </div>
              ) : null}
              {linked && auto ? (
                <div className="flex flex-col gap-3 border-t border-line pt-3">
                  <Toggle label="Automatic emails" hint="The main switch, planned for after 15 January 2027. Nothing from before you turn it on is emailed." on={auto.is_on} disabled={busy} onChange={(v) => flip("automatic", v, auto.only_user_id)} />
                  <label className="flex flex-wrap items-center gap-2">
                    <span>Send to</span>
                    <select className="min-h-10 rounded-md border border-line px-2 py-1" disabled={busy} value={auto.only_user_id ?? ""} onChange={(e) => flip("automatic", auto.is_on, e.target.value || null)}>
                      <option value="">Everyone</option>
                      {people.map((p) => <option key={p.id} value={p.id}>Only {p.role === "founder" ? "me" : p.full_name} (trial)</option>)}
                    </select>
                  </label>
                  {KINDS.map(([key, name, hint]) => (
                    <div key={key} className="flex flex-wrap items-center justify-between gap-2">
                      <Toggle label={name} hint={hint} on={!!s.switches.find((x) => x.key === key)?.is_on} disabled={busy} onChange={(v) => flip(key, v)} />
                      {s.state === "connected" ? <Button variant="plain" disabled={busy} onClick={() => test(key)}>Send me a sample</Button> : null}
                    </div>
                  ))}
                  <p className="text-xs text-muted">These use fixed wording, without Claude. When the same task is late again, or a problem reaches level 3, Claude drafts a message instead and it waits in your Queue (this needs Special instructions on).</p>
                  <p className="text-xs text-muted">Staff are emailed from 08:00 to 18:00 on their working days. Anything later waits for the next one.</p>
                </div>
              ) : null}
              {s.recent.length ? (
                <ul className="divide-y divide-line border-t border-line">
                  {s.recent.map((m) => {
                    const [t, l] = SENT[m.status] ?? ["neutral", m.status];
                    return (
                      <li key={m.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-2">
                        <span className="min-w-0">
                          <span className="block break-words">{m.subject}</span>
                          <span className="block text-xs text-muted">To {m.to_address}, {when(m.created_at)}{m.last_error ? `. ${m.last_error}` : ""}</span>
                        </span>
                        <span className="flex items-center gap-2">
                          {m.category !== "test" && (m.status === "failed" || m.status === "unconfirmed") ? <Button variant="plain" disabled={busy} onClick={() => resend(m)}>Send again</Button> : null}
                          <Badge tone={t}>{l}</Badge>
                        </span>
                      </li>
                    );
                  })}
                </ul>
              ) : null}
            </>
          ) : null}
        </div>
      </Card>
    </div>
  );
}
