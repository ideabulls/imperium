"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { navFor, type Role } from "@/lib/nav";

// Mobile-first: bottom bar on phones, sidebar from md up.
export function AppShell({ role, children }: { role: Role; children: React.ReactNode }) {
  const path = usePathname();
  const items = navFor(role);
  const link = (href: string) =>
    `rounded-md px-3 py-2 text-sm font-medium ${
      path.startsWith(href) ? "bg-brand text-brand-ink" : "text-muted hover:bg-line/60"
    }`;
  return (
    <div className="md:flex md:min-h-dvh">
      <aside className="hidden w-56 shrink-0 border-r border-line bg-surface p-4 md:block">
        <div className="mb-6 text-lg font-semibold">Imperium</div>
        <nav className="flex flex-col gap-1">
          {items.map((i) => (
            <Link key={i.href} href={i.href} className={link(i.href)}>
              {i.label}
            </Link>
          ))}
        </nav>
      </aside>
      <main className="mx-auto w-full max-w-3xl flex-1 p-4 pb-24 md:pb-4">{children}</main>
      <nav className="fixed inset-x-0 bottom-0 flex justify-around border-t border-line bg-surface p-2 md:hidden">
        {items.map((i) => (
          <Link key={i.href} href={i.href} className={link(i.href)}>
            {i.label}
          </Link>
        ))}
      </nav>
    </div>
  );
}
