-- 0054 Strategic Intelligence Note (Bimad 2026-12-22, update 2 of 4).
-- What Imperium suspects but cannot prove yet is kept, so evidence can add up over
-- weeks. Imperium moves a hypothesis between unproven, supported and weakened;
-- only Bimad confirms or rejects one. Bimad alone sees them.
create table work.hypotheses (
  id uuid primary key default gen_random_uuid(),
  number int generated always as identity unique,
  kind text not null check (kind in ('opportunity', 'risk', 'explanation')),
  statement text not null check (length(trim(statement)) between 3 and 500),
  status text not null default 'unproven'
    check (status in ('unproven', 'supported', 'weakened', 'confirmed', 'rejected')),
  -- ["another explanation"]
  rivals jsonb not null default '[]' check (jsonb_typeof(rivals) = 'array'),
  -- [{"record": "hub_post", "id": "...", "who": "...", "day": "...", "title": "...", "shows": "..."}]
  evidence_for jsonb not null default '[]' check (jsonb_typeof(evidence_for) = 'array'),
  evidence_against jsonb not null default '[]' check (jsonb_typeof(evidence_against) = 'array'),
  -- [{"what": "...", "person": "...", "question": "..."}]
  missing jsonb not null default '[]' check (jsonb_typeof(missing) = 'array'),
  -- words and synonyms that find later records on the same subject
  search_words text not null default '',
  first_seen date not null,
  last_seen date not null,
  verdict_note text check (length(verdict_note) <= 1000),
  decided_at timestamptz,
  decided_by uuid references core.users (id),
  -- the strategy proposal it led to
  draft_id uuid references ai.drafts (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint hypotheses_verdict check (
    (status in ('confirmed', 'rejected')) = (decided_by is not null)
    and (decided_by is null) = (decided_at is null)),
  constraint hypotheses_rejected_why check (status <> 'rejected' or verdict_note is not null)
);
create index hypotheses_open on work.hypotheses (last_seen desc)
  where status not in ('confirmed', 'rejected');
create trigger hypotheses_touch before update on work.hypotheses
  for each row execute function core.touch_updated_at();
alter table work.hypotheses enable row level security;

-- The note belongs to the day's brief.
alter table work.briefs add column note jsonb;

-- The note shares the strategy budget. A cap that Bimad changed stays as it is.
update core.settings set value = '20' where key = 'strategy_monthly_cap_usd' and value = '15';
