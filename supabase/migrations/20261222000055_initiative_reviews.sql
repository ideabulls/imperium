-- 0055 Weekly review of running strategies (Bimad 2026-12-22, update 4 of 4; the
-- monitoring planned for Sprint S12). Health comes from the numbers, by rule. What
-- Claude makes of it is for Bimad only; a corrective task waits in the queue.
create table work.initiative_reviews (
  id uuid primary key default gen_random_uuid(),
  initiative_id uuid not null references work.initiatives (id) on delete cascade,
  day date not null,
  health text not null check (health in ('on_track', 'at_risk', 'failing')),
  -- why the rule gave this health: ["..."]
  reasons jsonb not null default '[]' check (jsonb_typeof(reasons) = 'array'),
  -- Claude's part; null when AI was off
  summary text check (length(summary) <= 2000),
  advice text check (advice in ('continue', 'adjust', 'stop')),
  -- [{"assumption": "...", "now": "holds|doubtful|wrong", "why": "..."}]
  assumptions jsonb not null default '[]' check (jsonb_typeof(assumptions) = 'array'),
  -- the records it rests on, as in work.hypotheses.evidence_for
  sources jsonb not null default '[]' check (jsonb_typeof(sources) = 'array'),
  created_at timestamptz not null default now(),
  unique (initiative_id, day)
);
alter table work.initiative_reviews enable row level security;

-- Before the 08:00 strategy review, which reads the result.
insert into ops.schedules (key, description, days, at_time, job_kind) values
  ('strategy_monitor', 'Weekly review of running strategies', '{sat}', '07:45', 'strategy.review')
on conflict (key) do nothing;
