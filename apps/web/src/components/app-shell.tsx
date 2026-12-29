"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { withNext, api, ApiError, type Me } from "@/lib/api";
import { groupsFor, navFor, PHONE_LABEL, PHONE_TABS, type NavItem } from "@/lib/nav";
import { pauseAlerts, refreshAlerts, startWorker } from "@/lib/phone";
import { envLabel, isProduction } from "./env-banner";
import { Icon, ImperiumMark } from "./icons";
import { NotificationBell } from "./notification-bell";
import { PhonePrompt } from "./phone-prompt";
import { ThemeSwitch } from "./theme";
import { PageSkeleton } from "./ui";

const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext);

type Badge = { count?: number; dot?: boolean; tone: "risk" | "brand" | "ai" };
type Badges = Record<string, Badge>;

const COMPACT_KEY = "imperium.nav.compact";
const CLOSED_KEY = "imperium.nav.closed";

function initials(name: string) {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join("");
}

// Executive screens that use the full desktop width.
const WIDE = ["/radar", "/brief"];

const isActive = (path: string, href: string) => path === href || path.startsWith(`${href}/`);

/*
  Navigation counts. They come only from calls these roles already make
  elsewhere in the app (all read-only): /radar for the founder, today's
  check-in and instruction sheet for staff.
*/
function useBadges(me: Me | null, path: string): Badges {
  const [badges, setBadges] = useState<Badges>({});
  useEffect(() => {
    if (!me) return;
    let live = true;
    if (me.role === "founder") {
      api
        .get<{ queue_pending: number; escalations: Record<string, number>; tasks: { overdue: number }; brief_status: string | null }>("/radar")
        .then((r) => {
          if (!live) return;
          const high = (r.escalations.L2 ?? 0) + (r.escalations.L3 ?? 0);
          setBadges({
            "/queue": { count: r.queue_pending, tone: "brand" },
            "/escalations": { count: high, tone: "risk" },
            "/tasks": { count: r.tasks.overdue, tone: "risk" },
            "/brief": { dot: r.brief_status === "ready", tone: "ai" },
          });
        })
        .catch(() => null);
    } else {
      Promise.all([
        api.get<{ status: string }>("/checkins/today").catch(() => null),
        api.get<{ sheet: { read_at: string | null } | null }>("/instructions/today").catch(() => null),
      ]).then(([c, s]) => {
        if (!live) return;
        setBadges({
          "/today": { dot: c?.status === "open", tone: "brand" },
          "/instructions": { dot: !!s?.sheet && !s.sheet.read_at, tone: "brand" },
        });
      });
    }
    return () => {
      live = false;
    };
  }, [me, path]);
  return badges;
}

function CountBadge({ b, compact, ring = "ring-navy" }: { b?: Badge; compact?: boolean; ring?: string }) {
  if (!b) return null;
  const color = b.tone === "risk" ? "bg-risk-fill" : b.tone === "ai" ? "bg-imperium" : "bg-brand";
  if (b.count) {
    return (
      <span
        key={b.count}
        className={`animate-pop rounded-full px-1.5 text-[11px] font-semibold leading-[18px] text-white tabular-nums ${color} ${
          compact ? `absolute -right-2.5 -top-2 min-w-[18px] text-center ring-2 ${ring}` : "ml-auto min-w-[20px] text-center"
        }`}
      >
        {b.count > 99 ? "99+" : b.count}
      </span>
    );
  }
  if (b.dot) {
    return <span className={`animate-pop h-2 w-2 rounded-full ${color} ${compact ? `absolute -right-1 -top-0.5 ring-2 ${ring}` : "ml-auto"}`} aria-label="new" />;
  }
  return null;
}

const here = () => window.location.pathname + window.location.search + window.location.hash;

export function AppShell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [away, setAway] = useState<{ starts_on: string; ends_on: string; note: string | null } | null>(null);
  const [compact, setCompact] = useState(false);
  const [closed, setClosed] = useState<string[]>([]);
  const [moreOpen, setMoreOpen] = useState(false);
  const badges = useBadges(me, path);

  useEffect(() => {
    api
      .get<Me>("/auth/me")
      .then((m) => {
        if (m.must_change_password) router.replace(withNext("/change-password", here()));
        else setMe(m);
      })
      .catch((e: unknown) => {
        if (e instanceof ApiError && (e.status === 401 || e.code === "account_inactive")) router.replace(withNext("/sign-in", here()));
      });
    api
      .get<{ starts_on: string; ends_on: string; note: string | null }[]>("/availability/founder-leave")
      .then((l) => {
        const today = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
        setAway(l.find((x) => x.starts_on <= today) ?? null);
      })
      .catch(() => null);
  }, [router]);

  const userId = me?.id;
  useEffect(() => {
    startWorker();
    if (userId) refreshAlerts(userId).catch(() => null);
  }, [userId]);

  // The phone app is resumed the next morning rather than reopened: if the
  // working-day session has ended by then, ask to sign in at once.
  useEffect(() => {
    const onShow = () => {
      if (document.visibilityState !== "visible") return;
      api.get<Me>("/auth/me").catch((e: unknown) => {
        if (e instanceof ApiError && e.status === 401) router.replace(withNext("/sign-in", here()));
      });
    };
    document.addEventListener("visibilitychange", onShow);
    return () => document.removeEventListener("visibilitychange", onShow);
  }, [router]);

  // Layout preferences are kept on this device. Tablets start in compact mode.
  useEffect(() => {
    const saved = localStorage.getItem(COMPACT_KEY);
    setCompact(saved === null ? window.innerWidth < 1280 : saved === "1");
    try {
      setClosed(JSON.parse(localStorage.getItem(CLOSED_KEY) ?? "[]") as string[]);
    } catch {
      setClosed([]);
    }
  }, []);
  useEffect(() => setMoreOpen(false), [path]);
  useEffect(() => {
    if (!moreOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMoreOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [moreOpen]);

  const toggleCompact = useCallback(() => {
    setCompact((c) => {
      localStorage.setItem(COMPACT_KEY, c ? "0" : "1");
      return !c;
    });
  }, []);
  const toggleGroup = useCallback((key: string) => {
    setClosed((list) => {
      const next = list.includes(key) ? list.filter((k) => k !== key) : [...list, key];
      localStorage.setItem(CLOSED_KEY, JSON.stringify(next));
      return next;
    });
  }, []);

  if (!me) {
    return (
      <div className="mx-auto w-full max-w-4xl p-4 md:p-8">
        <PageSkeleton />
      </div>
    );
  }

  const items = navFor(me.role, me);
  const groups = groupsFor(items);
  const accountItems = items.filter((i) => i.accountMenu);
  const founder = me.role === "founder";
  const tabs = PHONE_TABS[founder ? "founder" : "staff"]
    .map((h) => items.find((i) => i.href === h))
    .filter((i): i is NavItem => !!i);

  async function signOut() {
    await pauseAlerts();
    await api.session("sign-out");
    router.replace("/sign-in");
  }

  return (
    <MeContext.Provider value={me}>
      <div className="md:flex md:min-h-dvh">
        {/* Desktop and tablet sidebar */}
        <a href="#main" className="sr-only z-[70] rounded-lg bg-brand px-4 py-2 text-sm font-semibold text-brand-ink focus:not-sr-only focus:fixed focus:left-3 focus:top-8 focus:px-4 focus:py-2 focus:shadow-pop">
          Skip to content
        </a>
        <aside
          className={`bg-executive sticky z-40 hidden ${isProduction ? "top-0 h-dvh" : "top-6 h-[calc(100dvh-24px)]"} border-r border-white/5 shrink-0 flex-col text-white transition-[width] duration-200 ease-out md:flex ${
            compact ? "w-[76px]" : "w-64"
          }`}
        >
          <div className={`flex items-center gap-3 pb-4 pt-5 ${compact ? "flex-col px-2" : "px-5"}`}>
            <ImperiumMark size={34} />
            {!compact ? (
              <div className="min-w-0 flex-1">
                <p className="font-display text-[15px] font-bold tracking-[0.14em]">IMPERIUM</p>
                <p className="text-[11px] text-white/55">Command centre</p>
              </div>
            ) : null}
            <NotificationBell founder={founder} align="left" tone="dark" />
          </div>
          {!isProduction ? (
            <div className={`mb-2 ${compact ? "px-2" : "px-5"}`}>
              <span
                title={`${envLabel}: test data only`}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-md bg-warn-fill/15 px-2 py-1 text-[10px] font-bold tracking-[0.12em] text-amber-300 ring-1 ring-inset ring-amber-300/30"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-amber-300" aria-hidden="true" />
                {compact ? envLabel.slice(0, 4) : `${envLabel} · TEST DATA`}
              </span>
            </div>
          ) : null}

          <nav aria-label="Main" className="flex-1 overflow-y-auto overflow-x-hidden px-3 pb-4 [scrollbar-width:thin]">
            {groups.map((g) => {
              const isClosed = !compact && closed.includes(g.key);
              const hasActive = g.items.some((i) => isActive(path, i.href));
              return (
                <div key={g.key} className="mt-3 first:mt-1">
                  {compact ? (
                    <div className="mx-3 mb-2 border-t border-white/10" aria-hidden="true" />
                  ) : (
                    <button
                      onClick={() => toggleGroup(g.key)}
                      aria-expanded={!isClosed}
                      className="flex w-full items-center justify-between rounded-md px-2 py-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-white/45 transition-colors hover:text-white/80"
                    >
                      <span className="flex items-center gap-2">
                        {g.label}
                        {isClosed && hasActive ? <span className="h-1.5 w-1.5 rounded-full bg-[#7c93ff]" aria-hidden="true" /> : null}
                      </span>
                      <Icon name="chevronDown" size={14} className={`transition-transform duration-200 ${isClosed ? "-rotate-90" : ""}`} />
                    </button>
                  )}
                  <div className={`grid transition-[grid-template-rows] duration-200 ease-out ${isClosed ? "grid-rows-[0fr]" : "grid-rows-[1fr]"}`}>
                    <ul className="flex flex-col gap-0.5 overflow-hidden">
                      {g.items.map((i) => {
                        const active = isActive(path, i.href);
                        return (
                          <li key={i.href}>
                            <Link
                              href={i.href}
                              title={compact ? i.label : undefined}
                              aria-current={active ? "page" : undefined}
                              className={`group relative flex items-center gap-3 rounded-lg text-sm font-medium transition-colors duration-150 ${
                                compact ? "mx-auto h-11 w-11 justify-center" : "px-3 py-2"
                              } ${active ? "bg-white/[0.12] text-white shadow-[inset_0_1px_0_rgb(255_255_255/0.06)]" : "text-white/65 hover:bg-white/[0.06] hover:text-white"}`}
                            >
                              {active ? (
                                <span
                                  className={`bg-imperium absolute top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-full ${compact ? "-left-[14px]" : "-left-3"}`}
                                  aria-hidden="true"
                                />
                              ) : null}
                              <Icon name={i.icon} size={19} className={active ? "text-[#9fb0ff]" : "text-white/55 group-hover:text-white/85"} />
                              {compact ? null : <span className="truncate">{i.label}</span>}
                              <CountBadge b={badges[i.href]} compact={compact} />
                            </Link>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                </div>
              );
            })}
          </nav>

          <div className={`border-t border-white/10 py-3 ${compact ? "px-2" : "px-4"}`}>
            {!compact ? (
              <>
                <div className="mb-2.5 flex items-center gap-3">
                  <span className="bg-imperium flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-sm font-semibold">{initials(me.full_name)}</span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold">{me.full_name}</p>
                    <p className="flex flex-wrap items-center gap-x-2 text-xs text-white/55">
                      <span className="capitalize">{founder ? "Founder" : me.role}</span>
                      {accountItems.map((i) => (
                        <Link
                          key={i.href}
                          href={i.href}
                          aria-current={isActive(path, i.href) ? "page" : undefined}
                          className={`underline-offset-2 hover:text-white hover:underline ${isActive(path, i.href) ? "text-white underline" : ""}`}
                        >
                          {i.label}
                        </Link>
                      ))}
                    </p>
                  </div>
                  <button onClick={signOut} title="Sign out" className="flex h-9 w-9 items-center justify-center rounded-lg text-white/60 transition-colors hover:bg-white/[0.08] hover:text-white">
                    <Icon name="logout" size={18} />
                    <span className="sr-only">Sign out</span>
                  </button>
                </div>
                <div className="flex items-center gap-2">
                  <div className="flex-1">
                    <ThemeSwitch compact />
                  </div>
                  <button
                    onClick={toggleCompact}
                    aria-label="Collapse sidebar"
                    title="Collapse sidebar"
                    className="flex h-8 w-8 items-center justify-center rounded-lg text-white/55 ring-1 ring-white/10 transition-colors hover:bg-white/[0.08] hover:text-white"
                  >
                    <Icon name="chevronLeft" size={16} />
                  </button>
                </div>
              </>
            ) : (
              <div className="flex flex-col items-center gap-1">
                <span title={me.full_name} className="bg-imperium mb-1 flex h-9 w-9 items-center justify-center rounded-full text-sm font-semibold">
                  {initials(me.full_name)}
                </span>
                {accountItems.map((i) => (
                  <Link key={i.href} href={i.href} title={i.label} className="flex h-10 w-10 items-center justify-center rounded-lg text-white/65 hover:bg-white/[0.06] hover:text-white">
                    <Icon name={i.icon} size={18} />
                    <span className="sr-only">{i.label}</span>
                  </Link>
                ))}
                <button onClick={signOut} title="Sign out" className="flex h-10 w-10 items-center justify-center rounded-lg text-white/65 hover:bg-white/[0.06] hover:text-white">
                  <Icon name="logout" size={18} />
                  <span className="sr-only">Sign out</span>
                </button>
                <button
                  onClick={toggleCompact}
                  aria-label="Expand sidebar"
                  title="Expand sidebar"
                  className="flex h-10 w-10 items-center justify-center rounded-lg text-white/45 hover:bg-white/[0.06] hover:text-white"
                >
                  <Icon name="chevronRight" size={16} />
                </button>
              </div>
            )}
          </div>
        </aside>

        <div className="min-w-0 flex-1">
          {/* Phone header */}
          <header className={`sticky ${isProduction ? "top-0" : "top-6"} z-30 flex items-center justify-between border-b border-line/70 bg-canvas/85 px-4 py-2.5 backdrop-blur-md md:hidden`}>
            <Link href={founder ? "/radar" : "/today"} className="flex items-center gap-2">
              <ImperiumMark size={28} />
              <span className="font-display text-sm font-bold tracking-[0.14em] text-ink">IMPERIUM</span>
            </Link>
            <span className="flex items-center gap-2">
              <NotificationBell founder={founder} />
              <span className="bg-imperium flex h-8 w-8 items-center justify-center rounded-full text-xs font-semibold text-white" aria-hidden="true">
                {initials(me.full_name)}
              </span>
            </span>
          </header>

          <main id="main" tabIndex={-1} key={path} className={`outline-none mx-auto w-full ${WIDE.some((w) => isActive(path, w)) ? "max-w-6xl" : "max-w-4xl"} animate-enter px-4 pb-28 pt-5 md:px-8 md:pb-10 md:pt-8`}>
            {away && !founder ? (
              <p className="mb-5 flex items-start gap-2.5 rounded-xl border border-warn/25 bg-warn/10 px-4 py-3 text-sm text-ink">
                <Icon name="calendar" size={18} className="mt-0.5 text-warn" />
                <span>
                  Bimad is on leave until {new Date(away.ends_on).toLocaleDateString("en-GB", { day: "numeric", month: "long" })}.
                  No new Daily Instructions until then: continue with your current tasks and weekly commitments.
                </span>
              </p>
            ) : null}
            {path === "/today" || path === "/radar" ? <PhonePrompt userId={me.id} /> : null}
            {children}
          </main>
        </div>

        {/* Phone tab bar */}
        <nav
          aria-label="Main"
          className="fixed inset-x-0 bottom-0 z-40 border-t border-line/70 bg-surface/90 pb-[env(safe-area-inset-bottom)] shadow-[0_-8px_24px_-12px_rgb(16_27_53/0.25)] backdrop-blur-md md:hidden"
        >
          <ul className="grid grid-cols-5">
            {tabs.map((i) => {
              const active = isActive(path, i.href);
              return (
                <li key={i.href}>
                  <Link
                    href={i.href}
                    aria-current={active ? "page" : undefined}
                    className={`relative flex min-h-[58px] flex-col items-center justify-center gap-0.5 text-[11px] font-medium transition-colors ${active ? "text-brand" : "text-muted"}`}
                  >
                    {active ? <span className="bg-imperium absolute top-0 h-[3px] w-8 rounded-b-full" aria-hidden="true" /> : null}
                    <span className="relative">
                      <Icon name={i.icon} size={22} strokeWidth={active ? 2 : 1.75} />
                      <CountBadge b={badges[i.href]} compact ring="ring-surface" />
                    </span>
                    {PHONE_LABEL[i.href] ?? i.label}
                  </Link>
                </li>
              );
            })}
            <li>
              <button
                onClick={() => setMoreOpen(true)}
                aria-haspopup="dialog"
                aria-expanded={moreOpen}
                className={`flex min-h-[58px] w-full flex-col items-center justify-center gap-0.5 text-[11px] font-medium ${moreOpen ? "text-brand" : "text-muted"}`}
              >
                <Icon name="more" size={22} />
                More
              </button>
            </li>
          </ul>
        </nav>

        {moreOpen ? (
          <div className="fixed inset-0 z-50 md:hidden" role="dialog" aria-modal="true" aria-label="All screens">
            <button className="absolute inset-0 bg-navy/50 backdrop-blur-[2px]" aria-label="Close" onClick={() => setMoreOpen(false)} />
            <div className="bg-executive absolute inset-x-0 bottom-0 max-h-[85dvh] animate-sheet overflow-y-auto rounded-t-3xl px-5 pb-[calc(env(safe-area-inset-bottom)+20px)] pt-3 text-white">
              <div className="mx-auto mb-4 h-1 w-10 rounded-full bg-white/25" aria-hidden="true" />
              <div className="mb-4 flex items-center gap-3">
                <span className="bg-imperium flex h-10 w-10 items-center justify-center rounded-full text-sm font-semibold">{initials(me.full_name)}</span>
                <div className="min-w-0 flex-1">
                  <p className="truncate font-semibold">{me.full_name}</p>
                  <p className="text-xs capitalize text-white/55">{founder ? "Founder" : me.role}</p>
                </div>
                <button onClick={() => setMoreOpen(false)} className="rounded-full p-2 text-white/70 hover:bg-white/10" aria-label="Close">
                  <Icon name="close" size={20} />
                </button>
              </div>
              {groups.map((g) => (
                <section key={g.key} className="mb-4">
                  <h2 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-white/45">{g.label}</h2>
                  <ul className="grid grid-cols-3 gap-2">
                    {g.items.map((i) => {
                      const active = isActive(path, i.href);
                      return (
                        <li key={i.href}>
                          <Link
                            href={i.href}
                            className={`relative flex min-h-[76px] flex-col items-center justify-center gap-1.5 rounded-xl px-1 text-center text-xs font-medium ${
                              active ? "bg-white/15 text-white" : "bg-white/[0.05] text-white/75"
                            }`}
                          >
                            <span className="relative">
                              <Icon name={i.icon} size={22} />
                              <CountBadge b={badges[i.href]} compact />
                            </span>
                            {i.label}
                          </Link>
                        </li>
                      );
                    })}
                  </ul>
                </section>
              ))}
              <ThemeSwitch />
              <div className="mt-3 grid grid-cols-2 gap-2">
                {accountItems.map((i) => (
                  <Link key={i.href} href={i.href} className="flex items-center justify-center gap-2 rounded-xl bg-white/[0.05] py-3 text-sm font-medium">
                    <Icon name={i.icon} size={18} />
                    {i.label}
                  </Link>
                ))}
                <button onClick={signOut} className="flex items-center justify-center gap-2 rounded-xl bg-white/[0.05] py-3 text-sm font-medium">
                  <Icon name="logout" size={18} />
                  Sign out
                </button>
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </MeContext.Provider>
  );
}
