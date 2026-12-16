-- 0010 scheduler: pg_cron calls the API's /internal/tick every 2 minutes in
-- working hours and every 30 minutes otherwise. The token it sends is
-- generated here and read by the API from this table, so no secret has to be
-- copied between Supabase and Render. The API address lives in settings.
create table ops.tick_token (
  id boolean primary key default true check (id),
  token text not null default encode(gen_random_bytes(32), 'hex'),
  created_at timestamptz not null default now()
);
insert into ops.tick_token default values;
alter table ops.tick_token enable row level security;

insert into core.settings (key, value) values
  ('api_base_url', '"https://imperium-api-klx4.onrender.com"')
on conflict (key) do nothing;

create or replace function ops.send_tick() returns void
language plpgsql security definer set search_path = '' as $$
declare
  base text := (select value #>> '{}' from core.settings where key = 'api_base_url');
  tok text := (select token from ops.tick_token);
begin
  if base is null then
    return;
  end if;
  perform net.http_post(
    url := base || '/internal/tick',
    headers := jsonb_build_object('content-type', 'application/json', 'x-tick-secret', tok),
    body := '{}'::jsonb,
    timeout_milliseconds := 60000
  );
end $$;

-- pg_cron runs in UTC. WAT is UTC+1: 07:00-20:00 WAT = 06:00-19:00 UTC.
do $$
begin
  if exists (select 1 from pg_extension where extname = 'pg_cron')
     and exists (select 1 from pg_extension where extname = 'pg_net') then
    perform cron.unschedule(jobname) from cron.job where jobname like 'imperium_tick%';
    perform cron.schedule('imperium_tick_day', '*/2 6-18 * * 1-6', 'select ops.send_tick()');
    perform cron.schedule('imperium_tick_night', '*/30 0-5,19-23 * * *', 'select ops.send_tick()');
    perform cron.schedule('imperium_tick_sunday', '*/30 6-18 * * 0', 'select ops.send_tick()');
  end if;
end $$;
