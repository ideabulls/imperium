"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { AuthFrame, Button, ErrorNote, Field } from "@/components/form";
import { api, routeAfter, type SessionInfo } from "@/lib/api";

// First run only. The API refuses this once a founder account exists.
export default function Setup() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    if (f.get("password") !== f.get("confirm")) return setError("The two passwords do not match");
    setBusy(true);
    setError(null);
    try {
      const s = await api.session<SessionInfo>("setup", {
        full_name: f.get("full_name"),
        email: f.get("email"),
        password: f.get("password"),
      });
      router.push(routeAfter(s));
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <AuthFrame title="Set up Imperium" sub="Create the founder account. This can only be done once.">
      <form className="flex flex-col gap-3" onSubmit={submit}>
        <Field id="full_name" name="full_name" label="Your name" required minLength={2} />
        <Field id="email" name="email" label="Your email" type="email" autoComplete="username" required />
        <Field id="password" name="password" label="Password" type="password" autoComplete="new-password" required minLength={10}
          hint="At least 10 characters, with letters and numbers." />
        <Field id="confirm" name="confirm" label="Password again" type="password" autoComplete="new-password" required />
        <ErrorNote message={error} />
        <Button type="submit" disabled={busy}>{busy ? "Creating…" : "Create founder account"}</Button>
      </form>
    </AuthFrame>
  );
}
