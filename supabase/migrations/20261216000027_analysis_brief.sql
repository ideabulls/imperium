-- 0027-0029 (compact form): AI call ledger, the daily analysis run and the
-- Chairman Brief. Findings live inside the brief's sections (jsonb).
create table ai.runs (
  id uuid primary key default gen_random_uuid(),
  capability_key text not null,
  model text,
  result ai.run_result not null,
  input_tokens int not null default 0,
  output_tokens int not null default 0,
  cost_usd_micros bigint not null default 0,
  latency_ms int,
  error text,
  record_type text,
  record_id uuid,
  created_at timestamptz not null default now()
);
create index ai_runs_created on ai.runs (created_at desc);

create table work.briefs (
  id uuid primary key default gen_random_uuid(),
  day date not null unique,
  status text not null default 'ready' check (status in ('running', 'ready', 'reviewed', 'failed')),
  mode text not null default 'rules' check (mode in ('rules', 'ai')),
  headline text,
  sections jsonb not null default '[]',
  facts jsonb,
  ai_note text,
  runs int not null default 0,
  cost_usd_micros bigint not null default 0,
  generated_at timestamptz,
  reviewed_at timestamptz,
  reviewed_by uuid references core.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create trigger briefs_touch before update on work.briefs
  for each row execute function core.touch_updated_at();

alter table ai.runs enable row level security;
alter table work.briefs enable row level security;

insert into core.settings (key, value) values
  ('ai_model', '"claude-opus-5-5"'),
  ('ai_effort', '"medium"'),
  ('brief_reruns_per_day', '3')
on conflict (key) do nothing;
