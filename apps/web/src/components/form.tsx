"use client";

import { Icon, ImperiumMark } from "./icons";

export const inputClass =
  "min-h-11 rounded-lg border border-line bg-surface px-3 py-2 text-ink shadow-[inset_0_1px_2px_rgb(16_27_53/0.04)] transition-colors placeholder:text-muted hover:border-muted/50 focus:border-brand focus:outline-none focus:ring-4 focus:ring-brand/15 disabled:opacity-60";

// Compact field for inline forms and filters.
export const fieldClass =
  "rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink shadow-[inset_0_1px_2px_rgb(16_27_53/0.04)] transition-colors hover:border-muted/50 focus:border-brand focus:outline-none focus:ring-4 focus:ring-brand/15 disabled:opacity-60";

export function Field(props: React.InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string }) {
  const { label, hint, id, ...rest } = props;
  return (
    <div className="flex flex-col gap-1.5">
      <label className="text-sm font-medium text-ink" htmlFor={id}>
        {label}
      </label>
      <input id={id} {...rest} className={inputClass} />
      {hint ? <p className="text-xs text-muted">{hint}</p> : null}
    </div>
  );
}

type Variant = "primary" | "plain" | "danger" | "ghost" | "ai";
const LOOK: Record<Variant, string> = {
  primary:
    "bg-brand text-brand-ink shadow-[0_1px_0_rgb(255_255_255/0.15)_inset,0_6px_16px_-8px_rgb(52_88_232/0.8)] hover:brightness-110 active:brightness-95",
  plain: "border border-line bg-surface text-ink shadow-card hover:border-muted/40 hover:bg-raised",
  danger: "border border-risk/40 bg-surface text-risk hover:bg-risk/10",
  ghost: "text-muted hover:bg-raised hover:text-ink",
  ai: "bg-imperium text-white shadow-[0_8px_20px_-8px_rgb(121_86_243/0.8)] hover:brightness-110 active:brightness-95",
};

export function Button(props: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  const { variant = "primary", className = "", ...rest } = props;
  return (
    <button
      {...rest}
      className={`inline-flex min-h-10 items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold transition-[filter,background-color,border-color,transform] duration-150 active:translate-y-px disabled:pointer-events-none disabled:opacity-50 ${LOOK[variant]} ${className}`}
    />
  );
}

export function ErrorNote({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p role="alert" className="flex items-start gap-2 rounded-lg border border-risk/25 bg-risk/10 px-3 py-2 text-sm text-risk">
      <Icon name="alert" size={16} className="mt-0.5" />
      <span>{message}</span>
    </p>
  );
}

// Sign-in, set-up, two-factor and password pages: brand panel on wide screens, form on the right.
export function AuthFrame({ title, sub, children }: { title: string; sub?: string; children: React.ReactNode }) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[1.1fr_1fr]">
      <aside className="bg-executive relative hidden flex-col justify-between overflow-hidden p-12 text-white lg:flex">
        <div className="flex items-center gap-3">
          <ImperiumMark size={40} />
          <span className="font-display text-xl font-bold tracking-wide">IMPERIUM</span>
        </div>
        <div className="max-w-md">
          <p className="mb-3 text-xs font-semibold uppercase tracking-[0.18em] text-white/60">Afroshine executive command centre</p>
          <p className="font-display text-4xl font-bold leading-tight">
            Every working day, <span className="text-imperium brightness-150">in one view.</span>
          </p>
          <p className="mt-4 text-white/70">Check-ins, instructions, tasks, strategy and company memory, with every AI output approved by the founder.</p>
        </div>
        <p className="text-xs text-white/50">Afroshine Global</p>
        <div className="pointer-events-none absolute -right-24 -top-24 h-80 w-80 rounded-full bg-[#7956f3]/25 blur-3xl" aria-hidden="true" />
      </aside>
      <main className="flex items-center justify-center p-6">
        <div className="w-full max-w-sm animate-enter">
          <div className="mb-8 flex items-center gap-2.5 lg:hidden">
            <ImperiumMark size={32} />
            <span className="font-display text-sm font-bold tracking-[0.14em] text-ink">IMPERIUM</span>
          </div>
          <h1 className="mb-1 font-display text-3xl font-bold tracking-tight text-ink">{title}</h1>
          {sub ? <p className="mb-7 text-sm text-muted">{sub}</p> : <div className="mb-7" />}
          <div className="rounded-2xl border border-line/80 bg-surface p-5 shadow-lift">{children}</div>
        </div>
      </main>
    </div>
  );
}
