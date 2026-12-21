"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { AuthFrame, Button, ErrorNote, Field } from "@/components/form";
import { api, routeAfter, type SessionInfo } from "@/lib/api";

type Enrollment = { factor_id: string; qr_code: string | null; secret: string | null; uri?: string | null };

function TwoFactor() {
  const router = useRouter();
  const existing = useSearchParams().get("factor");
  const [enrol, setEnrol] = useState<Enrollment | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (existing) return;
    api.post<Enrollment>("/auth/mfa/enroll").then(setEnrol).catch((e: Error) => setError(e.message));
  }, [existing]);

  const factorId = existing || enrol?.factor_id;

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const code = String(new FormData(e.currentTarget).get("code") ?? "").replace(/\s/g, "");
    setBusy(true);
    setError(null);
    try {
      const s = await api.session<SessionInfo>("mfa-verify", { factor_id: factorId, code });
      router.push(routeAfter(s));
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <AuthFrame
      title={existing ? "Enter your code" : "Set up two-factor sign-in"}
      sub={existing ? "Open Microsoft Authenticator and enter the 6-digit code for Imperium." : "Your approvals are protected by a code from your phone."}
    >
      {!existing && enrol ? (
        <ol className="mb-4 flex list-decimal flex-col gap-2 pl-5 text-sm">
          <li>Open Microsoft Authenticator, tap +, and choose to scan a QR code.</li>
          <li>Scan this code:</li>
          {enrol.qr_code ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={enrol.qr_code} alt="QR code for your authenticator app" className="my-2 h-48 w-48 self-center rounded bg-white p-2" />
          ) : null}
          {enrol.secret ? (
            <li className="text-sm">
              Can&apos;t scan? In the app choose &quot;Enter code manually&quot;, name it Imperium, and type this key:
              <code className="mt-1 block select-all break-all rounded bg-surface p-2 font-mono text-base tracking-wider">{enrol.secret}</code>
            </li>
          ) : null}
          {enrol.uri ? (
            <li className="text-sm">
              On this phone? <a className="text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand" href={enrol.uri}>Add to authenticator app</a>
            </li>
          ) : null}
          <li>Enter the 6-digit code the app shows.</li>
        </ol>
      ) : null}
      <form className="flex flex-col gap-3" onSubmit={submit}>
        <Field id="code" name="code" label="6-digit code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]{6,7}" required />
        <ErrorNote message={error} />
        <Button type="submit" disabled={busy || !factorId}>{busy ? "Checking…" : "Confirm"}</Button>
      </form>
    </AuthFrame>
  );
}

export default function Page() {
  return (
    <Suspense>
      <TwoFactor />
    </Suspense>
  );
}
