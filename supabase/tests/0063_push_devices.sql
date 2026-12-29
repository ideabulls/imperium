-- 0063 A browser belongs to one person, and the table is closed to browsers.
begin;
do $$
declare
  u uuid;
begin
  if not (select relrowsecurity from pg_class where oid = 'core.push_devices'::regclass)
     or exists (select 1 from pg_policies where schemaname = 'core' and tablename = 'push_devices') then
    raise exception 'push_devices must be closed to browsers';
  end if;
  insert into core.users (full_name, work_email) values ('T', 't-0063@example.com') returning id into u;
  insert into core.push_devices (user_id, endpoint, p256dh, auth, label)
    values (u, 'https://fcm.googleapis.com/x', 'k', 'a', 'Android');
  begin
    insert into core.push_devices (user_id, endpoint, p256dh, auth, label)
      values (u, 'https://fcm.googleapis.com/x', 'k', 'a', 'Android');
    raise exception 'one browser was saved twice';
  exception when unique_violation then null;
  end;
  begin
    insert into core.push_devices (user_id, endpoint, p256dh, auth, label)
      values (u, 'http://example.com/x', 'k', 'a', 'Android');
    raise exception 'an address without https was saved';
  exception when check_violation then null;
  end;
end $$;
rollback;
