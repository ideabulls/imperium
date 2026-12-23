"use client";

import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/form";
import { Badge, Card, type BadgeTone } from "@/components/ui";
import { api } from "@/lib/api";

type Email = {
  id: string; category: string; to_address: string; subject: string; status: string;
  last_error: string | null; created_at: string; sent_at: string | null; attempts: number;
};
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
};

const STATE: Record<Status["state"], [BadgeTone, string]> = {
  not_configured: ["neutral", "Not set up"],
  not_connected: ["neutral", "Not connected"],
  connected: ["ok", "Connected"],
  reconnect: ["warn", "Connect again"],
};
const SENT: Record<string, [BadgeTone, string]> = {
  waiting: ["neutral", "Waiting"],
  sending: ["neutral", "Sending"],
  sent: ["ok", "Sent"],
  unconfirmed: ["warn", "Not confirmed"],
  failed: ["risk", "Failed"],
  skipped: ["neutral", "Skipped"],
};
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

export function EmailSettings() {
  const [s, setS] = useState<Status | null>(null);
  const [region, setRegion] = useState("us");
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    () => api.get<Status>("/email/status").then(setS).catch((e: Error) => setError(e.message)),
    [],
  );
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
  const test = () =>
    run(async () => {
      const m = await api.post<Email>("/email/test");
      if (m.status === "sent") setNote(`Zoho accepted the test email to ${m.to_address}. Check your inbox and your spam folder.`);
      else if (m.status === "unconfirmed") setError("Zoho did not confirm the test email. Check your inbox before you send another.");
      else setError(`The test email was not sent. ${m.last_error ?? ""}`);
    });
  const disconnect = () =>
    run(async () => {
      const { revoked } = await api.post<{ revoked: boolean }>("/email/disconnect");
      setNote(revoked ? "Zoho is disconnected." : "Zoho is disconnected here, but Zoho did not confirm it. Also remove Imperium under Connected Apps in your Zoho account.");
    });

  const [tone, label] = s ? STATE[s.state] : (["neutral", "Loading"] as [BadgeTone, string]);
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
                {s.region ? <> through Zoho, {s.region}</> : null}. Automatic emails are off; only a test email to you can be sent.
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
                  {s.state === "connected" ? <Button disabled={busy} onClick={test}>{busy ? "Working…" : "Send test email"}</Button> : null}
                  <Button disabled={busy} variant="danger" onClick={disconnect}>Disconnect</Button>
                  <span className="text-xs text-muted">The test goes to {s.test_goes_to}.</span>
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
                        <Badge tone={t}>{l}</Badge>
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
