type Metric = { key: string; label: string; value: number | null; target: number | null; detail: string; trend: (number | null)[] };
export type Scorecard = { user_id: string; full_name: string; start: string; end: string; working_days: number; metrics: Metric[]; open_tasks: number; overdue_now: number; blocked_now: number };

export function ScorecardView({ s }: { s: Scorecard }) {
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-muted">
        Last {s.working_days} working days · {s.open_tasks} open tasks
        {s.overdue_now ? <span className="text-risk"> · {s.overdue_now} overdue</span> : null}
        {s.blocked_now ? <span className="text-risk"> · {s.blocked_now} blocked</span> : null}
      </p>
      <ul className="flex flex-col gap-3">
        {s.metrics.map((m) => {
          const below = m.value !== null && m.target !== null && m.value < m.target;
          return (
            <li key={m.key} className="text-sm">
              <div className="flex items-baseline justify-between gap-2">
                <span>{m.label}</span>
                <span className={`font-semibold tabular-nums ${m.value === null ? "text-muted" : below ? "text-warn" : "text-ok"}`}>
                  {m.value === null ? "—" : `${Math.round(m.value)}%`}
                </span>
              </div>
              <div className="relative mt-1 h-1.5 rounded bg-line">
                {m.value !== null ? <div className={`h-1.5 rounded ${below ? "bg-warn" : "bg-ok"}`} style={{ width: `${Math.min(100, m.value)}%` }} /> : null}
                {m.target !== null ? <div className="absolute top-[-3px] h-3 w-0.5 bg-ink" style={{ left: `${m.target}%` }} title={`Target ${m.target}%`} /> : null}
              </div>
              <p className="mt-0.5 text-xs text-muted">{m.detail}{m.target !== null ? ` · target ${m.target}%` : ""}</p>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
