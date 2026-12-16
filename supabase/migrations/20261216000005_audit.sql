-- 0005 audit: append-only, hash-chained. Each event's hash covers the previous
-- hash, so any edit or deletion breaks the chain from that point on.
create table audit.events (
  seq bigint generated always as identity primary key,
  occurred_at timestamptz not null default now(),
  actor_type core.actor_type not null,
  actor_id uuid,
  actor_role core.user_role,
  delegated boolean not null default false,
  action text not null,
  record_type text not null,
  record_id uuid,
  before jsonb,
  after jsonb,
  ip_address inet,
  device text,
  request_id text,
  prev_hash text not null,
  hash text not null
);
create index events_record on audit.events (record_type, record_id);
create index events_actor on audit.events (actor_id, occurred_at desc);

-- The API sets imperium.audit_hash_key for its transaction; the key never lives in the database.
create or replace function audit.compute_hash(e audit.events, prev text) returns text
language sql stable as $$
  select encode(
    digest(
      coalesce(current_setting('imperium.audit_hash_key', true), '') || '|' || prev || '|' ||
      e.seq::text || '|' || extract(epoch from e.occurred_at)::text || '|' || e.actor_type::text || '|' ||
      coalesce(e.actor_id::text, '') || '|' || e.action || '|' || e.record_type || '|' ||
      coalesce(e.record_id::text, '') || '|' || coalesce(e.before::text, '') || '|' ||
      coalesce(e.after::text, ''),
      'sha256'),
    'hex')
$$;

create or replace function audit.chain_event() returns trigger
language plpgsql as $$
declare
  prev text;
begin
  -- Serialise writers so the chain has no forks.
  perform pg_advisory_xact_lock(hashtext('audit.events.chain'));
  select hash into prev from audit.events order by seq desc limit 1;
  new.prev_hash := coalesce(prev, 'genesis');
  new.hash := audit.compute_hash(new, new.prev_hash);
  return new;
end $$;

create trigger events_chain before insert on audit.events
  for each row execute function audit.chain_event();

create or replace function audit.forbid_change() returns trigger
language plpgsql as $$
begin
  raise exception 'audit.events is append-only';
end $$;
create trigger events_no_update before update or delete on audit.events
  for each row execute function audit.forbid_change();
create trigger events_no_truncate before truncate on audit.events
  for each statement execute function audit.forbid_change();

create type audit.check_result as enum ('ok', 'broken');
create table audit.integrity_checks (
  id uuid primary key default gen_random_uuid(),
  run_at timestamptz not null default now(),
  from_seq bigint,
  to_seq bigint,
  result audit.check_result not null,
  first_broken_seq bigint
);

-- Returns the first broken seq, or null if the chain is intact.
create or replace function audit.verify_chain() returns bigint
language plpgsql stable as $$
declare
  e audit.events;
  prev text := 'genesis';
begin
  for e in select * from audit.events order by seq loop
    if e.prev_hash <> prev or e.hash <> audit.compute_hash(e, prev) then
      return e.seq;
    end if;
    prev := e.hash;
  end loop;
  return null;
end $$;
