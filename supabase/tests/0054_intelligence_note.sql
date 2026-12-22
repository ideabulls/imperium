-- 0054 Only a person's verdict confirms or rejects a hypothesis, and a rejection says why.
begin;
insert into core.users (full_name, work_email, role, status)
  values ('F', 'f54@x.test', 'founder', 'active');
insert into work.hypotheses (kind, statement, first_seen, last_seen)
  values ('opportunity', 'Customers may want energy monitoring', current_date, current_date);
do $$ begin
  update work.hypotheses set status = 'confirmed';
  raise exception 'confirmed without a person';
exception when check_violation then null;
end $$;
do $$ begin
  update work.hypotheses set status = 'rejected', decided_at = now(),
         decided_by = (select id from core.users where work_email = 'f54@x.test');
  raise exception 'rejected without a reason';
exception when check_violation then null;
end $$;
update work.hypotheses set status = 'rejected', verdict_note = 'No budget', decided_at = now(),
       decided_by = (select id from core.users where work_email = 'f54@x.test');
do $$ begin
  if (select value from core.settings where key = 'strategy_monthly_cap_usd') <> '20' then
    raise exception 'strategy cap not raised';
  end if;
end $$;
rollback;
