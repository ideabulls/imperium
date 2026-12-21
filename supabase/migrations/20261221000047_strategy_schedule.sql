-- 0047 Weekly strategy review (Sprint S11): Saturday 08:00 WAT, ready for
-- Bimad's Saturday strategic review. Runs strategy.propose (at most
-- strategy_max_proposals drafts, inside the strategy_monthly_cap_usd sub-cap).
insert into ops.schedules (key, description, days, at_time, job_kind) values
  ('strategy_weekly', 'Strategic Advisory Panel: weekly strategy review', '{sat}', '08:00',
   'strategy.propose')
on conflict (key) do nothing;
