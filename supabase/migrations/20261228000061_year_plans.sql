-- 0061 Year plans (Strategic Planning stage 1, Bimad 2026-12-28).
-- A plan is one version of a year's strategy: the year, its halves and quarters, and
-- under each the lines by country and division. Claude writes a draft; only Bimad sees
-- it. Approval locks the version: the database refuses any later change to its content.
-- New tables only. Objectives, strategies and tasks that already exist are not touched,
-- and an approved plan creates no task (that is stage 2).

-- What Bimad states for planning: targets Bimad approved, and confirmed amounts. A change
-- closes the old row and adds a new one, so earlier values stay readable.
create table work.plan_figures (
  id uuid primary key default gen_random_uuid(),
  year int not null check (year between 2020 and 2100),
  key text not null check (key in (
    'revenue_target', 'profit_target',
    'last_year_revenue', 'last_year_project_costs', 'monthly_operating_costs')),
  -- '2027', or '2027-Q1' for a quarter's target
  period text not null check (period ~ '^[0-9]{4}(-Q[1-4])?$'),
  amount numeric(16, 2) not null check (amount >= 0),
  currency char(3) not null default 'USD' check (currency ~ '^[A-Z]{3}$'),
  note text check (length(note) <= 500),
  created_by uuid not null references core.users (id),
  created_at timestamptz not null default now(),
  replaced_at timestamptz
);
create unique index plan_figures_current on work.plan_figures (year, key, period)
  where replaced_at is null;

create table work.plans (
  id uuid primary key default gen_random_uuid(),
  year int not null check (year between 2020 and 2100),
  scope text not null default 'company' check (scope = 'company'),
  -- given when the draft is ready, so a failed run uses no number
  version int check (version > 0),
  status text not null default 'draft' check (status in (
    'draft', 'failed', 'pending_approval', 'approved', 'active', 'superseded', 'rejected')),
  based_on uuid references work.plans (id),
  reason text check (length(reason) <= 1000),
  instructions text check (length(instructions) <= 4000),
  error text,
  -- the figures, team and markets the draft was written from
  snapshot jsonb not null default '{}' check (jsonb_typeof(snapshot) = 'object'),
  -- the records Claude read, as they were then; never sent to the browser
  source_pack jsonb,
  scenarios jsonb not null default '[]' check (jsonb_typeof(scenarios) = 'array'),
  questions jsonb not null default '[]' check (jsonb_typeof(questions) = 'array'),
  contradictions jsonb not null default '[]' check (jsonb_typeof(contradictions) = 'array'),
  created_by uuid not null references core.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  effective_on date,
  decided_by uuid references core.users (id),
  decided_at timestamptz,
  decision_note text check (length(decision_note) <= 2000),
  -- {"approved": [item ids], "rejected": [...], "edited": [...]}
  decision jsonb,
  activated_at timestamptz,
  superseded_at timestamptz,
  unique (year, scope, version),
  check (version is not null or status in ('draft', 'failed')),
  check (status not in ('approved', 'active')
         or (decided_by is not null and decided_at is not null and effective_on is not null))
);
-- One version in force, one approved and waiting for its date, and one being written.
create unique index plans_one_active on work.plans (year, scope) where status = 'active';
create unique index plans_one_waiting on work.plans (year, scope) where status = 'approved';
create unique index plans_one_writing on work.plans (year, scope) where status = 'draft';
create trigger plans_touch before update on work.plans
  for each row execute function core.touch_updated_at();

create table work.plan_items (
  id uuid primary key default gen_random_uuid(),
  plan_id uuid not null references work.plans (id),
  -- the same in every version, so versions can be compared
  item_key uuid not null default gen_random_uuid(),
  parent_id uuid references work.plan_items (id),
  -- strategy: the whole period; line: one country and division in that period
  kind text not null check (kind in ('strategy', 'line')),
  period text not null check (period ~ '^[0-9]{4}(-(H[12]|Q[1-4]))?$'),
  country text,
  division text,
  owner_id uuid references core.users (id),
  content jsonb not null check (jsonb_typeof(content) = 'object'),
  -- what Claude wrote; content differs from it once Bimad edits
  original jsonb not null check (jsonb_typeof(original) = 'object'),
  original_owner_id uuid references core.users (id),
  edited boolean not null default false,
  -- wordings replaced by an edit or a rewrite, oldest first
  earlier jsonb not null default '[]' check (jsonb_typeof(earlier) = 'array'),
  decision text not null default 'pending' check (decision in ('pending', 'approved', 'rejected')),
  note text check (length(note) <= 1000),
  updated_at timestamptz not null default now(),
  unique (plan_id, item_key),
  check ((kind = 'line') = (country is not null and division is not null))
);
create unique index plan_items_slot on work.plan_items
  (plan_id, period, coalesce(country, ''), coalesce(division, ''));
create index plan_items_parent on work.plan_items (parent_id);
create trigger plan_items_touch before update on work.plan_items
  for each row execute function core.touch_updated_at();

-- A decided version never changes again, except to come into force or be replaced.
create or replace function work.lock_plan() returns trigger language plpgsql as $$
declare
  moves constant text[] := array['status', 'activated_at', 'superseded_at', 'updated_at'];
begin
  if tg_op = 'DELETE' then
    raise exception 'plan versions are kept';
  end if;
  if old.status in ('approved', 'active', 'superseded', 'rejected') then
    if to_jsonb(new) - moves <> to_jsonb(old) - moves then
      raise exception 'plan version is locked';
    end if;
    if new.status <> old.status
       and (old.status, new.status) not in
           (('approved', 'active'), ('approved', 'superseded'), ('active', 'superseded')) then
      raise exception 'a % plan cannot become %', old.status, new.status;
    end if;
  end if;
  return new;
end $$;
create trigger plans_lock before update or delete on work.plans
  for each row execute function work.lock_plan();

create or replace function work.lock_plan_item() returns trigger language plpgsql as $$
begin
  if exists (select 1 from work.plans p
              where p.id in (case when tg_op <> 'INSERT' then old.plan_id end,
                             case when tg_op <> 'DELETE' then new.plan_id end)
                and p.status not in ('draft', 'pending_approval')) then
    raise exception 'plan version is locked';
  end if;
  return case when tg_op = 'DELETE' then old else new end;
end $$;
create trigger plan_items_lock before insert or update or delete on work.plan_items
  for each row execute function work.lock_plan_item();

alter table work.plan_figures enable row level security;
alter table work.plans enable row level security;
alter table work.plan_items enable row level security;

insert into core.settings (key, value) values
  ('plan_markets', '{
     "countries": ["Nigeria", "South Africa", "Uzbekistan"],
     "divisions": [
       {"key": "infrastructure", "name": "IT Infrastructure and ELV"},
       {"key": "software", "name": "Enterprise Software and AI"}]
   }'),
  -- people Bimad wants in the plan, to compare with the accounts that exist
  ('plan_people', '[]')
on conflict (key) do nothing;

-- An approved version comes into force on its date.
insert into ops.schedules (key, description, days, at_time, job_kind) values
  ('plan_activate', 'Bring an approved year plan into force on its date',
   '{mon,tue,wed,thu,fri,sat,sun}', '00:05', 'plan.activate')
on conflict (key) do nothing;
