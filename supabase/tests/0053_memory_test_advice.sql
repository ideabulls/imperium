-- 0053 A problem needs no verified answer, and is marked on usefulness.
begin;
insert into knowledge.test_questions (kind, topic, question, status, confirmed_at)
  values ('problem', 'customers', 'How do we win back a client who left?', 'approved', now());
insert into knowledge.test_results (run_id, run_label, question_id, kind, topic, question, status, mark)
  select gen_random_uuid(), 'Day 1', id, kind, topic, question, 'answered', 'useful'
    from knowledge.test_questions where kind = 'problem';
do $$ begin
  update knowledge.test_results set mark = 'correct';
  raise exception 'advice was marked as a fact';
exception when check_violation then null;
end $$;
rollback;
