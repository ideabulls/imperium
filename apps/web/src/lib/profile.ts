export type Skill = { name: string; level: "basic" | "working" | "expert" };
export type ProfileArea = { hat_id: string; name: string; role: "owner" | "backup"; weight: "primary" | "secondary" };
export type ProfileFields = {
  job_title: string | null;
  job_description: string | null;
  other_duties: string | null;
  skills: Skill[];
  experience: string | null;
  years_in_role: string | number | null;
  decision_authority: string | null;
  spend_limit: string | number | null;
  spend_currency: string | null;
  working_days: number[];
  start_time: string;
  end_time: string;
  reports_to: string | null;
  may_direct: string[];
  outside_projects: string[];
  capacity_points: number;
  kpi_targets: Record<string, number>;
};
export type Profile = ProfileFields & {
  user_id: string;
  full_name: string;
  reports_to_name: string | null;
  areas: ProfileArea[];
  updated_at: string;
};

export const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const LEVEL: Record<Skill["level"], string> = { basic: "Basic", working: "Working", expert: "Expert" };
export const hhmm = (t: string) => t.slice(0, 5);
