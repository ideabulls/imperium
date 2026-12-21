"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AuthFrame, Button, ErrorNote, Field } from "@/components/form";
import { api, routeAfter, type SessionInfo } from "@/lib/api";

export default function SignIn() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [needsSetup, setNeedsSetup] = useState(false);

  useEffect(() => {
    api.get<{ needs_setup: boolean }>("/auth/setup").then((r) => setNeedsSetup(r.needs_setup)).catch(() => null);
  }, []);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const s = await api.session<SessionInfo>("sign-in", { email: f.get("email"), password: f.get("password") });
      router.push(routeAfter(s));
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <AuthFrame title="Sign in" sub="Afroshine's management rhythm, every working day.">
      {needsSetup ? (
        <p className="mb-4 rounded-md bg-brand/10 px-3 py-2 text-sm">
          Imperium is not set up yet. <Link className="font-medium text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand" href="/setup">Create the founder account</Link>
        </p>
      ) : null}
      <form className="flex flex-col gap-3" onSubmit={submit}>
        <Field id="email" name="email" label="Work email" type="email" autoComplete="username" required />
        <Field id="password" name="password" label="Password" type="password" autoComplete="current-password" required />
        <ErrorNote message={error} />
        <Button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</Button>
      </form>
      <p className="mt-6 text-xs text-muted">Forgot your password? Ask Bimad to reset it.</p>
    </AuthFrame>
  );
}
