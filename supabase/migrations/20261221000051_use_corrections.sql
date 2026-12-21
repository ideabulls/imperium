-- 0051 Imperium reads past corrections (Intelligence Maturity Monitor part 4,
-- Bimad 2026-12-21). From this day the daily brief reads recent corrections,
-- relevant approved knowledge and decisions, and strategy reviews read corrections.
-- It starts after the 30-day baseline, so before and after can be compared.
insert into core.settings (key, value) values ('corrections_from', '"2027-02-22"')
on conflict (key) do nothing;

-- What Imperium had read when it wrote a draft. A stored correction is not an
-- applied one: this shows whether it was at least available.
alter table ai.drafts
  add column read_corrections uuid[] not null default '{}',
  add column used_ids uuid[] not null default '{}';
