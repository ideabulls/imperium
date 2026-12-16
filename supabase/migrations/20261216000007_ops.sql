-- 0007 ops: job runner, schedules, cost and usage.
create table ops.jobs (
  id uuid primary key default gen_random_uuid(),
  kind text not null,
  payload jsonb not null default '{}',
  status ops.job_status not null default 'queued',
  step text,
  state jsonb not null default '{}',
  attempts int not null default 0,
  max_attempts int not null default 5,
  run_after timestamptz not null default now(),
  locked_until timestamptz,
  last_error text,
  idempotency_key text unique,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  finished_at timestamptz
);
create index jobs_claim on ops.jobs (status, run_after) where status in ('queued', 'running');
create trigger jobs_touch before update on ops.jobs
  for each row execute function core.touch_updated_at();

-- Claim the next due job; a lock means two ticks never run the same job.
create or replace function ops.claim_job(lease_seconds int default 120) returns ops.jobs
language plpgsql as $$
declare
  j ops.jobs;
begin
  select * into j from ops.jobs
   where status in ('queued', 'running')
     and run_after <= now()
     and (locked_until is null or locked_until < now())
     and attempts < max_attempts
   order by run_after
   limit 1
   for update skip locked;
  if not found then
    return null;
  end if;
  update ops.jobs
     set status = 'running', attempts = attempts + 1,
         locked_until = now() + make_interval(secs => lease_seconds)
   where id = j.id
   returning * into j;
  return j;
end $$;

-- Fixed-time jobs live here (not as separate cron entries), so changes need no migration.
create table ops.schedules (
  key text primary key,
  description text not null,
  days text[] not null,            -- mon..sun
  at_time time,                    -- WAT; null for interval jobs
  every_minutes int,
  job_kind text not null,
  active boolean not null default true,
  last_run_at timestamptz
);

insert into ops.schedules (key, description, days, at_time, job_kind) values
  ('compliance_checks', 'Compliance and deadline checks; date escalation rules', '{mon,tue,wed,thu,fri}', '07:00', 'escalation.date_rules'),
  ('build_checkins', 'Build each person''s check-in', '{mon,tue,wed,thu,fri}', '07:30', 'checkin.build'),
  ('checkin_deadline', 'Check-in deadline, L0 reminders, start the analysis job', '{mon,tue,wed,thu,fri}', '10:30', 'analysis.start'),
  ('midday_reminders', 'Unread instructions (L0) and acknowledgement reminders', '{mon,tue,wed,thu,fri}', '13:00', 'reminders.midday'),
  ('afternoon_escalations', 'Unread instructions to L1; probe drafts ready', '{mon,tue,wed,thu,fri}', '16:00', 'reminders.afternoon'),
  ('pulse_open', 'Open the end-of-day pulse', '{mon,tue,wed,thu,fri}', '17:30', 'checkin.pulse_open'),
  ('day_close', 'Overdue flags, rule escalations, tomorrow''s follow-ups', '{mon,tue,wed,thu,fri}', '18:00', 'day.close'),
  ('weekly_report', 'Weekly Executive Report', '{fri}', '19:00', 'report.weekly'),
  ('kpi_snapshots', 'KPI and Radar snapshots', '{mon,tue,wed,thu,fri,sat,sun}', '23:00', 'kpi.snapshot'),
  ('midnight', 'Lock check-ins, reset counters, expire drafts', '{mon,tue,wed,thu,fri,sat,sun}', '00:00', 'day.midnight'),
  ('knowledge_review', 'Mark knowledge units due for review', '{mon,tue,wed,thu,fri,sat,sun}', '01:00', 'brain.review_dates'),
  ('audit_integrity', 'Audit log integrity check', '{mon,tue,wed,thu,fri,sat,sun}', '02:00', 'audit.verify'),
  ('weekly_export', 'Full data export', '{sun}', '03:00', 'export.full');
insert into ops.schedules (key, description, days, every_minutes, job_kind) values
  ('crm_sync', 'Operaplex CRM sync', '{mon,tue,wed,thu,fri,sat,sun}', 360, 'integration.sync');

create table ops.cost_daily (
  day date not null,
  capability_key text not null,
  user_id uuid references core.users (id),
  model text not null,
  runs int not null default 0,
  input_tokens bigint not null default 0,
  output_tokens bigint not null default 0,
  cost_usd_micros bigint not null default 0
);
create unique index cost_daily_key on ops.cost_daily
  (day, capability_key, coalesce(user_id, '00000000-0000-0000-0000-000000000000'::uuid), model);

create table ops.budget_periods (
  month date primary key check (extract(day from month) = 1),
  cap_usd numeric(8, 2) not null default 100 check (cap_usd <= 100),
  spent_usd_micros bigint not null default 0,
  alert_50_at timestamptz,
  alert_80_at timestamptz,
  alert_100_at timestamptz,
  hard_stop_at timestamptz
);

create table ops.usage_counters (
  user_id uuid not null references core.users (id),
  day date not null,
  questions int not null default 0,
  tokens bigint not null default 0,
  primary key (user_id, day)
);
