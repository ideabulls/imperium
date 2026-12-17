-- Sprint 8: Corporate Brain (Experience Sharing Hub, knowledge units incl. lessons,
-- knowledge gaps, Ask Imperium) and the Weekly Executive Report.
-- Brain order of trust: records > facts > approved knowledge. Only approved units are searched.

create table knowledge.hub_posts (
  id uuid primary key default gen_random_uuid(),
  author_id uuid not null references core.users (id),
  kind text not null default 'experience'
    check (kind in ('experience', 'happening', 'discussion', 'lesson', 'question')),
  title text not null check (length(title) between 3 and 200),
  body text not null check (length(body) between 3 and 8000),
  tags text[] not null default '{}',
  objective_id uuid references work.objectives (id),
  status text not null default 'open' check (status in ('open', 'curated', 'archived')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index hub_posts_recent on knowledge.hub_posts (created_at desc);
create trigger hub_posts_touch before update on knowledge.hub_posts
  for each row execute function core.touch_updated_at();

create table knowledge.hub_comments (
  id uuid primary key default gen_random_uuid(),
  post_id uuid not null references knowledge.hub_posts (id) on delete cascade,
  author_id uuid not null references core.users (id),
  body text not null check (length(body) between 1 and 4000),
  created_at timestamptz not null default now()
);
create index hub_comments_post on knowledge.hub_comments (post_id, created_at);

-- A knowledge unit: draft (anyone) -> submitted (curator checked) -> approved (Bimad).
create table knowledge.units (
  id uuid primary key default gen_random_uuid(),
  kind text not null default 'fact'
    check (kind in ('fact', 'procedure', 'policy', 'lesson', 'contact', 'faq')),
  title text not null check (length(title) between 3 and 200),
  body text not null check (length(body) between 3 and 8000),
  -- lessons learned register
  what_happened text,
  do_next_time text,
  tags text[] not null default '{}',
  hat_id uuid references core.hats (id),
  source_post_id uuid references knowledge.hub_posts (id),
  status text not null default 'draft'
    check (status in ('draft', 'submitted', 'approved', 'rejected', 'retired')),
  proposed_by uuid references core.users (id),
  curated_by uuid references core.users (id),
  curated_at timestamptz,
  approved_by uuid references core.users (id),
  approved_at timestamptz,
  reject_reason text,
  review_on date,
  search tsvector generated always as (
    setweight(to_tsvector('english', coalesce(title, '')), 'A')
    || setweight(to_tsvector('english', coalesce(body, '') || ' ' || coalesce(what_happened, '')
       || ' ' || coalesce(do_next_time, '')), 'B')
  ) stored,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index units_search on knowledge.units using gin (search);
create index units_status on knowledge.units (status, updated_at desc);
create trigger units_touch before update on knowledge.units
  for each row execute function core.touch_updated_at();

-- Ask Imperium: every AI answer goes through the Verification Queue first.
create table knowledge.questions (
  id uuid primary key default gen_random_uuid(),
  asked_by uuid not null references core.users (id),
  question text not null check (length(question) between 3 and 1000),
  status text not null default 'pending'
    check (status in ('pending', 'answered', 'no_answer', 'rejected')),
  mode text check (mode in ('library', 'ai', 'search')),
  answer text,
  unit_ids uuid[] not null default '{}',
  draft_id uuid references ai.drafts (id),
  approved_answer_id uuid references ai.approved_answers (id),
  answered_at timestamptz,
  read_at timestamptz,
  created_at timestamptz not null default now()
);
create index questions_mine on knowledge.questions (asked_by, created_at desc);

create table knowledge.gaps (
  id uuid primary key default gen_random_uuid(),
  question text not null,
  question_id uuid references knowledge.questions (id),
  raised_by uuid references core.users (id),
  status text not null default 'open' check (status in ('open', 'filled', 'dismissed')),
  unit_id uuid references knowledge.units (id),
  note text,
  created_at timestamptz not null default now(),
  closed_at timestamptz
);

alter table ai.approved_answers add column search tsvector
  generated always as (to_tsvector('english', question)) stored;
create index approved_answers_search on ai.approved_answers using gin (search);

alter table work.decisions add column search tsvector
  generated always as (to_tsvector('english', title || ' ' || decision)) stored;

create table work.weekly_reports (
  id uuid primary key default gen_random_uuid(),
  week_start date not null unique,
  status text not null default 'running' check (status in ('running', 'ready', 'failed')),
  mode text not null default 'rules' check (mode in ('rules', 'ai')),
  headline text,
  sections jsonb not null default '[]',
  facts jsonb not null default '{}',
  ai_note text,
  cost_usd_micros bigint not null default 0,
  generated_at timestamptz,
  reviewed_at timestamptz,
  created_at timestamptz not null default now()
);

alter table knowledge.hub_posts enable row level security;
alter table knowledge.hub_comments enable row level security;
alter table knowledge.units enable row level security;
alter table knowledge.questions enable row level security;
alter table knowledge.gaps enable row level security;
alter table work.weekly_reports enable row level security;
