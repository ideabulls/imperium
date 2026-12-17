-- 0033-0035: quarterly objectives with key results, meeting memory with the
-- close-meeting form, and the Decision Log. Tasks and weekly commitments link
-- to objectives; meeting actions become suggested tasks for Bimad to approve.
create table work.objectives (
  id uuid primary key default gen_random_uuid(),
  quarter text not null check (quarter ~ '^[0-9]{4}-Q[1-4]$'),
  title text not null check (length(title) between 3 and 200),
  description text,
  owner_id uuid references core.users (id),
  status text not null default 'active' check (status in ('active', 'done', 'dropped')),
  sort_order int not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  created_by uuid references core.users (id)
);
create trigger objectives_touch before update on work.objectives
  for each row execute function core.touch_updated_at();

create table work.key_results (
  id uuid primary key default gen_random_uuid(),
  objective_id uuid not null references work.objectives (id) on delete cascade,
  title text not null check (length(title) between 3 and 200),
  start_value numeric not null default 0,
  target_value numeric,
  current_value numeric,
  unit text,
  status text not null default 'on_track' check (status in ('on_track', 'at_risk', 'off_track', 'done')),
  note text,
  sort_order int not null default 0,
  updated_at timestamptz not null default now(),
  updated_by uuid references core.users (id)
);

alter table work.tasks
  add constraint tasks_objective_fk foreign key (objective_id) references work.objectives (id);
alter table work.weekly_commitments
  add constraint commitments_objective_fk foreign key (objective_id) references work.objectives (id);

create table work.meetings (
  id uuid primary key default gen_random_uuid(),
  title text not null check (length(title) between 3 and 200),
  held_on date not null,
  kind text not null default 'internal' check (kind in ('internal', 'client', 'vendor', 'government', 'other')),
  counterpart text,
  attendee_ids uuid[] not null default '{}',
  summary text,
  objective_id uuid references work.objectives (id),
  created_at timestamptz not null default now(),
  created_by uuid references core.users (id)
);
create index meetings_held on work.meetings (held_on desc);

alter table work.tasks add column meeting_id uuid references work.meetings (id);

create table work.decisions (
  id uuid primary key default gen_random_uuid(),
  title text not null check (length(title) between 3 and 200),
  decision text not null,
  reason text,
  decided_on date not null,
  status text not null default 'active' check (status in ('proposed', 'active', 'reversed', 'rejected')),
  meeting_id uuid references work.meetings (id),
  objective_id uuid references work.objectives (id),
  revisit_on date,
  confirmed_by uuid references core.users (id),
  confirmed_at timestamptz,
  reversed_reason text,
  created_at timestamptz not null default now(),
  created_by uuid references core.users (id)
);
create index decisions_day on work.decisions (decided_on desc);

alter table work.objectives enable row level security;
alter table work.key_results enable row level security;
alter table work.meetings enable row level security;
alter table work.decisions enable row level security;
