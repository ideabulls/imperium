-- 0056 Email through Zoho Mail (Bimad 2026-12-23), stage 1: the connection and
-- a test email to Bimad. Nothing here sends by itself. Tokens are encrypted by
-- the API with ZOHO_TOKEN_KEY before they are stored, and are never exported.
create table ops.email_connection (
  id boolean primary key default true check (id),
  -- a sign-in at Zoho that Bimad has started; single use, ten minutes
  state_hash text,
  state_region text,
  state_user_id uuid references core.users (id),
  state_expires_at timestamptz,
  -- the connected mailbox; all null when not connected
  region text,
  mailbox text,
  account_id text,
  refresh_token_enc text,
  access_token_enc text,
  access_expires_at timestamptz,
  connected_by uuid references core.users (id),
  connected_at timestamptz,
  -- Zoho refused the saved permission: Bimad has to connect again
  needs_reconnect boolean not null default false,
  last_error text check (length(last_error) <= 500),
  check (refresh_token_enc is null
         or (region is not null and mailbox is not null and account_id is not null))
);
insert into ops.email_connection default values;

create table ops.email_messages (
  id uuid primary key default gen_random_uuid(),
  category text not null check (length(category) between 1 and 60),
  -- one email per event and person
  dedupe_key text not null unique,
  recipient_id uuid not null references core.users (id),
  to_address text not null,
  subject text not null check (length(subject) between 1 and 300),
  body_html text not null,
  record_type text,
  record_id uuid,
  status text not null default 'waiting'
    check (status in ('waiting', 'sending', 'sent', 'unconfirmed', 'failed', 'skipped')),
  zoho_message_id text,
  last_error text check (length(last_error) <= 500),
  created_by uuid references core.users (id),
  created_at timestamptz not null default now(),
  sent_at timestamptz
);
create index email_messages_recent on ops.email_messages (created_at desc);

create table ops.email_attempts (
  id uuid primary key default gen_random_uuid(),
  message_id uuid not null references ops.email_messages (id) on delete cascade,
  attempt int not null check (attempt >= 1),
  -- null while the call to Zoho is running
  result text check (result in ('sent', 'temporary', 'unconfirmed', 'refused')),
  http_status int,
  error text check (length(error) <= 500),
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  unique (message_id, attempt)
);

alter table ops.email_connection enable row level security;
alter table ops.email_messages enable row level security;
alter table ops.email_attempts enable row level security;
