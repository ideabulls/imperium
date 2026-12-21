-- 0048 Learning links: corrections, task recommendations, actual benefit.
begin;
insert into core.users (id, full_name, work_email, role, status) values
  ('00000000-0000-0000-0000-0000000048a1', 'Abdul', 'abdul48@example.com', 'employee', 'active');
insert into work.objectives (id, quarter, title) values
  ('00000000-0000-0000-0000-0000000048b1', '2027-Q1', 'Grow recurring revenue');
insert into ai.drafts (id, capability_key, title, body) values
  ('00000000-0000-0000-0000-0000000048d1', 'task.from_log', 'Suggested task', '{}');
insert into work.tasks (id, title, owner_id, source_draft_id, state, proof) values
  ('00000000-0000-0000-0000-0000000048e1', 'Call hotel A',
   '00000000-0000-0000-0000-0000000048a1', '00000000-0000-0000-0000-0000000048d1',
   'done', 'Notes');
insert into work.initiatives (id, title, category, objective_id, lead_id, justification,
    starts_on, review_on, ends_on) values
  ('00000000-0000-0000-0000-0000000048c1', 'Win hotels', 'customer_acquisition',
   '00000000-0000-0000-0000-0000000048b1', '00000000-0000-0000-0000-0000000048a1',
   'Hotels asked twice.', '2027-01-11', '2027-01-25', '2027-03-31');

do $$
declare
  d text := 'update ai.drafts set ';
  t text := 'update work.tasks set ';
  i text := 'update work.initiatives set ';
  bad text;
begin
  foreach bad in array array[
    d || 'mistake_type = ''wrong_fact''',                             -- not decided yet
    d || 'status = ''rejected'', mistake_type = ''silly''',
    d || 'status = ''rejected'', repeats_mistake = true',             -- repeat of what?
    t || 'helped = ''yes''',                                          -- not verified yet
    t || 'state = ''verified'', helped = ''maybe''',
    i || 'imperium_share = ''mainly''',                               -- still running
    i || 'status = ''succeeded'', closed_at = now(), outcome_note = ''Done'', '
      || 'actual_benefit_amount = 5'                                  -- no currency or evidence
  ] loop
    begin
      execute bad;
    exception when check_violation then continue;
    end;
    raise exception 'accepted: %', bad;
  end loop;
end $$;

update ai.drafts set status = 'edited_approved', mistake_type = 'wrong_person',
       correction_note = 'Queen owns this', repeats_mistake = true;
update work.tasks set state = 'verified', helped = 'too_early';
update work.initiatives set status = 'succeeded', closed_at = now(), outcome_note = 'Two signed',
       actual_benefit_amount = 5000000, actual_benefit_currency = 'NGN',
       actual_benefit_evidence = 'Invoices 114 and 115', imperium_share = 'partly';

-- Deleting a draft (demo data) leaves the task in place.
delete from ai.drafts where id = '00000000-0000-0000-0000-0000000048d1';
do $$ begin
  if (select source_draft_id from work.tasks where id = '00000000-0000-0000-0000-0000000048e1')
     is not null then raise exception 'draft link kept'; end if;
end $$;
rollback;
