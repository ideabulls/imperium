-- 0008 row-level security. The API is the main guard; these policies are the
-- second. RLS is switched on for every table, and tables with no policy are
-- closed to the browser roles entirely.
create or replace function core.current_user_id() returns uuid
language sql stable security definer set search_path = '' as $$
  select u.id from core.users u
   where u.auth_user_id = nullif(current_setting('request.jwt.claim.sub', true), '')::uuid
     and u.status = 'active'
$$;

create or replace function core.is_founder() returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from core.users u
     where u.id = core.current_user_id() and u.role = 'founder'
  )
$$;

do $$
declare
  t record;
begin
  for t in
    select schemaname, tablename from pg_tables
     where schemaname in ('core', 'knowledge', 'work', 'ai', 'audit', 'ops', 'integration')
  loop
    execute format('alter table %I.%I enable row level security', t.schemaname, t.tablename);
  end loop;
end $$;

-- Browsers only ever read their own notifications, for Realtime pings.
do $$
begin
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    grant usage on schema core to authenticated;
    grant select on core.notifications to authenticated;
    execute $p$
      create policy notifications_own on core.notifications
        for select to authenticated
        using (recipient_id = core.current_user_id())
    $p$;
  end if;
end $$;
