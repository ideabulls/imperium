"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote, Field } from "@/components/form";
import { Card, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";

type User = {
  id: string;
  full_name: string;
  email: string;
  role: string;
  status: string;
  is_coordinator: boolean;
  is_knowledge_curator: boolean;
  is_backup_approver: boolean;
  must_change_password: boolean;
  two_factor_enabled: boolean;
  last_active_at: string | null;
};
type TempPassword = { user: User; temporary_password: string };

const FLAGS: { key: "is_coordinator" | "is_knowledge_curator" | "is_backup_approver"; label: string }[] = [
  { key: "is_coordinator", label: "Coordinator" },
  { key: "is_knowledge_curator", label: "Knowledge curator" },
  { key: "is_backup_approver", label: "Backup approver" },
];

function OneTime({ shown, onDone }: { shown: TempPassword; onDone: () => void }) {
  return (
    <div className="rounded-xl border-2 border-warn bg-warn/10 p-4">
      <p className="text-sm font-semibold">Temporary password for {shown.user.full_name}</p>
      <p className="my-2 select-all rounded bg-surface p-2 text-center font-mono text-xl tracking-wider">{shown.temporary_password}</p>
      <p className="text-xs text-muted">
        Share it with {shown.user.full_name.split(" ")[0]} in person or by phone. It is shown only now and is never emailed.
        They sign in at this site with {shown.user.email} and choose their own password.
      </p>
      <Button className="mt-3" variant="plain" onClick={onDone}>I have shared it</Button>
    </div>
  );
}

export default function People() {
  const [users, setUsers] = useState<User[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<TempPassword | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api.get<User[]>("/users").then(setUsers).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  async function act(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function create(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    setBusy(true);
    await act(async () => {
      const r = await api.post<TempPassword>("/users", {
        full_name: f.get("full_name"),
        email: f.get("email"),
        is_coordinator: f.get("is_coordinator") === "on",
        is_knowledge_curator: f.get("is_knowledge_curator") === "on",
      });
      setShown(r);
      form.reset();
    });
    setBusy(false);
  }

  return (
    <>
      <PageTitle sub="Create staff accounts, edit their job profiles, reset passwords and set special roles">People</PageTitle>
      <div className="flex flex-col gap-4">
        {shown ? <OneTime shown={shown} onDone={() => setShown(null)} /> : null}
        <ErrorNote message={error} />
        <Card title="Add a person">
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={create}>
            <Field id="full_name" name="full_name" label="Full name" required minLength={2} />
            <Field id="email" name="email" label="Work email" type="email" required />
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="is_coordinator" /> Coordinator (Queen)</label>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="is_knowledge_curator" /> Knowledge curator (Joy)</label>
            <Button type="submit" disabled={busy} className="sm:col-span-2">{busy ? "Creating…" : "Create account"}</Button>
          </form>
        </Card>
        <Card title={`Accounts (${users.length})`}>
          <ul className="divide-y divide-line">
            {users.map((u) => (
              <li key={u.id} className="flex flex-col gap-2 py-3">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <div>
                    <p className="font-medium">
                      {u.full_name} {u.role === "founder" ? <span className="text-xs text-brand">Founder</span> : null}
                      {u.status !== "active" ? <span className="ml-1 text-xs text-risk">Deactivated</span> : null}
                    </p>
                    <p className="text-xs text-muted">
                      {u.email}
                      {u.must_change_password ? " · waiting for first sign-in" : ""}
                      {u.last_active_at ? ` · last signed in ${new Date(u.last_active_at).toLocaleString("en-GB", { timeZone: "Africa/Lagos" })} WAT` : ""}
                    </p>
                  </div>
                  {u.role !== "founder" ? (
                    <div className="flex flex-wrap gap-2">
                      <Link href={`/profile?user=${u.id}`} className="rounded-md border border-line bg-surface px-3 py-2 text-sm font-medium">Profile</Link>
                      <Button variant="plain" onClick={() => act(async () => setShown(await api.post<TempPassword>(`/users/${u.id}/reset-password`)))}>
                        Reset password
                      </Button>
                      {u.status === "active" ? (
                        <Button variant="danger" onClick={() => act(() => api.post(`/users/${u.id}/deactivate`))}>Deactivate</Button>
                      ) : (
                        <Button variant="plain" onClick={() => act(() => api.post(`/users/${u.id}/reactivate`))}>Reactivate</Button>
                      )}
                    </div>
                  ) : null}
                </div>
                {u.role !== "founder" ? (
                  <div className="flex flex-wrap gap-4 text-sm">
                    {FLAGS.map((fl) => (
                      <label key={fl.key} className="flex items-center gap-1">
                        <input type="checkbox" checked={u[fl.key]}
                          onChange={(e) => act(() => api.patch(`/users/${u.id}`, { [fl.key]: e.target.checked }))} />
                        {fl.label}
                      </label>
                    ))}
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}
