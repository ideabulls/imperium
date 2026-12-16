-- 0020 organisation: hats (responsibility areas), backups, holidays, leave,
-- founder leave, presence and weekly company priorities (architecture v2).
create type core.leave_kind as enum ('annual', 'casual', 'sick', 'travel', 'field_day');
create type core.half_day as enum ('morning', 'afternoon');

create table core.hats (
  id uuid primary key default gen_random_uuid(),
  key text not null unique,
  name text not null,
  description text,
  status text not null default 'active' check (status in ('active', 'archived')),
  sort_order int not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  created_by uuid references core.users (id)
);
create trigger hats_touch before update on core.hats
  for each row execute function core.touch_updated_at();

-- One owner and one backup per hat at any time; history kept by date range.
create table core.hat_assignments (
  id uuid primary key default gen_random_uuid(),
  hat_id uuid not null references core.hats (id),
  owner_id uuid not null references core.users (id),
  backup_id uuid references core.users (id),
  starts_on date not null default current_date,
  ends_on date,
  created_at timestamptz not null default now(),
  created_by uuid references core.users (id),
  check (backup_id is null or backup_id <> owner_id),
  check (ends_on is null or ends_on >= starts_on)
);
create unique index hat_assignments_current on core.hat_assignments (hat_id) where ends_on is null;

create table core.holidays (
  id uuid primary key default gen_random_uuid(),
  day date not null unique,
  name text not null,
  created_at timestamptz not null default now(),
  created_by uuid references core.users (id)
);

create table core.leave_entries (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references core.users (id),
  kind core.leave_kind not null,
  starts_on date not null,
  ends_on date not null,
  half_day core.half_day,
  note text,
  status text not null default 'active' check (status in ('active', 'cancelled')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  created_by uuid references core.users (id),
  check (ends_on >= starts_on),
  check (half_day is null or starts_on = ends_on)
);
create index leave_entries_user on core.leave_entries (user_id, starts_on, ends_on) where status = 'active';
create trigger leave_touch before update on core.leave_entries
  for each row execute function core.touch_updated_at();

-- While active: banner for all staff, release idle, latency clocks paused.
create table core.founder_leave (
  id uuid primary key default gen_random_uuid(),
  starts_on date not null,
  ends_on date not null,
  note text,
  status text not null default 'active' check (status in ('active', 'cancelled')),
  created_at timestamptz not null default now(),
  created_by uuid references core.users (id),
  check (ends_on >= starts_on)
);

create table core.user_presence (
  user_id uuid primary key references core.users (id),
  last_seen_at timestamptz not null default now()
);

create table core.company_priorities (
  id uuid primary key default gen_random_uuid(),
  week_start date not null check (extract(isodow from week_start) = 1),
  rank smallint not null check (rank between 1 and 3),
  title text not null,
  question_hint text,
  status text not null default 'active' check (status in ('active', 'removed')),
  created_at timestamptz not null default now(),
  created_by uuid references core.users (id),
  unique (week_start, rank)
);

-- The one working-day function used by the scheduler, escalation clocks, KPIs
-- and the question engine. Mon-Fri only, minus holidays, minus the person's
-- full-day leave when a user is given.
create or replace function core.is_working_day(d date, for_user uuid default null)
returns boolean language sql stable as $$
  select extract(isodow from d) between 1 and 5
     and not exists (select 1 from core.holidays h where h.day = d)
     and (for_user is null or not exists (
          select 1 from core.leave_entries l
           where l.user_id = for_user and l.status = 'active'
             and d between l.starts_on and l.ends_on
             and l.half_day is null))
$$;

-- Working days strictly after "from_day" up to and including "to_day".
create or replace function core.working_days_between(from_day date, to_day date, for_user uuid default null)
returns int language sql stable as $$
  select count(*)::int
    from generate_series(from_day + 1, to_day, interval '1 day') g(d)
   where core.is_working_day(g.d::date, for_user)
$$;

create or replace function core.founder_on_leave(d date default (now() at time zone 'Africa/Lagos')::date)
returns boolean language sql stable as $$
  select exists (select 1 from core.founder_leave f
                  where f.status = 'active' and d between f.starts_on and f.ends_on)
$$;

-- Hat questions go to the backup while the owner is away.
create or replace function core.hat_responder(hat uuid, d date)
returns uuid language sql stable as $$
  select case
           when core.is_working_day(d, a.owner_id) or not core.is_working_day(d) then a.owner_id
           else coalesce(a.backup_id, a.owner_id)
         end
    from core.hat_assignments a
   where a.hat_id = hat and a.starts_on <= d and (a.ends_on is null or a.ends_on >= d)
   order by a.starts_on desc
   limit 1
$$;

alter table core.hats enable row level security;
alter table core.hat_assignments enable row level security;
alter table core.holidays enable row level security;
alter table core.leave_entries enable row level security;
alter table core.founder_leave enable row level security;
alter table core.user_presence enable row level security;
alter table core.company_priorities enable row level security;

-- The twelve hats from the consolidated design. Owners are assigned in the app.
insert into core.hats (key, name, sort_order) values
  ('coordination', 'Coordination', 1),
  ('finance', 'Finance and accounting', 2),
  ('government', 'Government relations', 3),
  ('knowledge', 'Knowledge management', 4),
  ('events', 'Events', 5),
  ('administration', 'Administration', 6),
  ('sales', 'Business development and sales', 7),
  ('client_visits', 'Client visits', 8),
  ('project_management', 'Project management', 9),
  ('delivery', 'Delivery', 10),
  ('development', 'Development', 11),
  ('systems', 'Systems', 12);
