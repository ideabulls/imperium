-- 0059 The three new switches start off, and the ideas jobs are scheduled.
begin;
do $$
begin
  if (select count(*) from ops.email_switches
       where key in ('chairman_brief', 'weekly_report', 'weekly_ideas') and not is_on) <> 3 then
    raise exception 'three new switches, all off';
  end if;
  if (select count(*) from ops.schedules where key like 'ideas_%' and active) <> 2 then
    raise exception 'the ideas jobs are not scheduled';
  end if;
end $$;
rollback;
