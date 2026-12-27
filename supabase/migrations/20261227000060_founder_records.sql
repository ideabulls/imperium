-- 0060 Founder records (Bimad 2026-12-27): what Bimad tells Imperium directly, in seven
-- sections on the Knowledge tab. Only Bimad may add them until Bimad gives a named person
-- access in Settings. Sensitive information needs a second, separate permission.
-- A record informs Imperium. It never creates an objective, a task or a decision.
create table knowledge.records (
  id uuid primary key default gen_random_uuid(),
  section text not null check (section in (
    'confirmed_facts', 'business_objectives', 'employee_responsibilities',
    'business_opportunities', 'strategic_recommendations', 'open_questions',
    'sensitive_information')),
  title text not null check (length(title) between 1 and 200),
  body text not null default '' check (length(body) <= 8000),
  -- the fields of the section, such as target, person, amount or deal_status
  details jsonb not null default '{}' check (jsonb_typeof(details) = 'object'),
  -- open questions only: Bimad's answer
  answer text check (length(answer) between 1 and 4000),
  answered_at timestamptz,
  status text not null default 'active' check (status in ('active', 'removed')),
  created_by uuid not null references core.users (id),
  updated_by uuid not null references core.users (id),
  search tsvector generated always as (
    setweight(to_tsvector('english', title), 'A')
    || setweight(to_tsvector('english', body || ' ' || coalesce(answer, '')), 'B')
    || setweight(to_tsvector('english', details), 'B')
  ) stored,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint records_answer check (
    (answer is null) = (answered_at is null)
    and (answer is null or section = 'open_questions'))
);
create index records_search on knowledge.records using gin (search);
create index records_section on knowledge.records (section, updated_at desc)
  where status = 'active';
create trigger records_touch before update on knowledge.records
  for each row execute function core.touch_updated_at();

-- One row per person Bimad gave access. No row means no access. Bimad needs none.
create table knowledge.record_access (
  user_id uuid primary key references core.users (id) on delete cascade,
  sensitive boolean not null default false,
  granted_by uuid not null references core.users (id),
  granted_at timestamptz not null default now()
);

alter table knowledge.records enable row level security;
alter table knowledge.record_access enable row level security;
