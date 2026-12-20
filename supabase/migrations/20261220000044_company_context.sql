-- 0044 Company Context (Bimad 2026-12-20): besides the Daily Log, an open
-- space where anyone shares context and happenings at any time, with no
-- schedule. Built on the Experience Sharing Hub. Every post reaches Bimad;
-- the author chooses whether the whole company sees it or only Bimad.
-- Imperium reads new posts in the 10:30 analysis as background context.

alter table knowledge.hub_posts drop constraint if exists hub_posts_kind_check;
alter table knowledge.hub_posts
  add constraint hub_posts_kind_check check (kind in (
    'context', 'happening', 'experience', 'idea', 'concern', 'discussion', 'lesson', 'question'));
alter table knowledge.hub_posts alter column kind set default 'context';

alter table knowledge.hub_posts
  add column visibility text not null default 'everyone'
    check (visibility in ('everyone', 'bimad'));
create index hub_posts_visibility on knowledge.hub_posts (visibility, created_at desc);

-- Files on a post: any type, up to 25 MB each, an optional one-line note.
create table knowledge.hub_files (
  id uuid primary key default gen_random_uuid(),
  post_id uuid not null references knowledge.hub_posts (id) on delete cascade,
  author_id uuid not null references core.users (id),
  file_name text not null check (length(file_name) between 1 and 200),
  note text check (length(note) <= 300),
  content_type text,
  size_bytes bigint not null check (size_bytes between 1 and 26214400),
  storage_path text not null unique,
  status text not null default 'pending' check (status in ('pending', 'stored')),
  uploaded_at timestamptz,
  created_at timestamptz not null default now()
);
create index hub_files_post on knowledge.hub_files (post_id, created_at);
alter table knowledge.hub_files enable row level security;
