-- 0056 One connection, closed to browsers; one email per event.
begin;
do $$
declare
  u uuid;
begin
  if (select count(*) from ops.email_connection) <> 1 then
    raise exception 'exactly one connection row';
  end if;
  begin
    update ops.email_connection set refresh_token_enc = 'x';
    raise exception 'a token was saved without its mailbox';
  exception when check_violation then null;
  end;
  if exists (select 1 from pg_class where oid in ('ops.email_connection'::regclass,
               'ops.email_messages'::regclass, 'ops.email_attempts'::regclass)
              and not relrowsecurity)
     or exists (select 1 from pg_policies where schemaname = 'ops' and tablename like 'email%') then
    raise exception 'email tables must be closed to browsers';
  end if;
  insert into core.users (full_name, work_email) values ('T', 't-0056@example.com') returning id into u;
  insert into ops.email_messages (category, dedupe_key, recipient_id, to_address, subject, body_html)
    values ('test', 'k', u, 't-0056@example.com', 's', 'b');
  begin
    insert into ops.email_messages (category, dedupe_key, recipient_id, to_address, subject, body_html)
      values ('test', 'k', u, 't-0056@example.com', 's', 'b');
    raise exception 'the same event was emailed twice';
  exception when unique_violation then null;
  end;
end $$;
rollback;
