"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { api, ApiError, type Me } from "@/lib/api";
import { navFor } from "@/lib/nav";
import { NotificationBell } from "./notification-bell";

const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext);

// Mobile-first: bottom bar on phones, sidebar from md up.
export function AppShell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [away, setAway] = useState<{ starts_on: string; ends_on: string; note: string | null } | null>(null);

  useEffect(() => {
    api
      .get<Me>("/auth/me")
      .then((m) => {
        if (m.must_change_password) router.replace("/change-password");
        else setMe(m);
      })
      .catch((e: unknown) => {
        if (e instanceof ApiError && (e.status === 401 || e.code === "account_inactive")) router.replace("/sign-in");
      });
    api
      .get<{ starts_on: string; ends_on: string; note: string | null }[]>("/availability/founder-leave")
      .then((l) => {
        const today = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
        setAway(l.find((x) => x.starts_on <= today) ?? null);
      })
      .catch(() => null);
  }, [router]);

  if (!me) return <p className="p-6 text-sm text-muted">Loading…</p>;

  const items = navFor(me.role, me);
  const link = (href: string) =>
    `rounded-md px-3 py-2 text-sm font-medium ${path.startsWith(href) ? "bg-brand text-brand-ink" : "text-muted hover:bg-line/60"}`;
  async function signOut() {
    await api.session("sign-out");
    router.replace("/sign-in");
  }
  return (
    <MeContext.Provider value={me}>
      <div className="md:flex md:min-h-dvh">
        <aside className="hidden w-56 shrink-0 flex-col border-r border-line bg-surface p-4 md:flex">
          <div className="mb-6 flex items-center justify-between">
            <span className="text-lg font-semibold">Imperium</span>
            <NotificationBell founder={me.role === "founder"} align="left" />
          </div>
          <nav className="flex flex-1 flex-col gap-1">
            {items.map((i) => (
              <Link key={i.href} href={i.href} className={link(i.href)}>
                {i.label}
              </Link>
            ))}
          </nav>
          <div className="border-t border-line pt-3 text-sm">
            <p className="font-medium">{me.full_name}</p>
            <button onClick={signOut} className="text-muted underline">Sign out</button>
          </div>
        </aside>
        <main className="mx-auto w-full max-w-3xl flex-1 p-4 pb-24 md:pb-4">
          <div className="mb-3 flex items-center justify-between md:hidden">
            <span className="font-semibold">Imperium</span>
            <span className="flex items-center gap-3">
              <NotificationBell founder={me.role === "founder"} />
              <button onClick={signOut} className="text-sm text-muted underline">Sign out</button>
            </span>
          </div>
          {away && me.role !== "founder" ? (
            <p className="mb-4 rounded-md bg-warn/10 px-3 py-2 text-sm">
              Bimad is on leave until {new Date(away.ends_on).toLocaleDateString("en-GB", { day: "numeric", month: "long" })}.
              No new Daily Instructions until then: continue with your current tasks and weekly commitments.
            </p>
          ) : null}
          {children}
        </main>
        <nav className="fixed inset-x-0 bottom-0 flex justify-around overflow-x-auto border-t border-line bg-surface p-2 md:hidden">
          {items.map((i) => (
            <Link key={i.href} href={i.href} className={link(i.href)}>
              {i.label}
            </Link>
          ))}
        </nav>
      </div>
    </MeContext.Provider>
  );
}
