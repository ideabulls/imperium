-- 0058 Email stage 3 (Bimad 2026-12-23): tasks, reminders, overdue tasks,
-- escalations and missed check-ins by email. Every new switch starts off.
insert into ops.email_switches (key) values
  ('new_tasks'), ('task_reminders'), ('overdue_tasks'), ('escalations'), ('missed_checkins');

-- The escalation a notification is about, so its email knows the rule and the
-- level, and is not sent once the problem has cleared.
alter table core.notifications add column source_id uuid;

-- 'held': Claude is wording an exception instead; if it can't, the template goes out.
alter table ops.email_messages drop constraint email_messages_status_check;
alter table ops.email_messages add constraint email_messages_status_check
  check (status in ('waiting', 'held', 'sending', 'sent', 'unconfirmed', 'failed', 'skipped'));

-- Why a check-in came in after 10:30, in the person's own words.
alter table work.checkins add column late_reason text check (length(late_reason) between 1 and 1000);

-- Set when a special instruction is about one task.
alter table work.special_instructions add column task_id uuid references work.tasks (id);

insert into ops.schedules (key, description, days, at_time, job_kind) values
  ('due_soon', 'Remind owners the working day before a task is due', '{mon,tue,wed,thu,fri}', '08:00', 'reminders.due_soon')
on conflict (key) do nothing;
