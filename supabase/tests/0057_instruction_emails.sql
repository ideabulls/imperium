-- 0057 Automatic email starts off, and the new tables are closed to browsers.
begin;
do $$
begin
  if (select count(*) from ops.email_switches) <> 3
     or exists (select 1 from ops.email_switches where is_on) then
    raise exception 'three switches, all off';
  end if;
  begin
    update ops.email_switches set is_on = true where key = 'automatic';
    raise exception 'a switch was turned on without its start time';
  exception when check_violation then null;
  end;
  if exists (select 1 from pg_class where oid in ('ops.email_switches'::regclass,
               'work.special_instructions'::regclass) and not relrowsecurity)
     or exists (select 1 from pg_policies where tablename in ('email_switches', 'special_instructions')) then
    raise exception 'new tables must be closed to browsers';
  end if;
end $$;
rollback;
