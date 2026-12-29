-- 0062 Employee tasks from the year plan, and realignment (Strategic Planning stage 2,
-- Bimad 2026-12-29).
-- A proposal is a set of task changes that waits for Bimad: the tasks of one quarter
-- written from an approved plan, or a realignment after something urgent. Staff see
-- nothing of it. Approving an item creates or changes an ordinary task in work.tasks.
-- New columns are empty on every existing task; no existing row is changed.

create table work.task_proposals (
  id uuid primary key default gen_random_uuid(),
  kind text not null check (kind in ('quarter', 'realign')),
  plan_id uuid references work.plans (id),
  period text check (period ~ '^[0-9]{4}-Q[1-4]$'),
  status text not null default 'writing' check (status in (
    'writing', 'failed', 'pending', 'closed', 'replaced')),
  error text,
  -- quarter: Bimad's instructions. realign: what happened, in the words of who reported it
  request text check (length(request) <= 4000),
  about_id uuid references core.users (id),
  happens_on date,
  summary text,
  -- per person: what Claude could not cover, for Bimad
  notes jsonb not null default '[]' check (jsonb_typeof(notes) = 'array'),
  -- people whose tasks are still to be written
  waiting uuid[] not null default '{}',
  created_by uuid not null references core.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  decided_at timestamptz,
  check ((kind = 'quarter') = (period is not null)),
  check (kind <> 'quarter' or plan_id is not null),
  check (kind <> 'realign' or request is not null)
);
-- One open proposal per quarter.
create unique index task_proposals_open on work.task_proposals (period)
  where kind = 'quarter' and status in ('writing', 'failed', 'pending');
create index task_proposals_recent on work.task_proposals (kind, created_at desc);
create trigger task_proposals_touch before update on work.task_proposals
  for each row execute function core.touch_updated_at();

create table work.task_proposal_items (
  id uuid primary key default gen_random_uuid(),
  proposal_id uuid not null references work.task_proposals (id),
  action text not null check (action in ('new', 'change')),
  -- change: the task it changes. new: the task it became, once approved
  task_id uuid references work.tasks (id),
  owner_id uuid references core.users (id),
  plan_item_id uuid references work.plan_items (id),
  -- new: the whole task. change: only the fields that change
  content jsonb not null check (jsonb_typeof(content) = 'object'),
  original jsonb not null check (jsonb_typeof(original) = 'object'),
  -- change: the same fields as they were when it was proposed
  before jsonb check (jsonb_typeof(before) = 'object'),
  reason text check (length(reason) <= 1000),
  -- wording that may tell staff what only Bimad should know
  flags text[] not null default '{}',
  edited boolean not null default false,
  decision text not null default 'pending' check (decision in (
    'pending', 'approved', 'rejected', 'replaced')),
  note text check (length(note) <= 1000),
  decided_by uuid references core.users (id),
  decided_at timestamptz,
  -- not now(): tasks written together keep their order
  created_at timestamptz not null default clock_timestamp(),
  updated_at timestamptz not null default now(),
  check (action <> 'change' or (task_id is not null and before is not null)),
  check (action <> 'new' or (task_id is not null) = (decision = 'approved')),
  check (decision in ('pending', 'replaced') or (decided_by is not null and decided_at is not null))
);
create index task_proposal_items_of on work.task_proposal_items (proposal_id, decision);
-- A proposal says one thing about a task, and a task comes from one item.
create unique index task_proposal_items_task on work.task_proposal_items (proposal_id, task_id)
  where task_id is not null and decision <> 'replaced';
create trigger task_proposal_items_touch before update on work.task_proposal_items
  for each row execute function core.touch_updated_at();

-- What Bimad decided stays as decided.
create or replace function work.lock_task_proposal_item() returns trigger language plpgsql as $$
begin
  if old.decision <> 'pending' then
    raise exception 'a decided task change is locked';
  end if;
  return new;
end $$;
create trigger task_proposal_items_lock before update on work.task_proposal_items
  for each row execute function work.lock_task_proposal_item();

alter table work.task_proposals enable row level security;
alter table work.task_proposal_items enable row level security;

alter table work.tasks
  add column starts_on date,
  add column country text,
  add column division text,
  -- the objective it serves, in words its owner may read
  add column supports text,
  add column kpi text,
  add column kpi_target text,
  -- what it depends on or needs from others
  add column needs text,
  add column progress_pct smallint not null default 0 check (progress_pct between 0 and 100),
  add column plan_item_id uuid references work.plan_items (id),
  -- unique: an approval sent twice can never create the task twice
  add column proposal_item_id uuid unique references work.task_proposal_items (id);
create index tasks_plan_item on work.tasks (plan_item_id) where plan_item_id is not null;

-- Evidence for a task is a Daily Log attachment that names it, so the same storage,
-- permissions and monthly archive apply.
alter table work.daily_log_files add column task_id uuid references work.tasks (id);
create index daily_log_files_task on work.daily_log_files (task_id) where task_id is not null;
