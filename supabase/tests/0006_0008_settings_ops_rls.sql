begin;

do $$ begin
  if (select value from core.settings where key = 'review_windows') <> '["11:00","13:00","16:00"]'::jsonb then
    raise exception 'review windows must be 11:00, 13:00, 16:00';
  end if;
  if (select value from core.settings where key = 'checkin') ->> 'deadline' <> '10:30' then
    raise exception 'check-in deadline must be 10:30';
  end if;
end $$;

-- Budget cap cannot be raised above USD 100.
do $$ begin
  insert into ops.budget_periods (month, cap_usd) values ('2027-01-01', 150);
  raise exception 'cap above 100 was allowed';
exception when check_violation then null; end $$;

-- Job claim: a due job is claimed once; a second claim finds nothing.
insert into ops.jobs (kind) values ('test.job');
do $$
declare j ops.jobs; k ops.jobs;
begin
  j := ops.claim_job(60);
  if j.id is null or j.status <> 'running' or j.attempts <> 1 then raise exception 'claim failed'; end if;
  k := ops.claim_job(60);
  if k.id is not null then raise exception 'locked job claimed twice'; end if;
end $$;

-- Every table in the app schemas has row-level security on.
do $$
declare missing text;
begin
  select string_agg(n.nspname || '.' || c.relname, ', ') into missing
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
   where c.relkind = 'r'
     and n.nspname in ('core','knowledge','work','ai','audit','ops','integration')
     and not c.relrowsecurity;
  if missing is not null then raise exception 'RLS off on: %', missing; end if;
end $$;

-- No Sunday daily-loop jobs.
do $$ begin
  if exists (select 1 from ops.schedules where key in ('build_checkins','checkin_deadline','day_close') and 'sun' = any(days)) then
    raise exception 'daily loop must not run on Sunday';
  end if;
end $$;

rollback;
