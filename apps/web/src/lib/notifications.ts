export type Alert = { id: string; kind: string; record_type: string | null; record_id: string | null; title: string; read_at: string | null; created_at: string };
export type Inbox = { unread: number; items: Alert[] };

// The page an alert is about, or null when it has none.
export function alertHref(n: Alert, founder: boolean): string | null {
  if (n.record_type === "task" && n.record_id) return `/tasks/${n.record_id}`;
  if (n.record_type === "brief") return "/brief";
  if (n.record_type === "initiative" && n.record_id) return `/strategy?id=${n.record_id}`;
  if (n.record_type === "strategy") return "/strategy";
  if (n.record_type === "plan") return n.record_id ? `/planning?plan=${n.record_id}` : "/planning";
  if (n.record_type === "task_proposal") return `/planning?tasks=${n.record_id}`;
  if (n.record_type === "my_plan") return "/my-plan";
  if (n.record_type === "queue") return "/queue";
  if (n.record_type === "hub_post" && n.record_id) return `/context#${n.record_id}`;
  if (n.kind === "brief.ready") return "/brief";
  if (n.record_type === "weekly_report") return "/report";
  if (n.record_type === "ideas") return "/context?kind=idea";
  if (n.record_type === "learning_report") return "/report?tab=learning";
  if (n.record_type === "founder_record") return "/brain?tab=knowledge&section=open_questions";
  if (n.record_type === "memory_test") return "/brain?tab=test";
  if (n.record_type === "escalation") return "/escalations";
  if (n.record_type === "instructions" || n.record_type === "special_instruction") return "/instructions";
  if (n.record_type === "email") return "/settings#email";
  if (n.record_type === "followup") return "/queue?tab=followups";
  if (n.record_type === "checkin") return founder && n.record_id ? `/checkins/${n.record_id}` : "/today";
  return null;
}
