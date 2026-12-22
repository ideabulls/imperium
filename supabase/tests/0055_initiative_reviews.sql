-- 0055 One review per strategy and day, before the strategy proposals of that day.
begin;
do $$ begin
  if (select at_time from ops.schedules where key = 'strategy_monitor')
     >= (select at_time from ops.schedules where key = 'strategy_weekly') then
    raise exception 'the review must run before the proposals';
  end if;
  if not exists (select 1 from pg_constraint
                  where conrelid = 'work.initiative_reviews'::regclass and contype = 'u') then
    raise exception 'two reviews of one strategy on one day';
  end if;
end $$;
rollback;
