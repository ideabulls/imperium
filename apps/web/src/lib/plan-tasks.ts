import { fmtDay } from "@/lib/tasks";
import type { Task } from "@/lib/tasks";

// Employee tasks proposed from the year plan, and realignments after something urgent.
// A proposal is for Bimad only; staff read what was approved, on My Plan.

export type Priority = "low" | "normal" | "high" | "urgent";
export type Work = {
  title: string; description: string; definition_of_done: string; supports: string; priority: Priority;
  effort_size: "small" | "medium" | "large"; starts_on: string | null; due_on: string | null;
  kpi: string; kpi_target: string; needs: string; country: string | null; division: string | null;
};
export type Shift = Partial<Record<"starts_on" | "due_on" | "priority" | "owner_id", string | null>>;

export type ProposalItem = {
  id: string; action: "new" | "change"; task_id: string | null; task_number: number | null; task_title: string | null;
  owner_id: string | null; owner_name: string | null; part_title: string | null; part_period: string | null;
  content: Partial<Work> & Shift; before: Shift | null; names: Record<string, string>;
  reason: string | null; flags: string[]; checks: string[]; edited: boolean;
  decision: "pending" | "approved" | "rejected"; note: string | null;
};
export type ProposalStatus = "writing" | "failed" | "pending" | "closed";
export type ProposalRow = {
  id: string; kind: "quarter" | "realign"; period: string | null; status: ProposalStatus; request: string | null;
  about_id: string | null; about_name: string | null; happens_on: string | null; created_by_name: string; created_at: string;
  waiting_for_you: number; approved: number;
};
export type PersonLoad = {
  user_id: string; name: string; tasks: number; peak_points: number; peak_week: string | null; capacity_points: number; note: string | null;
};
export type Proposal = ProposalRow & {
  error: string | null; summary: string | null; updated_at: string; writing: boolean; still_to_write: string[];
  plan_version: number | null; release_from: string | null; blocked_because: string | null; move_to_version: number | null;
  people: PersonLoad[]; checks: string[]; items: ProposalItem[];
};

export type Moved = { on: string; reason: string | null; before: Shift; after: Shift };
export type MyTask = Task & { moved: Moved | null; files: number };
export type MyPlan = {
  name: string; today: string; tasks: MyTask[];
  reports: { id: string; what: string; happens_on: string | null; created_at: string; state: "with_bimad" | "decided" }[];
};

export const SIZE: Record<string, string> = { small: "Up to half a day", medium: "One or two days", large: "About a week" };

const RANK: Record<string, number> = { urgent: 0, high: 1, normal: 2, low: 3 };
// Urgent work first, then by due date.
export const byUrgency = (a: Task, b: Task) =>
  RANK[a.priority] - RANK[b.priority] || (a.due_on ?? "9").localeCompare(b.due_on ?? "9") || a.number - b.number;

// What cannot be approved as it stands, or needs a look first, starts unticked.
export const ready = (i: ProposalItem) =>
  !i.flags.length && (i.action === "change" || (!!i.owner_id && !!i.content.due_on));

const NAME: Record<string, string> = { starts_on: "Starts", due_on: "Due", priority: "Priority", owner_id: "Person" };
export function shifts(before: Shift, after: Shift, names: Record<string, string> = {}): { label: string; from: string; to: string }[] {
  const say = (k: string, v: string | null | undefined) =>
    k === "owner_id" ? names[v ?? ""] ?? "Nobody" : k === "priority" ? v ?? "normal" : v ? fmtDay(v) : "no date";
  return (Object.keys(NAME) as (keyof Shift)[]).filter((k) => k in after).map((k) => ({ label: NAME[k], from: say(k, before[k]), to: say(k, after[k]) }));
}
