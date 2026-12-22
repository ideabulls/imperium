-- 0053 The memory test asks facts and real business problems (Bimad 2026-12-22).
-- Whatever was shared may hold the answer, so a question no longer names a record.
alter table knowledge.test_questions
  add column kind text not null default 'fact' check (kind in ('fact', 'problem'));

-- The old rules about records go; a fact without an answer goes back to draft.
do $$ declare c text; begin
  for c in select conname from pg_constraint
            where conrelid = 'knowledge.test_questions'::regclass and contype = 'c'
              and pg_get_constraintdef(oid) like '%record_id%' loop
    execute format('alter table knowledge.test_questions drop constraint %I', c);
  end loop;
end $$;
alter table knowledge.test_questions drop column record_kind, drop column record_id;
update knowledge.test_questions set status = 'draft', approved_by = null, confirmed_at = null
 where status = 'approved'
   and (length(trim(coalesce(expected_answer, ''))) = 0 or cardinality(key_terms) = 0);
alter table knowledge.test_questions add constraint test_questions_fact_has_answer check (
  status <> 'approved' or kind = 'problem'
  or (length(trim(coalesce(expected_answer, ''))) > 0 and cardinality(key_terms) > 0));

-- record_title is now the record that held the answer when it was asked, if any.
alter table knowledge.test_results
  add column kind text not null default 'fact' check (kind in ('fact', 'problem'));
alter table knowledge.test_results drop constraint test_results_mark_check;
alter table knowledge.test_results add constraint test_results_mark_check check (
  case kind when 'problem' then mark in ('useful', 'partly_useful', 'not_useful')
  else mark in ('correct', 'incorrect', 'unsupported', 'outdated', 'retrieval_failure',
                'coverage_gap') end);
