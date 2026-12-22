-- 0052 Everything shared is knowledge, and Ask Imperium gives advice (Bimad 2026-12-22).
alter table knowledge.hub_posts add column search tsvector generated always as (
  setweight(to_tsvector('english', title), 'A') || setweight(to_tsvector('english', body), 'B')
) stored;
create index hub_posts_search on knowledge.hub_posts using gin (search);

-- An advice question is answered from the whole picture of the company.
alter table knowledge.questions add column advice boolean not null default false;

-- An answer to Bimad may rest on posts shared only with Bimad and on Daily Logs,
-- so staff never see it, find it or get it again.
alter table ai.approved_answers add column founder_only boolean not null default false;
