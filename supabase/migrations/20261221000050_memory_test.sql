-- 0050 The memory test (Intelligence Maturity Monitor part 3, Bimad 2026-12-21).
-- A bank of 30 questions with verified answers, and what Imperium answered.
-- Test answers live only here: they never become questions, gaps, drafts or
-- approved answers, and only Bimad sees them.
create table knowledge.test_questions (
  id uuid primary key default gen_random_uuid(),
  number int generated always as identity,
  topic text not null check (topic in ('employees', 'responsibilities', 'customers', 'vendors',
    'finance', 'operations', 'projects', 'procedures', 'decisions', 'lessons')),
  question text not null check (length(trim(question)) between 5 and 500),
  expected_answer text check (length(expected_answer) <= 2000),
  -- words an answer must contain to be marked correct in advance
  key_terms text[] not null default '{}' check (cardinality(key_terms) <= 8),
  -- the record that proves the answer; none means the company has no record yet
  record_kind text check (record_kind in ('knowledge', 'decision', 'area')),
  record_id uuid,
  status text not null default 'draft' check (status in ('draft', 'approved', 'retired')),
  drafted_by uuid references core.users (id),
  approved_by uuid references core.users (id),
  confirmed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check ((record_kind is null) = (record_id is null)),
  check (status <> 'approved' or confirmed_at is not null),
  check (status <> 'approved' or record_id is null
         or (length(trim(coalesce(expected_answer, ''))) > 0 and cardinality(key_terms) > 0))
);
create trigger test_questions_touch before update on knowledge.test_questions
  for each row execute function core.touch_updated_at();

-- One row per question per run. The question is copied, so later edits to the
-- bank never change an old result.
create table knowledge.test_results (
  id uuid primary key default gen_random_uuid(),
  run_id uuid not null,
  run_label text not null,
  run_started_at timestamptz not null default now(),
  question_id uuid not null references knowledge.test_questions (id),
  topic text not null,
  question text not null,
  expected_answer text,
  key_terms text[] not null default '{}',
  record_title text,
  status text not null default 'waiting' check (status in ('waiting', 'answered', 'failed')),
  -- place of the right record among the records Imperium was given; null = not found
  rank int,
  mode text check (mode in ('library', 'ai', 'none')),
  knows boolean,
  answer text,
  error text,
  cost_usd_micros int not null default 0,
  answered_at timestamptz,
  suggested text check (suggested in ('correct', 'incorrect', 'unsupported', 'outdated',
    'retrieval_failure', 'coverage_gap')),
  mark text check (mark in ('correct', 'incorrect', 'unsupported', 'outdated',
    'retrieval_failure', 'coverage_gap')),
  note text check (length(note) <= 1000),
  marked_at timestamptz,
  unique (run_id, question_id),
  check (mark is null or status = 'answered')
);
create index test_results_run on knowledge.test_results (run_started_at desc);

alter table knowledge.test_questions enable row level security;
alter table knowledge.test_results enable row level security;

-- Looks every morning whether today is day 1, 30, 60 or 90.
insert into ops.schedules (key, description, days, at_time, job_kind) values
  ('memory_test', 'Full memory test on days 1, 30, 60 and 90',
   '{mon,tue,wed,thu,fri,sat,sun}', '06:00', 'memory.schedule')
on conflict (key) do nothing;
