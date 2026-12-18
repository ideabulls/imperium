-- 0043 Daily Log (design approved by Bimad 2026-12-18): every staff member
-- closes the working day with four short prompts, due 18:00 WAT. Private to
-- the author, Bimad and Imperium. A missed log can be written late the next
-- day. Imperium reads the logs in the 10:30 analysis and the Friday report;
-- anything it proposes goes through the Verification Queue.

create type work.daily_log_status as enum ('on_time', 'late', 'missed');
create type work.blocker_status as enum ('none', 'open', 'picked_up', 'cleared');

create table work.daily_logs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references core.users (id),
  day date not null,
  status work.daily_log_status not null,
  did text check (length(did) <= 4000),
  blocked text check (length(blocked) <= 4000),
  need text check (length(need) <= 4000),
  learned text check (length(learned) <= 4000),
  notes text check (length(notes) <= 8000),
  task_ids uuid[] not null default '{}',
  submitted_at timestamptz,
  blocker_status work.blocker_status not null default 'none',
  -- what came of the entry: [{"kind": "task"|"instruction"|"followup"|"knowledge"|"cleared",
  --   "text": "...", "record_id": "...", "at": "..."}]
  outcomes jsonb not null default '[]',
  founder_reply text check (length(founder_reply) <= 2000),
  founder_reply_at timestamptz,
  sent_to_curator_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, day),
  check (status = 'missed' or (did is not null and blocked is not null and learned is not null))
);
create index daily_logs_day on work.daily_logs (day, status);
create index daily_logs_user on work.daily_logs (user_id, day desc);
create trigger daily_logs_touch before update on work.daily_logs
  for each row execute function core.touch_updated_at();
alter table work.daily_logs enable row level security;

-- 17:00 reminder to anyone who has not logged; 18:00 day close marks missed
-- logs (the existing day.close job, extended in the API).
insert into ops.schedules (key, description, days, at_time, job_kind) values
  ('daily_log_reminder', 'Daily Log reminder to anyone not logged yet', '{mon,tue,wed,thu,fri}', '17:00', 'dailylog.remind')
on conflict (key) do nothing;

-- The end-of-day pulse is replaced by the Daily Log.
update ops.schedules set active = false where key = 'pulse_open';

-- The morning check-in drops the questions the Daily Log now answers
-- (blockers and what people need from Bimad).
update work.question_bank set active = false
 where kind = 'standing'
   and prompt in ('What is blocking you, and who can unblock it?', 'What do you need from Bimad?');

-- 3 or more missed logs in a week escalate to Bimad (L2), 5 to L3.
update core.settings
   set value = value || '{"daily_log_missed": [0, 0, 5]}'::jsonb
 where key = 'escalation_thresholds' and jsonb_typeof(value) = 'object'
   and not value ? 'daily_log_missed';

-- Attachments (Bimad 2026-12-18): several files per log, any type, up to
-- 25 MB each, each with a one-line note. Files live in the private
-- 'attachments' bucket until the monthly archive moves them to Google Drive;
-- the record (name, note, Drive link) stays.
create table work.daily_log_files (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references core.users (id),
  day date not null,
  file_name text not null check (length(file_name) between 1 and 200),
  note text not null check (length(note) between 3 and 300),
  content_type text,
  size_bytes bigint not null check (size_bytes between 1 and 26214400),
  storage_path text not null unique,
  status text not null default 'pending' check (status in ('pending', 'stored', 'archived')),
  uploaded_at timestamptz,
  archive_id uuid,
  archived_at timestamptz,
  created_at timestamptz not null default now()
);
create index daily_log_files_log on work.daily_log_files (user_id, day);
create index daily_log_files_month on work.daily_log_files (day, status);
alter table work.daily_log_files enable row level security;

create table work.file_archives (
  id uuid primary key default gen_random_uuid(),
  month date not null unique check (extract(day from month) = 1),
  drive_link text not null check (drive_link like 'https://%'),
  files int not null,
  bytes bigint not null,
  archived_by uuid not null references core.users (id),
  archived_at timestamptz not null default now()
);
alter table work.file_archives enable row level security;
alter table work.daily_log_files
  add constraint daily_log_files_archive foreign key (archive_id) references work.file_archives (id);

-- From the 1st to the 10th: remind Bimad, then Queen (coordinator) from the
-- 5th, then Joy (curator) from the 8th, until last month's files are archived.
insert into ops.schedules (key, description, days, at_time, job_kind) values
  ('file_archive_reminder', 'Remind archivers to move last month''s Daily Log files to Google Drive (1st-10th)', '{mon,tue,wed,thu,fri,sat,sun}', '09:00', 'dailylog.archive_remind')
on conflict (key) do nothing;

do $$
begin
  if exists (select 1 from information_schema.tables
              where table_schema = 'storage' and table_name = 'buckets') then
    update storage.buckets set file_size_limit = 26214400 where id = 'attachments';
  end if;
end $$;
