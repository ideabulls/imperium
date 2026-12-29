-- 0063 Phone alerts (Bimad 2026-12-29): the phones and computers people switched
-- alerts on for. The in-app notifications stay the only source; pushed_at marks
-- the ones already sent to a person's devices. No existing row is changed.
create table core.push_devices (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references core.users (id),
  -- the browser's own address at Google, Apple, Mozilla or Microsoft
  endpoint text not null unique check (endpoint like 'https://%' and length(endpoint) <= 2000),
  p256dh text not null,
  auth text not null,
  label text not null check (length(label) between 1 and 60),
  -- alerts older than this are not sent to the device
  created_at timestamptz not null default now(),
  last_sent_at timestamptz,
  last_error text
);
create index push_devices_user on core.push_devices (user_id);
alter table core.push_devices enable row level security;

alter table core.notifications add column pushed_at timestamptz;
create index notifications_to_push on core.notifications (created_at)
  where pushed_at is null and read_at is null;
