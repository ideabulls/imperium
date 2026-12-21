"use client";

import { useEffect, useState } from "react";

export type Signal = "ok" | "warn" | "risk" | "neutral" | "brand" | "ai";

const STROKE: Record<Signal, string> = {
  ok: "var(--ok-fill)",
  warn: "var(--warn-fill)",
  risk: "var(--risk-fill)",
  neutral: "var(--muted)",
  brand: "var(--brand)",
  ai: "var(--ai-fill)",
};
const FILL: Record<Signal, string> = {
  ok: "bg-ok-fill",
  warn: "bg-warn-fill",
  risk: "bg-risk-fill",
  neutral: "bg-muted",
  brand: "bg-brand",
  ai: "bg-imperium",
};

// Grows from 0 on first paint; CSS transitions are switched off under reduced motion.
function useGrow(pct: number) {
  const [v, setV] = useState(0);
  useEffect(() => {
    const id = requestAnimationFrame(() => setV(pct));
    return () => cancelAnimationFrame(id);
  }, [pct]);
  return v;
}

const clamp = (n: number) => Math.max(0, Math.min(100, Number.isFinite(n) ? n : 0));

export function Ring({
  pct,
  tone = "brand",
  size = 56,
  stroke = 6,
  label,
  children,
}: {
  pct: number;
  tone?: Signal;
  size?: number;
  stroke?: number;
  label: string;
  children?: React.ReactNode;
}) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const v = useGrow(clamp(pct));
  return (
    <span className="relative inline-flex shrink-0 items-center justify-center" style={{ width: size, height: size }} role="img" aria-label={label}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--line)" strokeWidth={stroke} />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={STROKE[tone]}
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - v / 100)}
          style={{ transition: "stroke-dashoffset 700ms cubic-bezier(0.2,0.7,0.2,1)" }}
        />
      </svg>
      {children ? <span className="absolute inset-0 flex items-center justify-center">{children}</span> : null}
    </span>
  );
}

export function Bar({ pct, tone = "brand", className = "h-1.5", label }: { pct: number; tone?: Signal; className?: string; label?: string }) {
  const v = useGrow(clamp(pct));
  return (
    <div
      className={`w-full overflow-hidden rounded-full bg-line/70 ${className}`}
      role={label ? "progressbar" : undefined}
      aria-label={label}
      aria-valuenow={label ? Math.round(clamp(pct)) : undefined}
      aria-valuemin={label ? 0 : undefined}
      aria-valuemax={label ? 100 : undefined}
    >
      <div className={`h-full rounded-full ${FILL[tone]}`} style={{ width: `${v}%`, transition: "width 700ms cubic-bezier(0.2,0.7,0.2,1)" }} />
    </div>
  );
}

// Several parts of one whole side by side, e.g. submitted / not yet / missed.
export function StackBar({ parts, className = "h-2" }: { parts: { value: number; tone: Signal; label: string }[]; className?: string }) {
  const total = parts.reduce((s, p) => s + p.value, 0) || 1;
  return (
    <div className={`flex w-full overflow-hidden rounded-full bg-line/70 ${className}`} role="img" aria-label={parts.map((p) => `${p.label} ${p.value}`).join(", ")}>
      {parts.map((p) => (p.value ? <div key={p.label} className={FILL[p.tone]} style={{ width: `${(100 * p.value) / total}%` }} /> : null))}
    </div>
  );
}
