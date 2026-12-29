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
const initiative = (n, title, category, health, lead, objective, benefit, review, open, overdue) => ({
  id: `i${n}`, number: n, title, category, objective_id: "o1", objective_title: objective, lead_id: "u1", lead_name: lead,
  contributor_ids: [], contributor_names: [], justification: "", benefit_amount: benefit, benefit_currency: benefit ? "NGN" : null,
  benefit_basis: null, cost_amount: null, cost_currency: null, cost_staff_days: null, cost_basis: null,
  starts_on: "2026-12-01", review_on: review, ends_on: "2027-03-31", status: "active", health, outcome_note: null,
  open_tasks: open, overdue_tasks: overdue, created_at: "2026-12-01T09:00:00Z", risks: [], assumptions: [], challenges: [], evidence: [],
});
const initiatives = [
  initiative(3, "Win three facility-management contracts in Abuja", "new_business", "on_track", "Abdul", "Grow recurring revenue", "45000000", "2026-12-27", 6, 0),
  initiative(4, "Cut invoice collection time to 30 days", "revenue_improvement", "at_risk", "Queen", "Improve cash flow", "12000000", "2026-12-24", 4, 2),
  initiative(5, "Partner with two solar installers for referrals", "strategic_partnership", "on_track", "Yusuf", "Grow recurring revenue", null, "2027-01-03", 3, 0),
  initiative(6, "Standardise site-visit reports", "operational_improvement", "failing", "Joy", "Deliver every project on time", null, "2026-12-23", 5, 3),
];
const kr = (id, title, status, progress) => ({ id, title, status, progress, start_value: 0, target_value: 100, current_value: progress, unit: null, note: null });
const objectives = [
  { id: "o1", quarter: "2026-Q4", title: "Grow recurring revenue", description: null, owner_id: null, owner_name: "Abdul", status: "active",
    key_results: [kr("k1", "Signed contracts", "on_track", 66), kr("k2", "Pipeline value", "at_risk", 48)], tasks_open: 9, tasks_done: 14, commitments: 0, decisions: 0 },
  { id: "o2", quarter: "2026-Q4", title: "Improve cash flow", description: null, owner_id: null, owner_name: "Queen", status: "active",
    key_results: [kr("k3", "Days sales outstanding", "off_track", 22), kr("k4", "Invoices chased weekly", "on_track", 80)], tasks_open: 5, tasks_done: 6, commitments: 0, decisions: 0 },
  { id: "o3", quarter: "2026-Q4", title: "Deliver every project on time", description: null, owner_id: null, owner_name: "Yusuf", status: "active",
    key_results: [kr("k5", "On-time milestones", "on_track", 85)], tasks_open: 11, tasks_done: 20, commitments: 0, decisions: 0 },
];
const sales = { summary: { waiting_approval: 7, approved_not_pushed: 2, to_validate: 3, researched_7d: 18, pushed_7d: 5, by_status: {}, by_priority: {} },
  settings: { enabled: true }, month_spent_usd: 23.4, month_cap_usd: 100, crm_configured: true, industries: [] };
const queue = [
  { id: "d1", capability_key: "strategy.propose", subject_name: null, risk: "medium", review_window: 2, title: "Bundle maintenance with solar installs", body: {
    title: "Bundle maintenance with solar installs", category: "growth_opportunity", objective_id: "o1", new_objective: null,
    justification: "Clients who buy installs ask for upkeep.", evidence: [], benefit: { amount: 8000000, currency: "NGN", basis: "4 contracts" },
    cost: { amount: 500000, currency: "NGN", basis: "materials", staff_days: 6 }, risks: [{ risk: "Capacity", mitigation: "Stagger visits" }],
    assumptions: [], challenges: [], lead_id: "u1", contributor_ids: [], tasks: [], starts_on: "2027-01-04", review_on: "2027-01-18", ends_on: "2027-03-31", metrics: [] }, rationale: null, created_at: iso(10, 50) },
  { id: "d2", capability_key: "instruction.item", subject_name: "Abdul", risk: "low", review_window: 1, title: "Visit the Wuse client", body: {}, rationale: null, created_at: iso(10, 45) },
];
const brief = {
  day: today, pending_proposals: 6, ai_available: true, month_spent_usd: 23.4, month_cap_usd: 100,
  sales: { enabled: true, waiting_approval: 7, approved_not_pushed: 2, to_validate: 3, researched_7d: 18, pushed_7d: 5, by_priority: {} },
  brief: {
    day: today, status: "ready", mode: "ai", runs: 1, cost_usd: 0.38, generated_at: iso(10, 31), reviewed_at: null, ai_note: null,
    headline: radarHeadline(),
    sections: [
      { key: "decisions", title: "Decisions for you", items: [
        { text: "Approve the permit renewal fee so the Lekki site can open on 6 January.", person: "Queen" },
        { text: "Choose between the two solar installers shortlisted for the referral partnership.", person: "Yusuf" } ] },
      { key: "overdue", title: "Overdue", items: [
        { text: "Client invoice follow-up for the Wuse project, 3 days late.", person: "Abdul" },
        { text: "Site-visit report template, 2 days late.", person: "Joy" } ] },
      { key: "risks", title: "Risks", items: [
        { text: "Two client deliveries depend on one vendor who has not confirmed dates.", person: null } ] },
      { key: "missed", title: "Missed check-ins", items: [ { text: "Has not answered 4 of 6 questions yet.", person: "Abdul" } ] },
      { key: "progress", title: "Progress", items: [
        { text: "Three facility-management proposals sent this week.", person: "Abdul" },
        { text: "Collections: NGN 4.2m received against invoices due this month.", person: "Queen" },
        { text: "Project milestone for the Garki office handed over on time.", person: "Yusuf" } ] },
    ],
    rules_sections: [ { key: "overdue", title: "Overdue tasks", items: [ { text: "#41 Wuse invoice follow-up", person: "Abdul" }, { text: "#52 Visit report template", person: "Joy" } ] } ],
  },
};
function radarHeadline() { return "Two client deliveries are at risk this week; the permit renewal needs your decision today."; }

const slot = { day: today, needed: true, reason: null, editable: true, log: null, files: [] };


const blankTask = {
  description: null, definition_of_done: null, hat_id: "h1", owner_id: "u-queen", owner_name: "Queen Okafor", effort_size: "medium", source: "founder",
  objective_id: null, objective_title: null, initiative_id: null, initiative_number: null, meeting_id: null, original_due_on: null, slip_count: 0,
  overdue: false, assigned_at: iso(9, 0), ack_due_at: null, ack_overdue: false, acknowledged_at: iso(9, 30), blocked_reason: null,
  blocked_by_user_id: null, blocked_by_name: null, pushback_reason: null, done_at: null, proof: null, verified_at: null, closed_reason: null,
};
const myTasks = [
  { ...blankTask, id: "t1", number: 41, title: "Send Wuse invoice reminder to Kano Logistics", hat_name: "Finance", state: "in_progress", priority: "high", due_on: today, overdue: false },
  { ...blankTask, id: "t2", number: 38, title: "Renew immigration permit for site engineer", hat_name: "Gov relations", state: "blocked", priority: "urgent", due_on: "2026-12-18", original_due_on: "2026-12-16", slip_count: 1, overdue: true, blocked_reason: "Waiting for passport scan" },
  { ...blankTask, id: "t3", number: 47, title: "Book auditor walkthrough for Q4 close", hat_name: "Finance", state: "assigned", priority: "normal", due_on: "2026-12-23", acknowledged_at: null, ack_due_at: iso(13, 0), initiative_id: "i1", initiative_number: 3 },
  { ...blankTask, id: "t4", number: 50, title: "Confirm vendor delivery window for Lekki site", hat_name: "Coordination", state: "acknowledged", priority: "low", due_on: "2026-12-24" },
];
const meetings = [
  { id: "m1", title: "Weekly ops review", held_on: "2026-12-19", kind: "internal", counterpart: null, attendees: ["Queen Okafor", "Abdul Bello"], summary: "Invoices and site deliveries.", created_by_name: "Bimad Founder", decisions: [], actions: [
    { task_id: "t1", number: 41, title: "Send Wuse invoice reminder", owner_name: "Queen Okafor", state: "in_progress", due_on: today },
    { task_id: "t9", number: 44, title: "Share site photos", owner_name: "Abdul Bello", state: "assigned", due_on: "2026-12-22" } ] },
  { id: "m2", title: "Kano Logistics account call", held_on: "2026-12-17", kind: "client", counterpart: "Kano Logistics", attendees: ["Queen Okafor"], summary: "Payment timing agreed.", created_by_name: "Queen Okafor", decisions: [], actions: [] },
];
const sheetItems = [
  { id: "si1", kind: "focus", text: "Close the Wuse invoice before 15:00; call Kano Logistics finance if no reply.", task_id: null, task_number: null, initiative_number: null, source: "ai", added_after_release: false },
  { id: "si2", kind: "task", text: "Renew immigration permit for site engineer", task_id: "t2", task_number: 38, initiative_number: null, source: "ai", added_after_release: false },
  { id: "si3", kind: "guidance", text: "Copy Bimad on any message to the auditors this week.", task_id: null, task_number: null, initiative_number: 3, source: "founder", added_after_release: true },
];
const posts = [
  { id: "p1", kind: "experience", title: "Customs desk now wants originals, not scans", body: "At Apapa today the customs desk refused scanned invoices. They want stamped originals from this week. Plan an extra day for clearance.", tags: ["logistics", "customs"],
    author_id: "u-queen", author_name: "Queen Okafor", status: "open", visibility: "everyone", unit_count: 0, created_at: iso(10, 5),
    comments: [{ id: "c1", author_name: "Abdul Bello", body: "Same at Tin Can last month.", created_at: iso(10, 40) }], files: [] },
  { id: "p2", kind: "happening", title: "Kano Logistics finance contact changed", body: "Mrs Adeyemi has moved to procurement; invoices now go to Mr Sule.", tags: ["clients"],
    author_id: "u-abdul", author_name: "Abdul Bello", status: "open", visibility: "everyone", unit_count: 1, created_at: iso(9, 15), comments: [], files: [] },
];


const detail4 = {
  ...initiatives[1], justification: "Average collection time is 58 days. Three clients pay late every month, which squeezes cash for site materials.",
  benefit_basis: "Cash released from 4 slow accounts", cost_amount: "150000", cost_currency: "NGN", cost_staff_days: "4", cost_basis: "Staff time for weekly calls",
  contributor_names: ["Abdul"],
  risks: [{ risk: "Clients push back on firmer terms", mitigation: "Offer a 2% early-payment discount" }],
  assumptions: ["Late payers are slow, not unable to pay"],
  challenges: [{ assumption: "Weekly reminders alone will cut collection time", evidence: "Kano Logistics ignored 5 reminders in November.", alternative: "Escalate to their finance director after 2 reminders." }],
  evidence: [{ type: "task", id: null, label: "#41 Wuse invoice follow-up" }],
  metrics: [
    { id: "m1", title: "Average days to collect", unit: "days", start_value: 58, current_value: 47, target_value: 30, status: "at_risk" },
    { id: "m2", title: "Clients on new terms", unit: "clients", start_value: 0, current_value: 3, target_value: 4, status: "on_track" },
  ],
  tasks: [
    { id: "t1", number: 41, title: "Send Wuse invoice reminder to Kano Logistics", owner_name: "Queen Okafor", state: "in_progress", due_on: today, overdue: false },
    { id: "t5", number: 39, title: "Draft new payment terms letter", owner_name: "Abdul Bello", state: "blocked", due_on: "2026-12-18", overdue: true },
  ],
};
const questions = [
  { id: "aq1", question: "What do I need to bring to a ministry visit?", status: "answered", mode: "library", created_at: iso(9, 10),
    answer: "Bring the company registration certificate, two passport photos, the signed cover letter and the receipt for the processing fee.",
    sources: [{ kind: "knowledge", id: "ku1", title: "Ministry visit checklist", snippet: "" }] },
  { id: "aq2", question: "How long does customs clearance take at Apapa now?", status: "pending", mode: "ai", created_at: iso(10, 20), answer: null, sources: [] },
  { id: "aq3", question: "Who approves petty cash above NGN 50,000?", status: "answered", mode: "ai", created_at: "2026-12-18T14:00:00Z",
    answer: "Bimad approves any petty cash above NGN 50,000. Queen records it in the expense sheet the same day.",
    sources: [{ kind: "decision", id: "dc1", title: "Petty cash limits (Nov 2026)", snippet: "" }, { kind: "knowledge", id: "ku2", title: "Expense recording", snippet: "" }] },
];
const unit = (id, kind, title, body, extra = {}) => ({ id, kind, title, body, what_happened: null, do_next_time: null, tags: [], status: "approved",
  proposed_by_name: "Queen Okafor", curated_by_name: "Joy", reject_reason: null, source_post_id: null, updated_at: "2026-12-15T10:00:00Z", ...extra });
const knowledge = [
  unit("ku1", "procedure", "Ministry visit checklist", "Registration certificate, two passport photos, signed cover letter, fee receipt.", { tags: ["government"] }),
  unit("ku3", "lesson", "Customs wants stamped originals", "Apapa customs now refuses scanned invoices.", { what_happened: "A shipment waited 2 extra days in December.", do_next_time: "Carry stamped originals and plan one extra day.", tags: ["logistics"] }),
  unit("ku2", "policy", "Expense recording", "Every expense is recorded in the expense sheet on the day it is paid.", { proposed_by_name: "Bimad Founder" }),
  unit("ku4", "contact", "Kano Logistics finance", "Invoices go to Mr Sule in finance; Mrs Adeyemi moved to procurement.", { proposed_by_name: "Abdul Bello" }),
];

const record = (id, section, title, more = {}) => ({ id, section, title, body: "", details: {}, answer: null, answered_at: null, created_by_name: "Bimad Founder", can_edit: true, created_at: iso(9, 0), updated_at: iso(9, 0), ...more });
const records = [
  record("r1", "confirmed_facts", "Afroshine is registered for VAT", { body: "The certificate is in the office safe." }),
  record("r2", "business_opportunities", "Solar for Eko Hotel", { details: { prospect: "Eko Hotel", amount: 4500000, currency: "NGN", deal_status: "Proposal sent" }, body: "They want a visit in January." }),
  record("r3", "strategic_recommendations", "Hire a second sales person", { body: "Abdul covers all of Lagos alone." }),
  record("r4", "open_questions", "Who signs client contracts?", { created_by_name: "Abdul Bello" }),
  record("r5", "open_questions", "Do we still sell cement?", { answer: "No, since 2025." }),
  record("r6", "employee_responsibilities", "Client coordination", { details: { person: "Queen", role: "Coordinator", authority: "May approve up to NGN 50,000" } }),
];
const recordAccess = [["u0", "Joy", false, false], ["u1", "Queen", true, false], ["u3", "Abdul", true, true]].map(([user_id, full_name, can_add, sensitive]) => ({ user_id, full_name, can_add, sensitive }));
const settings = {
  escalation_thresholds: { task_overdue: [1, 2, 4] }, kpi_targets: {}, current_phase: 1, ai_model: "claude-opus-5-5", ai_effort: "medium", brief_reruns_per_day: 3, corrections_from: "2027-02-22",
  _options: { ai_model: ["claude-opus-5-5"], ai_effort: ["medium"], kpi_labels: {} },
};

export function fixturesFor(who) {
  const common = {
    "/auth/me": who === "founder" ? founder : staff,
    "/availability/founder-leave": [],
    "/notifications": notifications,
    "/push": { configured: true, public_key: "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4" },
  };
  if (who === "founder") {
    return { ...common, "/records/access/me": { can_add: true, sensitive: true }, "/records": records, "/records/access": recordAccess, "/settings": settings, "/radar": radar, "/checkins/overview": overview, "/strategy/initiatives": initiatives, "/objectives": objectives,
      "/sales/summary": sales, "/queue": queue, "/brief": brief,
      "/strategy/initiatives/i4": detail4, "/ask/mine": questions, "/knowledge": knowledge, "/escalations": [
        { id: "e1", rule_key: "task_overdue", subject_name: "Abdul Bello", record_type: "task", record_id: "t5", level: 3, title: "#39 Draft new payment terms letter is 3 days overdue", detail: "Blocked: waiting for legal wording.", opened_at: "2026-12-18T09:00:00Z", raised_at: iso(7, 0), resolved_at: null, resolution: null },
        { id: "e2", rule_key: "checkin_missed", subject_name: "Joy Eze", record_type: null, record_id: null, level: 2, title: "Missed 2 check-ins this week", detail: null, opened_at: "2026-12-19T11:00:00Z", raised_at: iso(7, 0), resolved_at: null, resolution: null },
        { id: "e3", rule_key: "ack_overdue", subject_name: "Queen Okafor", record_type: "task", record_id: "t3", level: 1, title: "#47 Book auditor walkthrough not acknowledged", detail: "Assigned 4 working hours ago.", opened_at: iso(9, 0), raised_at: iso(13, 0), resolved_at: null, resolution: null },
        { id: "e4", rule_key: "log_missed", subject_name: "Yusuf Bello", record_type: null, record_id: null, level: 0, title: "Daily Log not sent yesterday", detail: null, opened_at: iso(7, 0), raised_at: iso(7, 0), resolved_at: null, resolution: null }],
      "/meetings": meetings, "/hub": posts, "/knowledge/gaps/open": [
        { id: "g1", question: "What is our policy on client site visits at weekends?", raised_by_name: "Abdul Bello", status: "open", created_at: iso(11, 0) }] };
  }
  return {
    ...common,
    "/checkins/today": checkin,
    "/instructions/today": { day: today, sheet: { id: "s1", day: today, status: "released", released_at: iso(11, 30), read_at: null, items: sheetItems } },
    "/tasks": myTasks, "/meetings": meetings, "/hub": posts, "/daily-log/mine": [],
    "/daily-log/today": { today: slot, previous: null, opens: "15:00", due: "18:00", tasks: [] },
  };
}
