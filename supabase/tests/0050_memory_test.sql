-- 0050 Memory test: an approved question with a record needs an answer and key terms.
begin;
insert into knowledge.test_questions (topic, question, status, confirmed_at)
  values ('vendors', 'Who prints our brochures?', 'approved', now());
do $$ begin
  begin
    insert into knowledge.test_questions (topic, question, record_kind, record_id, status, confirmed_at)
      values ('vendors', 'Who prints our cards?', 'knowledge', gen_random_uuid(), 'approved', now());
    raise exception 'approved without an answer';
  exception when check_violation then null;
  end;
  begin
    insert into knowledge.test_results (run_id, run_label, question_id, topic, question, mark)
      select gen_random_uuid(), 'Day 1', id, topic, question, 'correct' from knowledge.test_questions;
    raise exception 'marked before it was answered';
  exception when check_violation then null;
  end;
  if (select count(*) from pg_class where oid in ('knowledge.test_questions'::regclass,
        'knowledge.test_results'::regclass) and relrowsecurity) <> 2 then
    raise exception 'row level security is off';
  end if;
  if not exists (select 1 from ops.schedules where key = 'memory_test' and active) then
    raise exception 'not scheduled';
  end if;
end $$;
rollback;
