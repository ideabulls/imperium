-- 0030-0032 (compact form): escalations that climb L0 to L3 in place, nightly
-- KPI snapshots, and the thresholds and targets Bimad can change in settings.
create table work.escalations (
  id uuid primary key default gen_random_uuid(),
  rule_key text not null,
  subject_user_id uuid references core.users (id),
  record_type text,
  record_id uuid,
  level smallint not null default 0 check (level between 0 and 3),
  status text not null default 'open' check (status in ('open', 'resolved')),
  title text not null,
  detail text,
  opened_at timestamptz not null default now(),
  raised_at timestamptz not null default now(),
  resolved_at timestamptz,
  resolved_by uuid references core.users (id),
  resolution text,
  created_at timestamptz not null default now()
);
-- One open escalation per rule and record (or per rule and person for person rules).
create unique index escalations_open on work.escalations
  (rule_key, coalesce(record_id, subject_user_id)) where status = 'open';
create index escalations_level on work.escalations (level desc, raised_at) where status = 'open';

create table work.kpi_snapshots (
  day date not null,
  user_id uuid not null references core.users (id),
  key text not null,
  value numeric,
  primary key (day, user_id, key)
);

alter table work.escalations enable row level security;
alter table work.kpi_snapshots enable row level security;

-- Each rule opens at L0 and climbs to L1, L2, L3 when its count reaches the
-- three numbers: working days late for task rules, missed check-ins in the
-- last 5 working days for checkin_missed (3 missed reaches Bimad at L2).
insert into core.settings (key, value) values
  ('escalation_thresholds', '{
     "task_overdue": [2, 3, 5],
     "task_ack_late": [1, 2, 3],
     "task_blocked": [2, 3, 5],
     "checkin_missed": [2, 3, 5]
   }'),
  ('kpi_targets', '{
     "checkin_rate": 95, "checkin_on_time": 90, "ack_on_time": 90,
     "done_on_time": 80, "instructions_read": 95, "commitments_done": 70
   }')
on conflict (key) do nothing;
