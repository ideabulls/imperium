import type { BadgeTone } from "@/components/ui";
import type { Source } from "@/lib/strategy";

// The year plan: one version holds the year, its halves and quarters, and under each
// quarter a line for every country and division.

export type Label = "verified" | "approved" | "recommendation" | "assumption" | "clarify" | "founder";
export type Statement = { text: string; label: Label; sources: string[] };
export type Target = { amount: number; currency: string; label: "approved" | "recommendation" | "founder" };
export type Kpi = { name: string; target: number; unit: string; how_measured: string };
export type Deadline = { what: string; due_on: string | null };
export type Risk = { risk: string; mitigation: string };

export type StatementField =
  | "justification" | "revenue_objectives" | "sales_objectives" | "market_development" | "product_priorities"
  | "financial_requirements" | "resource_requirements" | "dependencies" | "expected_results";

export type Content = {
  title: string; summary: string; revenue_target: Target;
  kpis: Kpi[]; deadlines: Deadline[]; risks: Risk[];
  responsible: { user_id: string | null; name: string; responsibility: string }[];
  unmatched_owner: string | null;
} & Record<StatementField, Statement[]>;

export type PlanItem = {
  id: string; item_key: string; parent_id: string | null; kind: "strategy" | "line"; period: string;
  country: string | null; division: string | null; owner_id: string | null; owner_name: string | null;
  content: Content; edited: boolean; decision: "pending" | "approved" | "rejected"; rewrites: number;
};

export type PlanStatus = "draft" | "failed" | "pending_approval" | "approved" | "active" | "superseded" | "rejected";
export type PlanRow = {
  id: string; year: number; version: number | null; status: PlanStatus; reason: string | null;
  created_at: string; created_by_name: string; based_on_version: number | null; effective_on: string | null;
  decided_at: string | null; decided_by_name: string | null; decision_note: string | null; parts_written: number; writing: boolean;
};

export type ScenarioKey = "realistic" | "base" | "aggressive";
export type Scenario = {
  key: ScenarioKey; quarters: Record<"Q1" | "Q2" | "Q3" | "Q4", number>; revenue: number; times_last_year: number | null;
  operating_costs: number | null; project_costs: number | null; profit: number | null;
  average_deal: number; win_rate_pct: number; deals: number; proposals: number; meetings: number;
  assumptions: Statement[]; sales_activity: string[];
};

export type Plan = PlanRow & {
  updated_at: string; instructions: string | null; error: string | null; activated_at: string | null; superseded_at: string | null;
  scenarios: Scenario[]; questions: string[]; contradictions: { what: string; sources: string[] }[]; checks: string[];
  sources: Record<string, Source>; markets: { countries?: string[]; divisions?: Division[] }; currency: string; items: PlanItem[];
};

export type Division = { key: string; name: string };
export type Figure = { key: string; period: string; amount: number; currency: string; note: string | null };
export type Member = { user_id: string; name: string; status: string; job_title: string | null; missing: string[]; records: number };
export type Setup = {
  year: number; figures: Figure[]; countries: string[]; divisions: Division[]; people: string[]; without_account: string[]; team: Member[]; records: number; records_new: number;
};
export type Change = {
  period: string; country: string | null; division: string | null; title: string; change: "added" | "removed" | "changed";
  fields: string[]; amount_before: number | null; amount_after: number | null;
};

export const PARTS_IN_PLAN = 31; // 7 periods, and 6 lines in each of 4 quarters

export const STATUS: Record<PlanStatus, [string, BadgeTone]> = {
  draft: ["Being written", "ai"],
  failed: ["Stopped", "risk"],
  pending_approval: ["Pending approval", "warn"],
  approved: ["Approved", "brand"],
  active: ["Active", "ok"],
  superseded: ["Superseded", "neutral"],
  rejected: ["Rejected", "risk"],
};

export const LABEL: Record<Label, [string, BadgeTone]> = {
  verified: ["Verified fact", "ok"],
  approved: ["Approved by you", "brand"],
  recommendation: ["AI recommendation", "ai"],
  assumption: ["Assumption", "warn"],
  clarify: ["Needs your answer", "risk"],
  founder: ["Written by you", "neutral"],
};

export const FIELDS: [StatementField, string][] = [
  ["justification", "Why"],
  ["revenue_objectives", "Revenue objectives"],
  ["sales_objectives", "Sales objectives"],
  ["market_development", "Market development"],
  ["product_priorities", "Product priorities"],
  ["financial_requirements", "Financial requirements"],
  ["resource_requirements", "Resource requirements"],
  ["dependencies", "Dependencies"],
  ["expected_results", "Expected results"],
];

export const FIELD_NAME: Record<string, string> = {
  ...Object.fromEntries(FIELDS), title: "Title", summary: "Summary", revenue_target: "Revenue target", kpis: "KPIs", deadlines: "Deadlines",
  risks: "Risks", responsible: "Responsible people", owner: "Accountable person", unmatched_owner: "Accountable person",
};

export const SCENARIO: Record<ScenarioKey, [string, string]> = {
  realistic: ["Realistic", "What the evidence supports today"],
  base: ["Base case", "The plan follows this one"],
  aggressive: ["Aggressive", "What it takes to go further"],
};

export const PERIODS = ["", "H1", "H2", "Q1", "Q2", "Q3", "Q4"] as const;

const MONTHS: Record<string, string> = {
  "": "January to December", H1: "January to June", H2: "July to December",
  Q1: "January to March", Q2: "April to June", Q3: "July to September", Q4: "October to December",
};
export const part = (period: string) => period.slice(5);
export const periodName = (period: string) => part(period) ? `${part(period)} ${period.slice(0, 4)}` : `Year ${period}`;
export const periodMonths = (period: string) => MONTHS[part(period)] ?? "";

export const cash = (n: number, currency: string) => `${currency} ${Math.round(n).toLocaleString("en-GB")}`;

export const fullDay = (d: string) => new Date(`${d}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });

export const divisionName = (plan: Pick<Plan, "markets">, key: string | null) =>
  plan.markets.divisions?.find((d) => d.key === key)?.name ?? key ?? "";

// Choosing a part also chooses the parts it belongs to; leaving one out leaves out what is under it.
export function toggle(items: PlanItem[], chosen: Set<string>, id: string): Set<string> {
  const next = new Set(chosen);
  if (next.has(id)) {
    const drop = [id];
    while (drop.length) {
      const x = drop.pop() as string;
      next.delete(x);
      for (const i of items) if (i.parent_id === x) drop.push(i.id);
    }
    return next;
  }
  for (let i = items.find((x) => x.id === id); i; i = items.find((x) => x.id === i?.parent_id)) next.add(i.id);
  return next;
}
