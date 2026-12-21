-- 0046 Strategy core (Sprint S11, Bimad 2026-12-21).
-- An initiative is an approved strategy: it serves one objective, has a lead
-- and contributors, and links to the tasks and key results that carry it out.
-- Initiatives are created only when Bimad approves a strategy.propose draft
-- in the Verification Queue (the draft and Decision Log entry are kept).
-- Weekly reviews (work.initiative_reviews) come with Sprint S12.

create sequence work.initiative_number_seq;

create table work.initiatives (
  id uuid primary key default gen_random_uuid(),
  number int not null unique default nextval('work.initiative_number_seq'),
  title text not null check (length(trim(title)) between 3 and 200),
  category text not null check (category in (
    'new_business', 'growth_opportunity', 'operational_improvement', 'revenue_improvement',
    'cost_reduction', 'customer_acquisition', 'strategic_partnership', 'corrective_action')),
  objective_id uuid not null references work.objectives (id),
  lead_id uuid not null references core.users (id),
  contributor_ids uuid[] not null default '{}',
  justification text not null check (length(justification) between 3 and 2000),
  benefit_amount numeric(16, 2) check (benefit_amount is null or benefit_amount >= 0),
  benefit_currency char(3) check (benefit_currency is null or benefit_currency ~ '^[A-Z]{3}$'),
  benefit_basis text check (benefit_basis is null or length(benefit_basis) <= 2000),
  cost_amount numeric(16, 2) check (cost_amount is null or cost_amount >= 0),
  cost_currency char(3) check (cost_currency is null or cost_currency ~ '^[A-Z]{3}$'),
  cost_staff_days numeric(6, 1) check (cost_staff_days is null or cost_staff_days >= 0),
  cost_basis text check (cost_basis is null or length(cost_basis) <= 2000),
  -- Founder-only fields: [{"risk": "...", "mitigation": "..."}], ["..."], [{"assumption": "...",
  -- "evidence": "...", "alternative": "..."}], [{"type": "...", "id": "...", "label": "..."}]
  risks jsonb not null default '[]' check (jsonb_typeof(risks) = 'array'),
  assumptions jsonb not null default '[]' check (jsonb_typeof(assumptions) = 'array'),
  challenges jsonb not null default '[]' check (jsonb_typeof(challenges) = 'array'),
  evidence jsonb not null default '[]' check (jsonb_typeof(evidence) = 'array'),
  starts_on date not null,
  review_on date not null,
  ends_on date not null,
  status text not null default 'active'
    check (status in ('active', 'paused', 'succeeded', 'failed', 'stopped')),
  health text not null default 'on_track' check (health in ('on_track', 'at_risk', 'failing')),
  source_draft_id uuid references ai.drafts (id),
  decision_id uuid references work.decisions (id),
  outcome_note text check (outcome_note is null or length(outcome_note) <= 4000),
  closed_at timestamptz,
  closed_by uuid references core.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  created_by uuid references core.users (id),
  check (review_on >= starts_on and ends_on >= starts_on),
  check ((benefit_amount is null) or (benefit_currency is not null)),
  check ((cost_amount is null) or (cost_currency is not null)),
  check (not (lead_id = any (contributor_ids))),
  check ((status in ('active', 'paused')) = (closed_at is null)),
  check (status in ('active', 'paused') or outcome_note is not null)
);
create index initiatives_objective on work.initiatives (objective_id);
create index initiatives_open on work.initiatives (status, review_on)
  where status in ('active', 'paused');
create trigger initiatives_touch before update on work.initiatives
  for each row execute function core.touch_updated_at();
alter table work.initiatives enable row level security;

-- The chain: tasks and key results may serve one initiative.
alter table work.tasks add column initiative_id uuid references work.initiatives (id);
create index tasks_initiative on work.tasks (initiative_id) where initiative_id is not null;
alter table work.key_results add column initiative_id uuid references work.initiatives (id);
create index key_results_initiative on work.key_results (initiative_id)
  where initiative_id is not null;
alter table work.decisions add column initiative_id uuid references work.initiatives (id);

-- Bimad's strategic inputs ride on Company Context; only Bimad posts them and
-- they stay Bimad-only.
alter table knowledge.hub_posts drop constraint hub_posts_kind_check;
alter table knowledge.hub_posts
  add constraint hub_posts_kind_check check (kind in (
    'context', 'happening', 'experience', 'idea', 'concern', 'discussion', 'lesson', 'question',
    'profile_update', 'strategic_input'));
alter table knowledge.hub_posts
  add constraint hub_posts_strategic_input_private check (
    kind <> 'strategic_input' or visibility = 'bimad');

-- Settings (Bimad's approved defaults, 2026-12-21).
insert into core.settings (key, value) values
  ('strategy_enabled', 'true'),
  ('strategy_monthly_cap_usd', '15'),
  ('strategy_max_proposals', '3'),
  ('strategy_cadence', '{"weekday": "sat", "time": "08:00"}')
on conflict (key) do nothing;
