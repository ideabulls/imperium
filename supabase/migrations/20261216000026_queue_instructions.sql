-- 0013 (AI core, v2 form) + 0026: the Verification Queue, Daily Instructions
-- with read receipts, follow-up questions and weekly commitments.

-- Every AI output waits here for Bimad (founder) before anyone sees it.
create table ai.drafts (
  id uuid primary key default gen_random_uuid(),
  capability_key text not null,
  subject_user_id uuid references core.users (id),
  record_type text,
  record_id uuid,
  risk ai.risk_level not null default 'medium',
  status ai.draft_status not null default 'draft',
  review_window smallint not null default 1 check (review_window between 1 and 3),
  title text not null,
  body jsonb not null,
  edited_body jsonb,
  rationale text,
  reject_reason text,
  decided_by uuid references core.users (id),
  decided_at timestamptz,
  expires_at timestamptz,
  created_at timestamptz not null default now()
);
create index drafts_pending on ai.drafts (review_window, created_at) where status = 'draft';

-- Approved Answer Library: approved answers reused for repeat questions (Sprint 8).
create table ai.approved_answers (
  id uuid primary key default gen_random_uuid(),
  question text not null,
  answer text not null,
  source_draft_id uuid references ai.drafts (id),
  status text not null default 'active' check (status in ('active', 'retired')),
  created_at timestamptz not null default now(),
  created_by uuid references core.users (id)
);

create table work.instruction_sheets (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references core.users (id),
  day date not null,
  status text not null default 'draft' check (status in ('draft', 'released')),
  released_at timestamptz,
  released_by uuid references core.users (id),
  read_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, day)
);
create trigger instruction_sheets_touch before update on work.instruction_sheets
  for each row execute function core.touch_updated_at();

create table work.instruction_items (
  id uuid primary key default gen_random_uuid(),
  sheet_id uuid not null references work.instruction_sheets (id) on delete cascade,
  kind text not null default 'guidance' check (kind in ('focus', 'task', 'guidance', 'question')),
  text text not null check (length(text) between 1 and 2000),
  task_id uuid references work.tasks (id),
  source text not null default 'founder' check (source in ('founder', 'ai')),
  draft_id uuid references ai.drafts (id),
  sort_order int not null default 0,
  added_after_release boolean not null default false,
  created_at timestamptz not null default now(),
  created_by uuid references core.users (id)
);
create index instruction_items_sheet on work.instruction_items (sheet_id, sort_order);

-- A question Bimad wants asked; it goes first in the person's next check-in.
create table work.followups (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references core.users (id),
  question text not null check (length(question) between 3 and 500),
  ask_on date not null,
  status text not null default 'pending'
    check (status in ('pending', 'asked', 'answered', 'cancelled')),
  checkin_item_id uuid references work.checkin_items (id),
  answer jsonb,
  answered_at timestamptz,
  task_id uuid references work.tasks (id),
  draft_id uuid references ai.drafts (id),
  created_at timestamptz not null default now(),
  created_by uuid references core.users (id)
);
create index followups_due on work.followups (user_id, ask_on) where status = 'pending';

create table work.weekly_commitments (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references core.users (id),
  week_start date not null check (extract(isodow from week_start) = 1),
  rank smallint not null check (rank between 1 and 3),
  outcome text not null check (length(outcome) between 3 and 300),
  objective_id uuid,
  status text not null default 'open' check (status in ('open', 'done', 'partly', 'missed')),
  close_note text,
  closed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, week_start, rank)
);
create trigger weekly_commitments_touch before update on work.weekly_commitments
  for each row execute function core.touch_updated_at();

alter table ai.drafts enable row level security;
alter table ai.approved_answers enable row level security;
alter table work.instruction_sheets enable row level security;
alter table work.instruction_items enable row level security;
alter table work.followups enable row level security;
alter table work.weekly_commitments enable row level security;
