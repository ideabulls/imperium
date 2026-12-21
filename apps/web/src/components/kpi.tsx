"use client";

import Link from "next/link";
import { useCountUp } from "@/hooks/use-count-up";
import type { Signal } from "./charts";
import { Icon, type IconName } from "./icons";

const TEXT: Record<Signal, string> = { ok: "text-ok", warn: "text-warn", risk: "text-risk", neutral: "text-ink", brand: "text-brand", ai: "text-ai" };
const CHIP: Record<Signal, string> = {
  ok: "bg-ok/10 text-ok",
  warn: "bg-warn/10 text-warn",
  risk: "bg-risk/10 text-risk",
  neutral: "bg-raised text-muted",
  brand: "bg-brand/10 text-brand",
  ai: "bg-ai/10 text-ai",
};

export function CountUp({ value, decimals = 0 }: { value: number; decimals?: number }) {
  const v = useCountUp(value);
  return <>{v.toLocaleString("en-GB", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}</>;
}

// One number that matters, with an icon and a link to the screen behind it.
export function KpiTile({
  label,
  value,
  of,
  icon,
  tone = "neutral",
  href,
  hint,
}: {
  label: string;
  value: number;
  of?: number;
  icon: IconName;
  tone?: Signal;
  href?: string;
  hint?: string;
}) {
  const body = (
    <div className="group relative h-full overflow-hidden rounded-2xl border border-line/80 bg-surface/95 p-4 shadow-card transition-[transform,box-shadow] duration-200 hover:-translate-y-0.5 hover:shadow-lift">
      <div className="flex items-start justify-between gap-2">
        <span className={`inline-flex h-8 w-8 items-center justify-center rounded-lg ${CHIP[tone]}`}>
          <Icon name={icon} size={17} />
        </span>
        {href ? <Icon name="arrowRight" size={16} className="text-muted opacity-0 transition-opacity group-hover:opacity-100" /> : null}
      </div>
      <p className={`mt-3 font-display text-[28px] font-bold leading-none tabular-nums ${TEXT[tone]}`}>
        <CountUp value={value} />
        {of !== undefined ? <span className="text-lg font-semibold text-muted">/{of}</span> : null}
      </p>
      <p className="mt-1.5 text-[13px] font-medium text-muted">{label}</p>
      {hint ? <p className="mt-0.5 text-xs text-muted/80">{hint}</p> : null}
    </div>
  );
  return href ? (
    <Link href={href} className="block h-full rounded-2xl">
      {body}
    </Link>
  ) : (
    body
  );
}
