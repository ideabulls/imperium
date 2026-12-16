-- 0024 tasks and accountability (v1 0016 with the v2 changes 0024/0025).
-- States: suggested > approved > assigned > acknowledged > in_progress/blocked
-- > done > verified; pushed_back and cancelled on the side.
create type work.task_state as enum (
  'suggested', 'approved', 'assigned', 'acknowledged', 'pushed_back',
  'in_progress', 'blocked', 'done', 'verified', 'cancelled');
create type work.task_priority as enum ('low', 'normal', 'high', 'urgent');
create type work.effort_size as enum ('small', 'medium', 'large');

create sequence work.task_number_seq;

create table work.tasks (
  id uuid primary key default gen_random_uuid(),
  number int not null unique default nextval('work.task_number_seq'),
  title text not null check (length(title) between 3 and 200),
  description text,
  definition_of_done text,
  hat_id uuid references core.hats (id),
  owner_id uuid references core.users (id),
  state work.task_state not null default 'assigned',
  priority work.task_priority not null default 'normal',
  effort_size work.effort_size,
  source text not null default 'founder'
    check (source in ('founder', 'checkin', 'meeting', 'ai', 'import')),
  objective_id uuid,
  due_on date,
  original_due_on date,
  slip_count int not null default 0,
  assigned_at timestamptz,
  ack_due_at timestamptz,
  acknowledged_at timestamptz,
  started_at timestamptz,
  blocked_at timestamptz,
  blocked_reason text,
  blocked_by_user_id uuid references core.users (id),
  pushback_reason text,
  done_at timestamptz,
  proof text,
  verified_at timestamptz,
  verified_by uuid references core.users (id),
  closed_reason text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  created_by uuid references core.users (id),
  check (state in ('suggested', 'approved', 'cancelled') or owner_id is not null),
  check (state not in ('done', 'verified') or proof is not null),
  check (state <> 'blocked' or blocked_reason is not null)
);
create index tasks_owner_open on work.tasks (owner_id, state)
  where state not in ('verified', 'cancelled');
create index tasks_due on work.tasks (due_on) where state not in ('done', 'verified', 'cancelled');
create trigger tasks_touch before update on work.tasks
  for each row execute function core.touch_updated_at();

create table work.task_events (
  id uuid primary key default gen_random_uuid(),
  task_id uuid not null references work.tasks (id) on delete cascade,
  actor_id uuid references core.users (id),
  kind text not null,
  from_state work.task_state,
  to_state work.task_state,
  note text,
  data jsonb,
  created_at timestamptz not null default now()
);
create index task_events_task on work.task_events (task_id, created_at);

alter table work.tasks enable row level security;
alter table work.task_events enable row level security;

-- Adds working hours (Mon-Fri 08:00-18:00 WAT, minus holidays and the
-- person's leave) to a moment. Used for the 2-working-hour acknowledge clock
-- and later by the escalation engine.
create or replace function core.add_working_hours(start_at timestamptz, hours numeric, for_user uuid default null)
returns timestamptz language plpgsql stable as $$
declare
  t timestamp := start_at at time zone 'Africa/Lagos';
  remaining interval := make_interval(secs => hours * 3600);
  day_start timestamp;
  day_end timestamp;
  avail interval;
  guard int := 0;
begin
  loop
    guard := guard + 1;
    if guard > 400 then
      raise exception 'add_working_hours: no working day found';
    end if;
    day_start := date_trunc('day', t) + interval '8 hours';
    day_end := date_trunc('day', t) + interval '18 hours';
    if core.is_working_day(t::date, for_user) and t < day_end then
      if t < day_start then
        t := day_start;
      end if;
      avail := day_end - t;
      if remaining <= avail then
        return (t + remaining) at time zone 'Africa/Lagos';
      end if;
      remaining := remaining - avail;
    end if;
    t := date_trunc('day', t) + interval '1 day' + interval '8 hours';
  end loop;
end;
$$;

insert into core.settings (key, value) values
  ('task_ack_working_hours', '2'),
  ('task_auto_verify', 'false')
on conflict (key) do nothing;
