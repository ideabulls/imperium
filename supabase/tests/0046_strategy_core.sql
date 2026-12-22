-- 0046 Strategy core: initiatives, chain links, strategic inputs, settings.
begin;
insert into core.users (id, full_name, work_email, role, status) values
  ('00000000-0000-0000-0000-0000000046f0', 'Bimad', 'bimad46@example.com', 'founder', 'active'),
  ('00000000-0000-0000-0000-0000000046a1', 'Abdul', 'abdul46@example.com', 'employee', 'active'),
  ('00000000-0000-0000-0000-0000000046a2', 'Queen', 'queen46@example.com', 'employee', 'active');
insert into work.objectives (id, quarter, title) values
  ('00000000-0000-0000-0000-0000000046b1', '2027-Q1', 'Grow recurring revenue');

do $$
declare i uuid; n int;
begin
  insert into work.initiatives (title, category, objective_id, lead_id, contributor_ids,
      justification, benefit_amount, benefit_currency, starts_on, review_on, ends_on)
    values ('Win three hotel accounts', 'customer_acquisition',
      '00000000-0000-0000-0000-0000000046b1', '00000000-0000-0000-0000-0000000046a1',
      '{00000000-0000-0000-0000-0000000046a2}', 'Hotels asked twice this month.',
      15000000, 'NGN', '2027-01-11', '2027-01-25', '2027-03-31')
    returning id, number into i, n;
  if n < 1 then raise exception 'number not assigned'; end if;
  if (select status || '/' || health from work.initiatives where id = i) <> 'active/on_track' then
    raise exception 'defaults wrong';
  end if;
  insert into work.tasks (title, owner_id, initiative_id, state)
    values ('Visit hotel A', '00000000-0000-0000-0000-0000000046a1', i, 'suggested');
  insert into work.key_results (objective_id, title, target_value, initiative_id)
    values ('00000000-0000-0000-0000-0000000046b1', 'Hotel accounts signed', 3, i);
  insert into work.decisions (title, decision, decided_on, initiative_id)
    values ('Approve hotel push', 'Go', '2027-01-09', i);
  -- Closing needs an outcome note and a close time.
  update work.initiatives set status = 'succeeded', closed_at = now(),
         outcome_note = 'Two signed, one pending.' where id = i;
end $$;

do $$
declare
  o text := '00000000-0000-0000-0000-0000000046b1';
  l text := '00000000-0000-0000-0000-0000000046a1';
  base text := 'insert into work.initiatives (title, category, objective_id, lead_id, '
    || 'contributor_ids, justification, benefit_amount, benefit_currency, cost_amount, '
    || 'cost_currency, starts_on, review_on, ends_on, status, closed_at, outcome_note) values ';
  stmts text[] := array[
    format('(%L, %L, %L, %L, %L, %L, null, null, null, null, %L, %L, %L, %L, null, null)', 'Bad category', 'marketing', o, l, '{}', 'Because.', '2027-01-11', '2027-01-18', '2027-02-01', 'active'),
    format('(%L, %L, %L, %L, %L, %L, null, null, null, null, %L, %L, %L, %L, null, null)', 'Ends early', 'cost_reduction', o, l, '{}', 'Because.', '2027-01-11', '2027-01-18', '2027-01-01', 'active'),
    format('(%L, %L, %L, %L, %L, %L, null, null, null, null, %L, %L, %L, %L, null, null)', 'Review early', 'cost_reduction', o, l, '{}', 'Because.', '2027-01-11', '2027-01-04', '2027-02-01', 'active'),
    format('(%L, %L, %L, %L, %L, %L, null, null, null, null, %L, %L, %L, %L, null, null)', 'Lead twice', 'cost_reduction', o, l, '{' || l || '}', 'Because.', '2027-01-11', '2027-01-18', '2027-02-01', 'active'),
    format('(%L, %L, %L, %L, %L, %L, 100, null, null, null, %L, %L, %L, %L, null, null)', 'No currency', 'cost_reduction', o, l, '{}', 'Because.', '2027-01-11', '2027-01-18', '2027-02-01', 'active'),
    format('(%L, %L, %L, %L, %L, %L, null, null, 50, %L, %L, %L, %L, %L, null, null)', 'Bad currency', 'cost_reduction', o, l, '{}', 'Because.', 'usd', '2027-01-11', '2027-01-18', '2027-02-01', 'active'),
    format('(%L, %L, %L, %L, %L, %L, null, null, null, null, %L, %L, %L, %L, null, null)', 'Closed no time', 'cost_reduction', o, l, '{}', 'Because.', '2027-01-11', '2027-01-18', '2027-02-01', 'failed'),
    format('(%L, %L, %L, %L, %L, %L, null, null, null, null, %L, %L, %L, %L, now(), null)', 'Closed no note', 'cost_reduction', o, l, '{}', 'Because.', '2027-01-11', '2027-01-18', '2027-02-01', 'stopped'),
    format('(%L, %L, %L, %L, %L, %L, null, null, null, null, %L, %L, %L, %L, now(), null)', 'Open but closed', 'cost_reduction', o, l, '{}', 'Because.', '2027-01-11', '2027-01-18', '2027-02-01', 'active'),
    format('(%L, %L, null, %L, %L, %L, null, null, null, null, %L, %L, %L, %L, null, null)', 'No objective', 'cost_reduction', l, '{}', 'Because.', '2027-01-11', '2027-01-18', '2027-02-01', 'active')
  ];
  s text;
begin
  foreach s in array stmts loop
    begin
      execute base || s;
      raise exception 'should have failed: %', s using errcode = 'P0001';
    exception
      when check_violation or not_null_violation or foreign_key_violation then null;
      when sqlstate 'P0001' then raise;
    end;
  end loop;
end $$;

-- Strategic inputs are always Bimad-only.
do $$ begin
  insert into knowledge.hub_posts (author_id, kind, title, body, visibility)
    values ('00000000-0000-0000-0000-0000000046f0', 'strategic_input', 'Hotels',
            'I think hotels are our best segment.', 'bimad');
  begin
    insert into knowledge.hub_posts (author_id, kind, title, body, visibility)
      values ('00000000-0000-0000-0000-0000000046f0', 'strategic_input', 'Hotels',
              'Shared with everyone by mistake.', 'everyone');
    raise exception 'public strategic input allowed' using errcode = 'P0001';
  exception when check_violation then null;
  end;
end $$;

-- Approved defaults (the cap was raised from 15 to 20 in 0054).
do $$ begin
  if (select value from core.settings where key = 'strategy_monthly_cap_usd') <> '20'::jsonb
     or (select value from core.settings where key = 'strategy_max_proposals') <> '3'::jsonb
     or (select value->>'weekday' from core.settings where key = 'strategy_cadence') <> 'sat' then
    raise exception 'strategy settings wrong';
  end if;
end $$;
rollback;
