-- 0057 Email stage 2 (Bimad 2026-12-23): Daily Instructions and special
-- instructions by email. Every switch starts off; only Bimad turns them on.
create table ops.email_switches (
  key text primary key,
  is_on boolean not null default false,
  -- nothing that happened before this moment is emailed
  on_since timestamptz,
  -- 'automatic' only: while set, just this person receives automatic emails
  only_user_id uuid references core.users (id),
  changed_by uuid references core.users (id),
  changed_at timestamptz,
  check (not is_on or on_since is not null)
);
insert into ops.email_switches (key) values
  ('automatic'), ('daily_instructions'), ('special_instructions');

alter table ops.email_messages
  -- the in-app notifications this email covers; one email can join several
  add column notification_ids uuid[] not null default '{}',
  -- when it was put in line (again); retries and expiry count from here
  add column queued_at timestamptz not null default now(),
  add column next_attempt_at timestamptz not null default now();
create index email_messages_waiting on ops.email_messages (next_attempt_at)
  where status in ('waiting', 'sending');

-- One row per person. A row exists only once Bimad has written or approved the text.
create table work.special_instructions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references core.users (id),
  subject text not null check (length(subject) between 1 and 120),
  text text not null check (length(text) between 1 and 4000),
  source text not null default 'founder' check (source in ('founder', 'ai')),
  draft_id uuid references ai.drafts (id),
  created_by uuid not null references core.users (id),
  created_at timestamptz not null default now(),
  read_at timestamptz,
  unique (draft_id, user_id)
);
create index special_instructions_user on work.special_instructions (user_id, created_at desc);

alter table ops.email_switches enable row level security;
alter table work.special_instructions enable row level security;

-- Claude drafts special instructions inside its own small limit.
insert into core.settings (key, value) values ('email_monthly_cap_usd', '5')
on conflict (key) do nothing;
