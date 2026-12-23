-- 0059 Email stage 4 (Bimad 2026-12-23): Chairman Brief, weekly report and a
-- weekly request for ideas by email. Every new switch starts off.
insert into ops.email_switches (key) values
  ('chairman_brief'), ('weekly_report'), ('weekly_ideas');

-- Both do nothing while weekly ideas are switched off.
insert into ops.schedules (key, description, days, at_time, job_kind) values
  ('ideas_ask', 'Ask staff for 1 or 2 ideas to grow the company', '{wed}', '14:00', 'ideas.ask'),
  ('ideas_remind', 'Remind anyone who has not shared an idea this week', '{fri}', '12:00', 'ideas.remind')
on conflict (key) do nothing;
