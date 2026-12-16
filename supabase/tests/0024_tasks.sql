begin;
insert into core.users (id, full_name, work_email, status) values
  ('00000000-0000-0000-0000-0000000000b1', 'Abdul', 'abdul@example.com', 'active');
insert into core.holidays (day, name) values ('2027-01-01', 'New Year''s Day');

do $$
begin
  -- Thu 31 Dec 2026 17:00 WAT + 2h: 1h left Thursday, Fri holiday, weekend -> Mon 4 Jan 09:00.
  if core.add_working_hours('2026-12-31 17:00+01', 2) <> '2027-01-04 09:00+01'::timestamptz then
    raise exception 'ack clock across holiday wrong: %', core.add_working_hours('2026-12-31 17:00+01', 2);
  end if;
  -- Before 08:00 starts counting at 08:00.
  if core.add_working_hours('2027-01-05 06:30+01', 2) <> '2027-01-05 10:00+01'::timestamptz then
    raise exception 'early start wrong';
  end if;
  -- Evening rolls to the next morning.
  if core.add_working_hours('2027-01-05 19:00+01', 2) <> '2027-01-06 10:00+01'::timestamptz then
    raise exception 'evening roll wrong';
  end if;
end $$;

insert into work.tasks (title, owner_id, due_on) values
  ('Send the Lagos quote', '00000000-0000-0000-0000-0000000000b1', '2027-01-08');

do $$ begin
  insert into work.tasks (title, owner_id, state) values
    ('No proof', '00000000-0000-0000-0000-0000000000b1', 'done');
  raise exception 'done without proof was allowed';
exception when check_violation then null;
end $$;

do $$ begin
  insert into work.tasks (title, state) values ('Nobody', 'assigned');
  raise exception 'assigned without owner was allowed';
exception when check_violation then null;
end $$;

do $$ begin
  if (select number from work.tasks where title = 'Send the Lagos quote') < 1 then
    raise exception 'task number missing';
  end if;
end $$;
rollback;
