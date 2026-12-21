-- 0048 Learning links (Intelligence Maturity Monitor part 1, Bimad 2026-12-21).
-- Saves, at the moment it happens, what cannot be rebuilt later: what was wrong
-- with a draft, which recommendation a task came from, whether it helped, and
-- what a closed strategy really brought in. No existing value is changed.

-- What was wrong when Bimad edits or rejects a draft.
alter table ai.drafts
  add column mistake_type text check (mistake_type in (
    'wrong_fact', 'outdated_fact', 'wrong_person', 'wrong_priority', 'not_useful', 'wording')),
  add column correction_note text check (length(correction_note) <= 1000),
  add column repeats_mistake boolean not null default false,
  add constraint drafts_correction_decided check (
    mistake_type is null or status in ('edited_approved', 'rejected')),
  add constraint drafts_repeat_typed check (not repeats_mistake or mistake_type is not null);
create index drafts_corrections on ai.drafts (decided_at desc) where mistake_type is not null;

-- The recommendation a task came from, and Bimad's verdict on that recommendation.
alter table work.tasks
  add column source_draft_id uuid references ai.drafts (id) on delete set null,
  add column helped text check (helped in ('yes', 'no', 'too_early')),
  add constraint tasks_helped_verified check (helped is null or state = 'verified');
create index tasks_source_draft on work.tasks (source_draft_id) where source_draft_id is not null;

-- Strategy tasks already carry their strategy, so this link is certain.
update work.tasks t set source_draft_id = i.source_draft_id
  from work.initiatives i
 where i.id = t.initiative_id and t.source = 'ai' and i.source_draft_id is not null;

-- What a closed strategy brought in, with its evidence and Imperium's share.
alter table work.initiatives
  add column actual_benefit_amount numeric(16, 2),
  add column actual_benefit_currency char(3) check (actual_benefit_currency ~ '^[A-Z]{3}$'),
  add column actual_benefit_evidence text check (length(actual_benefit_evidence) <= 2000),
  add column imperium_share text check (imperium_share in ('none', 'partly', 'mainly')),
  add constraint initiatives_actual_complete check (
    actual_benefit_amount is null
    or (actual_benefit_currency is not null and actual_benefit_evidence is not null)),
  add constraint initiatives_actual_closed check (
    status not in ('active', 'paused')
    or (actual_benefit_amount is null and imperium_share is null));
