-- 0058 The new switches start off, and nothing else about email turned on.
begin;
do $$
begin
  if (select count(*) from ops.email_switches) < 8
     or exists (select 1 from ops.email_switches where is_on) then
    raise exception 'the switches start off';
  end if;
  if not exists (select 1 from ops.schedules where key = 'due_soon' and active) then
    raise exception 'the due-soon check is not scheduled';
  end if;
end $$;
rollback;
