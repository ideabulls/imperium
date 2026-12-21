// Sample API answers for the preview harness only. Never imported by the app.
const today = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
const iso = (h, m = 0) => `${today}T${String(h - 1).padStart(2, "0")}:${String(m).padStart(2, "0")}:00Z`;

export const founder = {
  id: "u-bimad", full_name: "Bimad Founder", email: "founder@example.com", role: "founder",
  is_coordinator: false, is_knowledge_curator: false, is_backup_approver: false, must_change_password: false, two_factor_enabled: true,
};
export const staff = {
  id: "u-queen", full_name: "Queen Okafor", email: "staff@example.com", role: "employee",
  is_coordinator: true, is_knowledge_curator: false, is_backup_approver: false, must_change_password: false, two_factor_enabled: true,
};

const radar = {
  day: today, working_day: true,
  checkins: { submitted: 4, late: 1, expected: 5 },
  instructions: { released: 5, read: 3, drafts: 0 },
  tasks: { open: 27, overdue: 3, blocked: 1, pushed_back: 0, to_verify: 4, verified_7d: 12 },
  escalations: { L1: 2, L2: 1, L3: 1 },
  top_escalations: [
    { id: "e1", level: 3, title: "Ministry permit renewal past due date", person: "Queen", record_type: null, record_id: null },
    { id: "e2", level: 2, title: "Client invoice follow-up blocked for 3 days", person: "Abdul", record_type: null, record_id: null },
  ],
  queue_pending: 6, brief_status: "ready",
  brief_headline: "Two client deliveries are at risk this week; the permit renewal needs your decision today.",
  commitments: { done: 9, open: 7, total: 16, people: 5 },
  ai: { spent: 23.4, cap: 100 }, away_today: ["Hussain"],
};
const overview = [
  ["Joy", "submitted", false, 6, 6], ["Queen", "submitted", true, 7, 7], ["Yusuf", "submitted", false, 5, 5],
  ["Abdul", "open", false, 2, 6], ["Hussain", "none", false, 0, 0],
].map(([n, s, late, a, q], i) => ({ user_id: `u${i}`, full_name: n, checkin_id: `c${i}`, status: s, late, answered: a, questions: q }));

const notifications = {
  unread: 3,
  items: [
    { id: "n1", kind: "brief.ready", record_type: "brief", record_id: null, title: "Today's Chairman Brief is ready", read_at: null, created_at: iso(10, 32) },
    { id: "n2", kind: "queue", record_type: "queue", record_id: null, title: "3 instruction drafts are waiting for approval", read_at: null, created_at: iso(10, 40) },
    { id: "n3", kind: "escalation", record_type: "escalation", record_id: null, title: "Escalation L3: Ministry permit renewal", read_at: null, created_at: iso(9, 5) },
    { id: "n4", kind: "task", record_type: "task", record_id: "t1", title: "Yusuf marked task #41 done", read_at: "x", created_at: "2026-12-18T15:00:00Z" },
  ],
};

const checkin = {
  day: today, status: "open", reason: null, late: false, submitted_at: null, founder_away_until: null,
  items: [
    { id: "q1", kind: "follow_up", hat_name: null, prompt: "Did the vendor confirm the delivery date for the Lekki site?", answer_type: "yes_no", choices: null, answer: { value: "Yes" } },
    { id: "q2", kind: "standing", hat_name: "Logistics", prompt: "What is blocking today's deliveries, if anything?", answer_type: "text", choices: null, answer: null },
    { id: "q3", kind: "standing", hat_name: "Invoice follow-up", prompt: "How many overdue invoices did you chase yesterday?", answer_type: "number", choices: null, answer: { value: 4 } },
    { id: "q4", kind: "mid_week", hat_name: null, prompt: "How confident are you in this week's commitments?", answer_type: "choice", choices: ["On track", "Some risk", "Off track"], answer: null },
  ],
};
const slot = { day: today, needed: true, reason: null, editable: true, log: null, files: [] };

export function fixturesFor(who) {
  const common = {
    "/auth/me": who === "founder" ? founder : staff,
    "/availability/founder-leave": [],
    "/notifications": notifications,
  };
  if (who === "founder") {
    return { ...common, "/radar": radar, "/checkins/overview": overview };
  }
  return {
    ...common,
    "/checkins/today": checkin,
    "/instructions/today": { day: today, sheet: { id: "s1", day: today, status: "released", released_at: iso(11, 30), read_at: null, items: [] } },
    "/daily-log/today": { today: slot, previous: null, opens: "15:00", due: "18:00", tasks: [] },
  };
}
