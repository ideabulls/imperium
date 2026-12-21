import Link from "next/link";
import { fmtDay, STATE_LABEL, type Task } from "@/lib/tasks";
import { Icon } from "./icons";
import { Badge, type BadgeTone } from "./ui";

const STATE_BADGE: Record<string, BadgeTone> = {
  pushed_back: "warn",
  blocked: "risk",
  done: "ok",
  verified: "ok",
  cancelled: "neutral",
  assigned: "brand",
  in_progress: "brand",
  acknowledged: "brand",
};

export function TaskRow({ t, showOwner = false }: { t: Task; showOwner?: boolean }) {
  const urgent = t.priority === "urgent" || t.priority === "high";
  return (
    <li>
      <Link href={`/tasks/${t.id}`} className="group -mx-2 flex items-start gap-3 rounded-xl px-2 py-3 transition-colors hover:bg-raised/70">
        <span
          className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${
            t.overdue ? "bg-risk/10 text-risk" : t.state === "done" || t.state === "verified" ? "bg-ok/10 text-ok" : "bg-raised text-muted"
          }`}
          aria-hidden="true"
        >
          <Icon name={t.state === "done" || t.state === "verified" ? "check" : t.overdue ? "calendar" : "tasks"} size={16} />
        </span>
        <span className="flex min-w-0 flex-1 flex-col gap-1.5">
          <span className="flex items-start justify-between gap-2">
            <span className="text-sm font-medium text-ink">
              <span className="text-muted">#{t.number}</span> {t.title}
              {t.initiative_number ? <span className="ml-1.5 rounded-md bg-brand/10 px-1.5 py-px text-xs font-semibold text-brand">S-{t.initiative_number}</span> : null}
            </span>
            {urgent ? <Badge tone="risk" dot={false}>{t.priority}</Badge> : null}
          </span>
          <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted">
            <Badge tone={STATE_BADGE[t.state] ?? "neutral"}>{STATE_LABEL[t.state] ?? t.state}</Badge>
            {showOwner && t.owner_name ? <span className="font-medium text-ink">{t.owner_name}</span> : null}
            <span className={t.overdue ? "font-semibold text-risk" : ""}>{t.overdue ? "Overdue: " : "Due "}{fmtDay(t.due_on)}</span>
            {t.slip_count ? <span>moved {t.slip_count}×</span> : null}
            {t.ack_overdue ? <span className="font-semibold text-risk">acknowledgement late</span> : null}
          </span>
        </span>
        <Icon name="chevronRight" size={16} className="mt-2 text-muted opacity-0 transition-opacity group-hover:opacity-100" />
      </Link>
    </li>
  );
}
