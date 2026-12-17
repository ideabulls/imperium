-- Training demo data: every demo row is listed here so it can be removed cleanly
-- before go-live (this database becomes production).
create table ops.demo_records (
  table_name text not null,
  record_id uuid not null,
  created_at timestamptz not null default now(),
  primary key (table_name, record_id)
);
alter table ops.demo_records enable row level security;
