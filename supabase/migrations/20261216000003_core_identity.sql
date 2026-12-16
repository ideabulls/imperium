-- 0003 core_identity: one users row per person, linked to the Supabase Auth account.
create table core.users (
  id uuid primary key default gen_random_uuid(),
  auth_user_id uuid unique,
  full_name text not null check (length(trim(full_name)) > 0),
  work_email text not null,
  role core.user_role not null default 'employee',
  status core.user_status not null default 'invited',
  is_backup_approver boolean not null default false,
  is_knowledge_curator boolean not null default false,
  is_coordinator boolean not null default false,
  must_change_password boolean not null default true,
  two_factor_enabled boolean not null default false,
  last_active_at timestamptz,
  deactivated_at timestamptz,
  deactivated_by uuid references core.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  created_by uuid references core.users (id)
);
create unique index users_work_email_key on core.users (lower(work_email));
-- Exactly one active founder at most.
create unique index users_one_active_founder on core.users (role)
  where role = 'founder' and status <> 'deactivated';
create trigger users_touch before update on core.users
  for each row execute function core.touch_updated_at();

-- One-time sign-in links and temporary passwords, shown once on screen to the
-- founder and shared by hand. Only a hash is stored; nothing is emailed.
create table core.account_links (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references core.users (id),
  kind core.account_link_kind not null,
  method core.account_link_method not null,
  secret_hash text not null,
  expires_at timestamptz not null,
  used_at timestamptz,
  revoked_at timestamptz,
  issued_by uuid not null references core.users (id),
  created_at timestamptz not null default now()
);
create index account_links_user on core.account_links (user_id, created_at desc);

create table core.login_events (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references core.users (id),
  email_tried text not null,
  result core.login_result not null,
  ip_address inet,
  device text,
  created_at timestamptz not null default now()
);
create index login_events_lockout on core.login_events (lower(email_tried), created_at desc);
