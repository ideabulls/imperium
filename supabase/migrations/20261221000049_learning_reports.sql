-- 0049 "What Imperium learned this week" (Intelligence Maturity Monitor part 2,
-- Bimad 2026-12-21). One row per week, Saturday to Friday, counted from the
-- records by SQL with no AI. Kept so each measure has a weekly history.
create table work.learning_reports (
  week_start date primary key check (extract(isodow from week_start) = 6),
  sections jsonb not null check (jsonb_typeof(sections) = 'array'),
  measures jsonb not null check (jsonb_typeof(measures) = 'object'),
  agreement jsonb not null default '{}' check (jsonb_typeof(agreement) = 'object'),
  -- prepared before the week ended: shown as "so far", never part of the trend
  partial boolean not null default false,
  generated_at timestamptz not null default now()
);
alter table work.learning_reports enable row level security;

insert into core.settings (key, value) values ('learning_day_one', '"2027-01-18"')
on conflict (key) do nothing;

-- Before the 08:00 strategy review.
insert into ops.schedules (key, description, days, at_time, job_kind) values
  ('learning_weekly', 'What Imperium learned this week', '{sat}', '07:30', 'learning.weekly')
on conflict (key) do nothing;
