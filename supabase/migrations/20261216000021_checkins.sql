-- 0021-0023 check-in: question bank, daily check-ins with their items and
-- answers, and the optional end-of-day pulse (architecture v2).
create type work.answer_type as enum ('text', 'number', 'money', 'date', 'yes_no', 'choice', 'status');
create type work.question_kind as enum ('core', 'standing', 'week_start', 'mid_week', 'week_close', 'priority', 'follow_up', 'probe');
create type work.checkin_status as enum ('open', 'submitted', 'missed', 'skipped');

create table work.question_bank (
  id uuid primary key default gen_random_uuid(),
  hat_id uuid references core.hats (id),
  kind work.question_kind not null default 'core',
  prompt text not null,
  answer_type work.answer_type not null default 'text',
  choices text[],
  sort_order int not null default 0,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  created_by uuid references core.users (id),
  check (kind <> 'core' or hat_id is not null)
);
create trigger question_bank_touch before update on work.question_bank
  for each row execute function core.touch_updated_at();

create table work.checkins (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references core.users (id),
  day date not null,
  status work.checkin_status not null default 'open',
  submitted_at timestamptz,
  late boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, day)
);
create index checkins_day on work.checkins (day, status);
create trigger checkins_touch before update on work.checkins
  for each row execute function core.touch_updated_at();

-- One row per question asked; the answer lives on the item.
create table work.checkin_items (
  id uuid primary key default gen_random_uuid(),
  checkin_id uuid not null references work.checkins (id) on delete cascade,
  question_id uuid references work.question_bank (id),
  hat_id uuid references core.hats (id),
  kind work.question_kind not null,
  prompt text not null,
  answer_type work.answer_type not null default 'text',
  choices text[],
  ref_type text,
  ref_id uuid,
  prefill jsonb,
  sort_order int not null default 0,
  answer jsonb,
  answered_at timestamptz,
  created_at timestamptz not null default now()
);
create index checkin_items_checkin on work.checkin_items (checkin_id, sort_order);
create index checkin_items_question on work.checkin_items (question_id, created_at desc);

create table work.pulses (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references core.users (id),
  day date not null,
  moved text,
  blocked text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, day)
);
create trigger pulses_touch before update on work.pulses
  for each row execute function core.touch_updated_at();

alter table work.question_bank enable row level security;
alter table work.checkins enable row level security;
alter table work.checkin_items enable row level security;
alter table work.pulses enable row level security;

-- Starting question bank (consolidated design, section G).
insert into work.question_bank (hat_id, prompt, answer_type, sort_order)
select h.id, q.prompt, q.answer_type::work.answer_type, q.sort_order
  from (values
    ('coordination', 'Which handoffs between colleagues are waiting, and on whom?', 'text', 1),
    ('coordination', 'Which client or vendor commitments fall due in the next 3 days?', 'text', 2),
    ('finance', 'Which invoices remain unpaid? Give amount, currency and days overdue.', 'text', 1),
    ('finance', 'What payments are due in the next 7 days, and is the money available?', 'text', 2),
    ('finance', 'What money was received yesterday?', 'text', 3),
    ('government', 'Which government matters (filings, permits, immigration) need follow-up, with which office, by when?', 'text', 1),
    ('knowledge', 'What new decisions, documents or lessons need capturing?', 'text', 1),
    ('knowledge', 'Which knowledge items are waiting for approval?', 'text', 2),
    ('events', 'For each event in the next 30 days: what is confirmed, what is open, and what is the next deadline?', 'text', 1),
    ('administration', 'Which admin requests are pending, oldest first?', 'text', 1),
    ('sales', 'Which customer meetings did you complete yesterday, and what was the outcome?', 'text', 1),
    ('sales', 'Which opportunities close within 30 days? Give value and next step.', 'text', 2),
    ('sales', 'Which proposals are waiting for a response?', 'text', 3),
    ('client_visits', 'Which visits are planned this week?', 'text', 1),
    ('client_visits', 'What follow-ups do you owe from recent visits?', 'text', 2),
    ('project_management', 'For each active project: on track, at risk or late?', 'text', 1),
    ('project_management', 'Which milestones fall due in the next 7 days?', 'text', 2),
    ('delivery', 'What was delivered yesterday?', 'text', 1),
    ('delivery', 'Which client sign-offs are pending?', 'text', 2),
    ('development', 'What did you finish yesterday?', 'text', 1),
    ('development', 'What is in progress, and what is blocked?', 'text', 2),
    ('systems', 'Any outages or incidents since your last check-in?', 'text', 1),
    ('systems', 'Which access or system requests are pending?', 'text', 2)
  ) as q(hat_key, prompt, answer_type, sort_order)
  join core.hats h on h.key = q.hat_key;

insert into work.question_bank (kind, prompt, answer_type, sort_order) values
  ('standing', 'What is blocking you, and who can unblock it?', 'text', 1),
  ('standing', 'What do you need from Bimad?', 'text', 2),
  ('week_start', 'What are your top 3 outcomes for this week? Link each to an objective if you can.', 'text', 1),
  ('week_start', 'Any known risks, travel or absence this week?', 'text', 2),
  ('mid_week', 'Are your three outcomes for this week on track? If not, which one and why?', 'text', 1),
  ('week_close', 'For each of your three outcomes this week: done, partly done or missed, and why?', 'text', 1),
  ('week_close', 'What did you learn this week that others should know?', 'text', 2);
