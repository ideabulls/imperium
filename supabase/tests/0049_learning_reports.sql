-- 0049 Learning reports: weeks start on Saturday, and the job is scheduled.
begin;
insert into work.learning_reports (week_start, sections, measures) values ('2027-01-16', '[]', '{}');
do $$ begin
  begin
    insert into work.learning_reports (week_start, sections, measures)
      values ('2027-01-18', '[]', '{}');
    raise exception 'a Monday week was accepted';
  exception when check_violation then null;
  end;
  if not exists (select 1 from ops.schedules where key = 'learning_weekly' and days = '{sat}'
                   and at_time = '07:30' and active) then
    raise exception 'not scheduled';
  end if;
  if not (select relrowsecurity from pg_class where oid = 'work.learning_reports'::regclass) then
    raise exception 'row level security is off';
  end if;
end $$;
rollback;
