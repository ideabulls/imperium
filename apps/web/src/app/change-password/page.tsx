"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { AuthFrame, Button, ErrorNote, Field } from "@/components/form";
import { api, homeFor, nextPage, type Me } from "@/lib/api";

export default function ChangePassword() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    if (f.get("new_password") !== f.get("confirm")) return setError("The two new passwords do not match");
    setBusy(true);
    setError(null);
    try {
      await api.post("/auth/password", { current_password: f.get("current_password"), new_password: f.get("new_password") });
      const me = await api.get<Me>("/auth/me");
      router.push(nextPage() ?? homeFor(me));
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <AuthFrame title="Choose your password" sub="Replace the temporary password Bimad gave you.">
      <form className="flex flex-col gap-3" onSubmit={submit}>
        <Field id="current_password" name="current_password" label="Current or temporary password" type="password" autoComplete="current-password" required />
        <Field id="new_password" name="new_password" label="New password" type="password" autoComplete="new-password" required minLength={10}
          hint="At least 10 characters, with letters and numbers." />
        <Field id="confirm" name="confirm" label="New password again" type="password" autoComplete="new-password" required />
        <ErrorNote message={error} />
        <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save password"}</Button>
      </form>
    </AuthFrame>
  );
}
