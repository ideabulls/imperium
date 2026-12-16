-- 0001 extensions_and_schemas
-- Extensions available on Supabase. pg_cron and pg_net exist only on Supabase,
-- so they are created only where the server offers them (local tests use plain Postgres).
create extension if not exists pgcrypto;

do $$
begin
  if exists (select 1 from pg_available_extensions where name = 'pg_cron') then
    create extension if not exists pg_cron;
  end if;
  if exists (select 1 from pg_available_extensions where name = 'pg_net') then
    create extension if not exists pg_net;
  end if;
  if exists (select 1 from pg_available_extensions where name = 'vector') then
    -- Reserved for meaning search; no column uses it until Bimad approves embeddings.
    create extension if not exists vector;
  end if;
end $$;

create schema if not exists core;
create schema if not exists knowledge;
create schema if not exists work;
create schema if not exists ai;
create schema if not exists audit;
create schema if not exists ops;
create schema if not exists integration;

comment on schema core is 'Users, hats, availability, settings, notifications';
comment on schema knowledge is 'Corporate Brain: handbook, knowledge units, passages, hub, lessons, gaps';
comment on schema work is 'Check-ins, tasks, instructions, commitments, escalations, KPIs, registers';
comment on schema ai is 'Drafts, queue, AI runs, capabilities, briefs, approved answers';
comment on schema audit is 'Append-only, hash-chained audit log';
comment on schema ops is 'Jobs, schedules, cost and usage';
comment on schema integration is 'Connectors to Operaplex CRM and invoicing exports';

-- Shared trigger: keep updated_at current.
create or replace function core.touch_updated_at() returns trigger
language plpgsql as $$
begin
  new.updated_at := now();
  return new;
end $$;
