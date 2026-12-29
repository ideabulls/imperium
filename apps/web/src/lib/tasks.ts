export type Task = {
  id: string;
  number: number;
  title: string;
  description: string | null;
  definition_of_done: string | null;
  hat_id: string | null;
  hat_name: string | null;
  owner_id: string | null;
  owner_name: string | null;
  state: string;
  priority: "low" | "normal" | "high" | "urgent";
  effort_size: string | null;
  source: string;
  objective_id: string | null;
  objective_title: string | null;
  initiative_id: string | null;
  initiative_number: number | null;
  meeting_id: string | null;
  due_on: string | null;
  original_due_on: string | null;
  slip_count: number;
  overdue: boolean;
  assigned_at: string | null;
  ack_due_at: string | null;
  ack_overdue: boolean;
  acknowledged_at: string | null;
  blocked_reason: string | null;
  blocked_by_user_id: string | null;
  blocked_by_name: string | null;
  pushback_reason: string | null;
  done_at: string | null;
  proof: string | null;
  verified_at: string | null;
  closed_reason: string | null;
  starts_on: string | null;
  country: string | null;
  division: string | null;
  supports: string | null;
  kpi: string | null;
  kpi_target: string | null;
  needs: string | null;
  progress_pct: number;
  plan_period: string | null;
};

export type TaskEvent = {
  id: string;
  kind: string;
  actor_name: string | null;
  from_state: string | null;
  to_state: string | null;
  note: string | null;
  data: { reason?: string; progress?: string; revised_due_on?: string; assistance?: string | null; progress_pct?: number; after?: Record<string, unknown> } | null;
  created_at: string;
};

// The last two are filled for Bimad only.
export type TaskDetail = Task & { events: TaskEvent[]; from_recommendation: boolean; helped: "yes" | "no" | "too_early" | null };

// The delay answer Bimad has not decided on yet. Mirrors open_proposal in the API.
export function openProposal(t: TaskDetail): TaskEvent | null {
  for (const e of [...t.events].reverse()) {
    if (e.kind === "delay") return e;
    if (["delay_declined", "due_changed", "reassigned"].includes(e.kind) || (e.data?.after && "due_on" in e.data.after)) return null;
  }
  return null;
}

export const STATE_LABEL: Record<string, string> = {
  suggested: "Suggested",
  approved: "Not assigned",
  assigned: "Waiting for acknowledgement",
  acknowledged: "Acknowledged",
  pushed_back: "Pushed back",
  in_progress: "In progress",
  blocked: "Blocked",
  done: "Done, awaiting verification",
  verified: "Verified",
  cancelled: "Cancelled",
};

export const STATE_TONE: Record<string, string> = {
  pushed_back: "bg-warn/15 text-warn",
  blocked: "bg-risk/10 text-risk",
  done: "bg-ok/10 text-ok",
  verified: "bg-ok/10 text-ok",
  cancelled: "bg-line text-muted",
};

export const EVENT_LABEL: Record<string, string> = {
  created: "created the task",
  edited: "edited the task",
  reassigned: "assigned the task",
  due_changed: "changed the due date",
  acknowledge: "acknowledged",
  push_back: "pushed back",
  start: "started",
  block: "marked it blocked",
  unblock: "unblocked it",
  done: "marked it done",
  verify: "verified it",
  reopen: "reopened it",
  approve: "approved it",
  cancel: "cancelled it",
  comment: "commented",
  progress: "updated the progress",
  support: "asked for help",
  realigned: "moved it for something more urgent",
  delay: "explained the delay",
  delay_declined: "did not accept the new date",
};

export function fmtDay(d: string | null) {
  if (!d) return "No due date";
  return new Date(d + "T12:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
}

export function fmtTime(t: string | null) {
  if (!t) return "";
  return new Date(t).toLocaleString("en-GB", {
    timeZone: "Africa/Lagos",
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}
