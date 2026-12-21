import { Icon, type IconName } from "./icons";

type Tone = "default" | "brand" | "ai" | "ok" | "warn" | "risk";

const TOP: Record<Tone, string> = {
  default: "",
  brand: "before:bg-brand",
  ai: "before:bg-imperium",
  ok: "before:bg-ok-fill",
  warn: "before:bg-warn-fill",
  risk: "before:bg-risk-fill",
};
const ICON_TONE: Record<Tone, string> = {
  default: "bg-raised text-muted",
  brand: "bg-brand/10 text-brand",
  ai: "bg-ai/10 text-ai",
  ok: "bg-ok/10 text-ok",
  warn: "bg-warn/10 text-warn",
  risk: "bg-risk/10 text-risk",
};

// The standard panel. A tone adds a thin coloured top edge; "ai" marks content Imperium wrote.
export function Card({
  title,
  children,
  icon,
  tone = "default",
  action,
  className = "",
}: {
  title: string;
  children: React.ReactNode;
  icon?: IconName;
  tone?: Tone;
  action?: React.ReactNode;
  className?: string;
}) {
  const edge = tone === "default" ? "" : `before:absolute before:inset-x-0 before:top-0 before:h-[3px] ${TOP[tone]}`;
  return (
    <section
      className={`relative overflow-hidden rounded-2xl border border-line/80 bg-surface/95 p-4 shadow-card backdrop-blur-sm md:p-5 ${edge} ${className}`}
    >
      <header className="mb-3 flex items-center justify-between gap-3">
        <h2 className="flex min-w-0 items-center gap-2.5 font-display text-[15px] font-semibold text-ink">
          {icon ? (
            <span className={`inline-flex h-7 w-7 items-center justify-center rounded-lg ${ICON_TONE[tone]}`}>
              <Icon name={icon} size={16} />
            </span>
          ) : null}
          <span className="truncate">{title}</span>
        </h2>
        {action ? <div className="shrink-0 text-sm">{action}</div> : null}
      </header>
      {children}
    </section>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="text-sm text-muted">{children}</p>;
}

export function PageTitle({
  children,
  sub,
  eyebrow,
  actions,
}: {
  children: React.ReactNode;
  sub?: string;
  eyebrow?: string;
  actions?: React.ReactNode;
}) {
  return (
    <header className="mb-5 flex flex-wrap items-end justify-between gap-3 md:mb-6">
      <div className="min-w-0">
        {eyebrow ? <p className="mb-1 text-xs font-semibold uppercase tracking-[0.12em] text-brand">{eyebrow}</p> : null}
        <h1 className="font-display text-2xl font-bold tracking-tight text-ink md:text-[28px]">{children}</h1>
        {sub ? <p className="mt-1 text-sm text-muted">{sub}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap gap-2">{actions}</div> : null}
    </header>
  );
}

export type BadgeTone = "neutral" | "brand" | "ai" | "ok" | "warn" | "risk" | "solid-risk";
const BADGE: Record<BadgeTone, string> = {
  neutral: "bg-raised text-muted ring-line",
  brand: "bg-brand/10 text-brand ring-brand/20",
  ai: "bg-ai/10 text-ai ring-ai/25",
  ok: "bg-ok/10 text-ok ring-ok/20",
  warn: "bg-warn/10 text-warn ring-warn/25",
  risk: "bg-risk/10 text-risk ring-risk/20",
  "solid-risk": "bg-risk-fill text-on-fill ring-transparent",
};
const DOT: Record<BadgeTone, string> = {
  neutral: "bg-muted",
  brand: "bg-brand",
  ai: "bg-ai-fill",
  ok: "bg-ok-fill",
  warn: "bg-warn-fill",
  risk: "bg-risk-fill",
  "solid-risk": "bg-white",
};

// Status label with a dot, so status never relies on colour alone.
export function Badge({ tone = "neutral", children, dot = true }: { tone?: BadgeTone; children: React.ReactNode; dot?: boolean }) {
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${BADGE[tone]}`}>
      {dot ? <span className={`h-1.5 w-1.5 rounded-full ${DOT[tone]}`} aria-hidden="true" /> : null}
      {children}
    </span>
  );
}

/*
  Imperium Intelligence indicator: the one mark for anything the AI wrote.
  `status` must come from the system's own records (a brief's status, a draft's
  queue state, a question's status). With no status it only says "Imperium".
  It never animates unless the record itself says work is running.
*/
export function AiTag({ status, running = false, onDark = false }: { status?: string; running?: boolean; onDark?: boolean }) {
  const look = onDark ? "bg-white/10 text-white ring-white/20" : "bg-ai/10 text-ai ring-ai/25";
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full py-0.5 pl-1 pr-2 text-xs font-medium ring-1 ring-inset ${look}`}>
      <span className="bg-imperium inline-flex h-4 w-4 items-center justify-center rounded-full text-white">
        <Icon name="sparkle" size={10} strokeWidth={2.25} />
      </span>
      Imperium{status ? <span className="font-normal opacity-85">· {status}</span> : null}
      {running ? <span className={`ml-0.5 h-1.5 w-1.5 animate-ai-pulse rounded-full ${onDark ? "bg-white" : "bg-ai-fill"}`} aria-hidden="true" /> : null}
    </span>
  );
}

export function Skeleton({ className = "" }: { className?: string }) {
  return <div className={`skeleton ${className}`} aria-hidden="true" />;
}

// A few shimmering rows, for a list that is still loading.
export function Loading({ rows = 3 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="flex flex-col gap-2">
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-12" />)}
    </div>
  );
}

// Placeholder shaped like a page of cards, shown while data loads.
export function PageSkeleton() {
  return (
    <div role="status" aria-label="Loading" className="flex flex-col gap-4">
      <Skeleton className="h-8 w-56" />
      <Skeleton className="h-4 w-80 max-w-full" />
      <div className="mt-2 grid grid-cols-2 gap-3 md:grid-cols-4">
        {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-24" />)}
      </div>
      <Skeleton className="h-40" />
      <Skeleton className="h-28" />
    </div>
  );
}

// Segmented tabs used for switching views on a page.
export function Tabs<K extends string>({ value, onChange, items, label }: { value: K; onChange: (k: K) => void; items: [K, string][]; label: string }) {
  return (
    <div role="tablist" aria-label={label} className="inline-flex max-w-full gap-1 overflow-x-auto rounded-xl border border-line/80 bg-surface/80 p-1 shadow-card">
      {items.map(([k, l]) => (
        <button
          key={k}
          role="tab"
          aria-selected={value === k}
          onClick={() => onChange(k)}
          className={`whitespace-nowrap rounded-lg px-3 py-1.5 text-sm font-medium transition-colors ${
            value === k ? "bg-brand text-brand-ink shadow-sm" : "text-muted hover:bg-raised hover:text-ink"
          }`}
        >
          {l}
        </button>
      ))}
    </div>
  );
}
