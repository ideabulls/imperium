-- 0006 core settings, phase and notifications.
create table core.settings (
  key text primary key,
  value jsonb not null,
  changed_by uuid references core.users (id),
  changed_at timestamptz not null default now()
);

create table core.phase_changes (
  id uuid primary key default gen_random_uuid(),
  from_phase smallint check (from_phase between 1 and 5),
  to_phase smallint not null check (to_phase between 1 and 5),
  reason text not null,
  changed_by uuid not null references core.users (id),
  created_at timestamptz not null default now()
);

-- The only table Realtime publishes. It carries a title and a link, never draft content.
create table core.notifications (
  id uuid primary key default gen_random_uuid(),
  recipient_id uuid not null references core.users (id),
  kind text not null,
  record_type text,
  record_id uuid,
  title text not null,
  read_at timestamptz,
  created_at timestamptz not null default now()
);
create index notifications_recipient on core.notifications (recipient_id, created_at desc);
create index notifications_unread on core.notifications (recipient_id) where read_at is null;

do $$
begin
  if exists (select 1 from pg_publication where pubname = 'supabase_realtime') then
    alter publication supabase_realtime add table core.notifications;
  end if;
end $$;

insert into core.settings (key, value) values
  ('current_phase', '1'),
  ('timezone', '"Africa/Lagos"'),
  ('working_days', '["mon","tue","wed","thu","fri"]'),
  ('working_hours', '{"start":"08:00","end":"18:00"}'),
  ('checkin', '{"opens":"08:00","deadline":"10:30","max_questions":8,"standing_questions":2}'),
  ('review_windows', '["11:00","13:00","16:00"]'),
  ('instructions_release_by', '"11:30"'),
  ('pulse_opens', '"17:30"'),
  ('day_close', '"18:00"'),
  ('ai_monthly_cap_usd', '100'),
  ('auto_verify_low_risk', 'false'),
  ('search_mode', '"keyword"');
