"use client";

import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote } from "@/components/form";
import { Badge, Card, PageSkeleton, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { alertsOn, canAlert, isApple, isInstalled, sendTest, switchOff, switchOn, type PushStatus } from "@/lib/phone";

function Steps({ children }: { children: React.ReactNode }) {
  return <ol className="flex list-decimal flex-col gap-2 pl-5 text-sm text-ink marker:font-semibold marker:text-brand">{children}</ol>;
}

export default function PhonePage() {
  const me = useMe();
  const [status, setStatus] = useState<PushStatus | null>(null);
  const [device, setDevice] = useState<{ apple: boolean; installed: boolean; canAlert: boolean; offer: boolean } | null>(null);
  const [on, setOn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const look = useCallback(() => {
    setDevice({ apple: isApple(), installed: isInstalled(), canAlert: canAlert(), offer: !!window.imperiumInstall });
  }, []);
  useEffect(() => {
    look();
    window.addEventListener("imperium.install", look);
    api.get<PushStatus>("/push").then(setStatus).catch((e: Error) => setError(e.message));
    return () => window.removeEventListener("imperium.install", look);
  }, [look]);
  useEffect(() => {
    if (me) void alertsOn(me.id).then(setOn);
  }, [me]);

  async function act(work: () => Promise<string | null>) {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      setNote(await work());
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }

  async function install() {
    const offer = window.imperiumInstall;
    if (!offer) return;
    await offer.prompt();
    if ((await offer.userChoice).outcome === "accepted") window.imperiumInstall = null;
    look();
  }

  if (!me || !device) return <PageSkeleton />;
  const needsInstall = device.apple && !device.installed;

  return (
    <>
      <PageTitle sub="Open Imperium like any other app, and get its alerts even when it is closed.">Phone app</PageTitle>
      <div className="flex flex-col gap-4">
        <Card title="1. Install the app" icon="rocket" action={device.installed ? <Badge tone="ok">Installed</Badge> : null}>
          {device.installed ? (
            <p className="text-sm text-muted">You are using the app now.</p>
          ) : device.apple ? (
            <Steps>
              <li>Open this page in Safari.</li>
              <li>Tap the Share button. If you don&apos;t see it, tap the three dots first.</li>
              <li>Choose &quot;Add to Home Screen&quot;, then Add.</li>
              <li>Open Imperium from your Home Screen and sign in there.</li>
              <li>Come back to this page inside the app (More, then Phone app) and switch alerts on.</li>
            </Steps>
          ) : device.offer ? (
            <Button onClick={install}>Install Imperium</Button>
          ) : (
            <Steps>
              <li>On your phone, open this page in Chrome.</li>
              <li>Tap the menu (three dots), then &quot;Add to Home screen&quot; and Install.</li>
              <li>Open Imperium from your Home screen and sign in.</li>
            </Steps>
          )}
        </Card>

        <Card title="2. Switch alerts on" icon="bell" action={on ? <Badge tone="ok">On for this device</Badge> : null}>
          <div className="flex flex-col items-start gap-3">
            {status && !status.configured ? (
              <p className="text-sm text-muted">Alerts are not set up on Imperium&apos;s server yet. You can install the app already.</p>
            ) : needsInstall ? (
              <p className="text-sm text-muted">On an iPhone or iPad, alerts work only in the installed app. Do step 1 first.</p>
            ) : !device.canAlert ? (
              <p className="text-sm text-muted">This browser cannot show alerts. Use Chrome on Android, or the installed app on an iPhone.</p>
            ) : on ? (
              <div className="flex flex-wrap gap-2">
                <Button
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      const r = await sendTest();
                      if (!r.sent) throw new Error(`The test alert was not accepted${r.error ? ` (${r.error})` : ""}.`);
                      return "Sent. It should appear within a few seconds.";
                    })
                  }
                >
                  Send a test alert
                </Button>
                <Button variant="plain" disabled={busy} onClick={() => act(async () => { await switchOff(me.id); setOn(false); return "Alerts are off for this device."; })}>
                  Switch off
                </Button>
              </div>
            ) : (
              <Button
                disabled={busy || !status?.public_key}
                onClick={() => act(async () => { await switchOn(me.id, status!.public_key!); setOn(true); return "Alerts are on for this device."; })}
              >
                {busy ? "Switching on…" : "Switch alerts on"}
              </Button>
            )}
            {note ? <p role="status" className="text-sm text-ok">{note}</p> : null}
            <ErrorNote message={error} />
          </div>
        </Card>

        <Card title="What you will get" icon="shield">
          <ul className="flex list-disc flex-col gap-2 pl-5 text-sm text-muted">
            <li>Everything that appears under the bell: new tasks, Daily Instructions, reminders, replies and problems that need you.</li>
            <li>An alert says only what kind of news it is, because others may see your screen. Tap it to read the rest.</li>
            <li>{me.role === "founder" ? "Yours arrive at any time. Staff get theirs from 08:00 to 18:00 on their working days." : "They arrive from 08:00 to 18:00 on your working days. Later news waits for the next one."}</li>
            <li>Signing out stops alerts on this device until you sign in again.</li>
          </ul>
        </Card>
      </div>
    </>
  );
}
