-- Plain SQL assertions: each block raises if a rule is broken.
begin;

-- Only one active founder.
insert into core.users (full_name, work_email, role, status) values ('Bimad', 'b@example.com', 'founder', 'active');
do $$ begin
  insert into core.users (full_name, work_email, role, status) values ('Other', 'o@example.com', 'founder', 'active');
  raise exception 'second founder was allowed';
exception when unique_violation then null; end $$;

-- Emails are unique regardless of case.
insert into core.users (full_name, work_email) values ('Joy', 'joy@example.com');
do $$ begin
  insert into core.users (full_name, work_email) values ('Joy 2', 'JOY@example.com');
  raise exception 'duplicate email was allowed';
exception when unique_violation then null; end $$;

-- Audit chain: inserts link up, verify passes, and edits are refused.
select set_config('imperium.audit_hash_key', 'k1', true);
insert into audit.events (actor_type, action, record_type) values ('system', 'test.one', 'test');
insert into audit.events (actor_type, action, record_type, after) values ('system', 'test.two', 'test', '{"a":1}');
do $$ begin
  if (select count(*) from audit.events where prev_hash = 'genesis') <> 1 then raise exception 'chain must start once'; end if;
  if audit.verify_chain() is not null then raise exception 'fresh chain reported broken'; end if;
end $$;
do $$ begin
  update audit.events set action = 'tampered';
  raise exception 'audit update was allowed';
exception when raise_exception then
  if sqlerrm <> 'audit.events is append-only' then raise; end if;
end $$;
do $$ begin
  delete from audit.events;
  raise exception 'audit delete was allowed';
exception when raise_exception then
  if sqlerrm <> 'audit.events is append-only' then raise; end if;
end $$;
-- A different key gives a different hash, so the chain no longer verifies.
select set_config('imperium.audit_hash_key', 'wrong', true);
do $$ begin
  if audit.verify_chain() is null then raise exception 'wrong key still verified'; end if;
end $$;

rollback;
