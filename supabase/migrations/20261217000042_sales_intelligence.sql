-- Sales Intelligence: evidence-first research of Nigerian B2B prospects.
-- Flow: candidate -> researched (evidence + contacts) -> scored by fixed rules ->
-- Bimad approves in the Queue -> pushed to the Operaplex Database Pool as JoyV ->
-- Joy validates. Scores are computed in code from the evidence, never by the model.
create schema if not exists sales;

create table sales.companies (
  id uuid primary key default gen_random_uuid(),
  name text not null check (length(name) between 2 and 200),
  name_key text not null,
  domain text,
  website text,
  industry text,
  location text,
  country text not null default 'Nigeria',
  profile text,
  industry_fit text check (industry_fit in ('target', 'adjacent', 'none')),
  scale_band text check (scale_band in ('large', 'medium', 'small', 'unknown')),
  sites_band text check (sites_band in ('many', 'several', 'single', 'unknown')),
  unverified_notes text,
  status text not null default 'candidate' check (status in (
    'candidate', 'queued', 'researching', 'researched', 'pending_approval', 'approved',
    'rejected', 'pushed', 'validated', 'duplicate', 'in_crm', 'do_not_contact', 'failed')),
  source text not null default 'manual' check (source in ('manual', 'discovery', 'crm_pool')),
  discovery_url text,
  added_by uuid references core.users (id),
  research_count int not null default 0,
  last_researched_at timestamptz,
  fit int,
  intent int,
  combined int,
  priority text check (priority in ('A', 'B', 'C', 'D')),
  score_detail jsonb,
  requirements jsonb not null default '[]',
  products text[] not null default '{}',
  next_action text,
  flags text[] not null default '{}',
  draft_id uuid references ai.drafts (id),
  reject_reason text,
  approved_at timestamptz,
  pushed_at timestamptz,
  crm_note text,
  validated_at timestamptz,
  validated_by uuid references core.users (id),
  duplicate_of uuid references sales.companies (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create unique index companies_domain on sales.companies (domain)
  where domain is not null and status <> 'duplicate';
create index companies_name_key on sales.companies (name_key);
create index companies_status on sales.companies (status, updated_at desc);
create trigger companies_touch before update on sales.companies
  for each row execute function core.touch_updated_at();

create table sales.research_runs (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references sales.companies (id) on delete cascade,
  mode text not null check (mode in ('live', 'batch')),
  batch_id uuid,
  status text not null default 'queued'
    check (status in ('queued', 'submitted', 'done', 'failed', 'paused')),
  searches int not null default 0,
  cost_usd_micros bigint not null default 0,
  paused_content jsonb,
  error text,
  created_at timestamptz not null default now(),
  finished_at timestamptz
);
create index research_runs_company on sales.research_runs (company_id, created_at desc);

create table sales.batches (
  id uuid primary key default gen_random_uuid(),
  provider_id text unique,
  status text not null default 'submitted' check (status in ('submitted', 'ended', 'failed')),
  requests int not null default 0,
  submitted_at timestamptz not null default now(),
  ended_at timestamptz
);

-- Every material claim with its source. Label: fact, assumption or unverified.
create table sales.evidence (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references sales.companies (id) on delete cascade,
  run_id uuid references sales.research_runs (id) on delete set null,
  kind text not null check (kind in ('profile', 'scale', 'sites', 'technology', 'signal', 'contact', 'other')),
  signal_type text check (signal_type in ('tender', 'expansion', 'technology', 'regulatory')),
  claim text not null,
  url text not null,
  source_title text,
  published_on date,
  accessed_on date not null default (now() at time zone 'Africa/Lagos')::date,
  label text not null check (label in ('fact', 'assumption', 'unverified')),
  created_at timestamptz not null default now()
);
create index evidence_company on sales.evidence (company_id);

create table sales.contacts (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references sales.companies (id) on delete cascade,
  name text,
  title text,
  channel text not null check (channel in ('email', 'phone', 'address', 'web_form', 'none')),
  value text,
  source_url text,
  verification text not null default 'unverified' check (verification in ('verified', 'unverified')),
  created_at timestamptz not null default now()
);
create index contacts_company on sales.contacts (company_id);

-- Opt-outs and do-not-contact instructions: skipped before research starts.
create table sales.do_not_contact (
  id uuid primary key default gen_random_uuid(),
  domain text,
  name_key text,
  label text not null,
  reason text,
  added_by uuid references core.users (id),
  created_at timestamptz not null default now(),
  check (domain is not null or name_key is not null)
);

create table sales.crm_pushes (
  id uuid primary key default gen_random_uuid(),
  company_ids uuid[] not null,
  status text not null check (status in ('ok', 'failed')),
  inserted int not null default 0,
  duplicates int not null default 0,
  result jsonb,
  error text,
  task_id uuid references work.tasks (id),
  created_at timestamptz not null default now()
);

alter table sales.companies enable row level security;
alter table sales.research_runs enable row level security;
alter table sales.batches enable row level security;
alter table sales.evidence enable row level security;
alter table sales.contacts enable row level security;
alter table sales.do_not_contact enable row level security;
alter table sales.crm_pushes enable row level security;

insert into core.settings (key, value) values
  ('sales_intel_enabled', 'false'),
  ('sales_push_enabled', 'false'),
  ('sales_intel_monthly_cap_usd', '35'),
  ('sales_research_per_day', '6'),
  ('sales_research_mode', '"batch"'),
  ('sales_discover_per_week', '15'),
  ('sales_industries', '["Manufacturing", "Oil and Gas", "Power", "Logistics", "Warehousing", "Commercial Real Estate", "Healthcare", "Banking", "Large Enterprise"]'),
  ('sales_validator_name', '"Joy"'),
  ('sales_owner_name', '"Abdul"')
on conflict (key) do nothing;

insert into ops.schedules (key, description, days, at_time, job_kind) values
  ('sales_discover', 'Sales Intelligence: find new candidate companies', '{mon}', '07:00', 'sales.discover'),
  ('sales_research', 'Sales Intelligence: research the next companies', '{mon,tue,wed,thu,fri}', '18:30', 'sales.research');
insert into ops.schedules (key, description, days, every_minutes, job_kind) values
  ('sales_collect', 'Sales Intelligence: collect research results, push approved prospects', '{mon,tue,wed,thu,fri,sat,sun}', 30, 'sales.collect');
