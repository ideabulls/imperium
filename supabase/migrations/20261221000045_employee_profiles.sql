-- 0045 Employee profiles (Sprint S10, Bimad 2026-12-21).
-- One job-description profile per user, entered by Bimad and editable as
-- responsibilities change (every change is audited by the API service).
-- Responsibilities stay in core.hats / core.hat_assignments, now marked
-- primary or secondary. Employees send corrections through Company Context
-- as a 'profile_update' post that only Bimad sees and reviews.

create table core.employee_profiles (
  user_id uuid primary key references core.users (id),
  job_title text check (job_title is null or length(trim(job_title)) between 2 and 120),
  job_description text check (job_description is null or length(job_description) <= 8000),
  other_duties text check (other_duties is null or length(other_duties) <= 4000),
  -- [{"name": "Negotiation", "level": "expert"}, ...]
  skills jsonb not null default '[]' check (jsonb_typeof(skills) = 'array'),
  experience text check (experience is null or length(experience) <= 4000),
  years_in_role numeric(4, 1) check (years_in_role is null or years_in_role between 0 and 60),
  decision_authority text check (decision_authority is null or length(decision_authority) <= 2000),
  spend_limit numeric(14, 2) check (spend_limit is null or spend_limit >= 0),
  spend_currency char(3) check (spend_currency is null or spend_currency ~ '^[A-Z]{3}$'),
  -- ISO weekdays, 1 = Monday ... 7 = Sunday.
  working_days smallint[] not null default '{1,2,3,4,5}'
    check (cardinality(working_days) between 1 and 7 and working_days <@ '{1,2,3,4,5,6,7}'::smallint[]),
  start_time time not null default '08:00',
  end_time time not null default '18:00',
  reports_to uuid references core.users (id),
  may_direct uuid[] not null default '{}',
  outside_projects text[] not null default '{}',
  capacity_points int not null default 20 check (capacity_points between 1 and 200),
  -- Per-person overrides of the company kpi_targets setting, e.g. {"done_on_time": 85}.
  kpi_targets jsonb not null default '{}' check (jsonb_typeof(kpi_targets) = 'object'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  created_by uuid references core.users (id),
  updated_by uuid references core.users (id),
  check (end_time > start_time),
  check (reports_to is null or reports_to <> user_id),
  check (not (user_id = any (may_direct))),
  check ((spend_limit is null) = (spend_currency is null))
);
create trigger employee_profiles_touch before update on core.employee_profiles
  for each row execute function core.touch_updated_at();
alter table core.employee_profiles enable row level security;

-- Every user has a profile: existing users get a default one now (capacity 20,
-- Mon to Fri, 08:00 to 18:00) and new users get one when they are created.
insert into core.employee_profiles (user_id)
  select id from core.users
  on conflict (user_id) do nothing;

create or replace function core.create_default_profile()
returns trigger language plpgsql as $$
begin
  insert into core.employee_profiles (user_id, created_by) values (new.id, new.created_by)
    on conflict (user_id) do nothing;
  return new;
end $$;
create trigger users_default_profile after insert on core.users
  for each row execute function core.create_default_profile();

-- Primary or secondary responsibility. Existing assignments stay primary.
alter table core.hat_assignments
  add column weight text not null default 'primary'
    check (weight in ('primary', 'secondary'));

-- Weekly capacity in board load points; 20 when no profile exists.
create or replace function core.weekly_capacity(for_user uuid)
returns int language sql stable as $$
  select coalesce((select p.capacity_points from core.employee_profiles p where p.user_id = for_user), 20)
$$;

-- A company working day that is also on the person's own schedule and not
-- a full day of leave. Without a profile the company week applies.
create or replace function core.works_on(for_user uuid, d date)
returns boolean language sql stable as $$
  select core.is_working_day(d, for_user)
     and coalesce(
       (select extract(isodow from d)::smallint = any (p.working_days)
          from core.employee_profiles p where p.user_id = for_user),
       true)
$$;

-- Employee profile corrections ride on Company Context (no new module).
alter table knowledge.hub_posts drop constraint if exists hub_posts_kind_check;
alter table knowledge.hub_posts
  add constraint hub_posts_kind_check check (kind in (
    'context', 'happening', 'experience', 'idea', 'concern', 'discussion', 'lesson', 'question',
    'profile_update'));
alter table knowledge.hub_posts
  add column review_status text check (review_status in ('pending', 'approved', 'declined')),
  add column reviewed_by uuid references core.users (id),
  add column reviewed_at timestamptz,
  add column review_note text check (review_note is null or length(review_note) <= 1000);
-- A profile update is always private to Bimad and always carries a review state.
alter table knowledge.hub_posts
  add constraint hub_posts_profile_update_rules check (
    kind <> 'profile_update' or (visibility = 'bimad' and review_status is not null));
create index hub_posts_profile_pending on knowledge.hub_posts (created_at)
  where kind = 'profile_update' and review_status = 'pending';
