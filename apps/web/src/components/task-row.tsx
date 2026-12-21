import Link from "next/link";
import { fmtDay, STATE_LABEL, STATE_TONE, type Task } from "@/lib/tasks";

export function TaskRow({ t, showOwner = false }: { t: Task; showOwner?: boolean }) {
  return (
    <li>
      <Link href={`/tasks/${t.id}`} className="flex flex-col gap-1 py-3 hover:bg-canvas">
        <span className="flex items-start justify-between gap-2">
          <span className="text-sm font-medium">
            <span className="text-muted">#{t.number}</span> {t.title}
            {t.initiative_number ? <span className="ml-1 rounded bg-brand/10 px-1 text-xs text-brand">S-{t.initiative_number}</span> : null}
          </span>
          {t.priority === "urgent" || t.priority === "high" ? (
            <span className="shrink-0 rounded bg-risk/10 px-1.5 text-xs font-medium text-risk">{t.priority}</span>
          ) : null}
        </span>
        <span className="flex flex-wrap items-center gap-2 text-xs text-muted">
          <span className={`rounded px-1.5 py-0.5 ${STATE_TONE[t.state] ?? "bg-brand/10 text-brand"}`}>{STATE_LABEL[t.state] ?? t.state}</span>
          {showOwner && t.owner_name ? <span>{t.owner_name}</span> : null}
          <span className={t.overdue ? "font-medium text-risk" : ""}>{t.overdue ? "Overdue: " : "Due "}{fmtDay(t.due_on)}</span>
          {t.slip_count ? <span>moved {t.slip_count}×</span> : null}
          {t.ack_overdue ? <span className="font-medium text-risk">acknowledgement late</span> : null}
        </span>
      </Link>
    </li>
  );
}
