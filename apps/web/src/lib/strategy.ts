// Strategy proposals (queue drafts with capability strategy.propose) and the
// initiatives created when Bimad approves one.

export const CATEGORY: Record<string, string> = {
  new_business: "New business",
  growth_opportunity: "Growth opportunity",
  operational_improvement: "Operational improvement",
  revenue_improvement: "Revenue improvement",
  cost_reduction: "Cost reduction",
  customer_acquisition: "Customer acquisition",
  strategic_partnership: "Strategic partnership",
  corrective_action: "Corrective action",
};

export const STATUS: Record<string, string> = {
  active: "Active",
  paused: "Paused",
  succeeded: "Succeeded",
  failed: "Failed",
  stopped: "Stopped",
};

export const HEALTH: Record<string, [string, string]> = {
  on_track: ["On track", "bg-ok/10 text-ok"],
  at_risk: ["At risk", "bg-warn/15 text-warn"],
  failing: ["Failing", "bg-risk/10 text-risk"],
};

// Categories that grow the business; shown first and highlighted in the UI.
export const GROWTH = new Set(["new_business", "growth_opportunity", "revenue_improvement", "customer_acquisition", "strategic_partnership"]);
export const HEALTH_TONE: Record<string, "ok" | "warn" | "risk"> = { on_track: "ok", at_risk: "warn", failing: "risk" };

export type Money = { amount: string | number | null; currency: string | null; basis: string | null };
export type ProposalTask = { title: string; owner_id: string; due_on: string; definition_of_done: string | null; effort_size: string | null };
export type Metric = { title: string; unit: string | null; baseline: number; target: number };
export type Challenge = { assumption: string; evidence: string; alternative: string };
export type Risk = { risk: string; mitigation: string };
// `record` is missing on evidence saved before 21 December 2026.
export type Evidence = { type: string; record?: string | null; id: string | null; label: string };

export type Proposal = {
  title: string;
  category: string;
  objective_id: string | null;
  new_objective: { title: string } | null;
  justification: string;
  evidence: Evidence[];
  benefit: Money;
  cost: Money & { staff_days: string | number | null };
  risks: Risk[];
  assumptions: string[];
  challenges: Challenge[];
  lead_id: string;
  contributor_ids: string[];
  tasks: ProposalTask[];
  starts_on: string;
  review_on: string;
  ends_on: string;
  metrics: Metric[];
};

// A record behind a claim: "raw" is what someone reported, "verified" is confirmed by Bimad.
export type Source = { record: string; id: string; label: "raw" | "verified"; who: string | null; day: string | null; title: string; text: string; shows?: string | null };
export type InitiativeTask = { id: string; number: number; title: string; owner_name: string | null; state: string; due_on: string | null; overdue: boolean };
export type InitiativeMetric = { id: string; title: string; unit: string | null; start_value: number; current_value: number | null; target_value: number | null; status: string };

export type Initiative = {
  id: string;
  number: number;
  title: string;
  category: string;
  objective_id: string;
  objective_title: string;
  lead_id: string;
  lead_name: string;
  contributor_ids: string[];
  contributor_names: string[];
  justification: string;
  benefit_amount: string | null;
  benefit_currency: string | null;
  benefit_basis: string | null;
  cost_amount: string | null;
  cost_currency: string | null;
  cost_staff_days: string | null;
  cost_basis: string | null;
  starts_on: string;
  review_on: string;
  ends_on: string;
  status: string;
  health: string;
  outcome_note: string | null;
  open_tasks: number;
  overdue_tasks: number;
  created_at: string;
  risks: Risk[];
  assumptions: string[];
  challenges: Challenge[];
  evidence: Evidence[];
  actual_benefit_amount: string | null;
  actual_benefit_currency: string | null;
  actual_benefit_evidence: string | null;
  imperium_share: string | null;
};

export const SHARE: [string, string][] = [["none", "None of it"], ["partly", "Part of it"], ["mainly", "Most of it"]];

export type InitiativeReview = {
  day: string;
  health: string;
  reasons: string[];
  summary: string | null;
  advice: "continue" | "adjust" | "stop" | null;
  assumptions: { assumption: string; now: "holds" | "doubtful" | "wrong"; why: string }[];
  sources: Source[];
};
export type InitiativeDetail = Initiative & { tasks: InitiativeTask[]; metrics: InitiativeMetric[]; reviews: InitiativeReview[] };
export const REVIEW_ADVICE = { continue: "Imperium advises: continue", adjust: "Imperium advises: change the approach", stop: "Imperium advises: stop" } as const;
export const ASSUMPTION = { holds: "still holds", doubtful: "in doubt", wrong: "looks wrong" } as const;

export function money(amount: string | number | null | undefined, currency: string | null | undefined) {
  if (amount === null || amount === undefined || amount === "") return null;
  const n = Number(amount);
  return `${currency ?? ""} ${Number.isFinite(n) ? n.toLocaleString("en-GB") : amount}`.trim();
}

export const tag = (n: number | null | undefined) => (n ? `S-${n}` : null);
