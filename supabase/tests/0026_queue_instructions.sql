begin;
insert into core.users (id, full_name, work_email, status) values
  ('00000000-0000-0000-0000-0000000000c1', 'Joy', 'joy@example.com', 'active');
insert into work.instruction_sheets (user_id, day) values ('00000000-0000-0000-0000-0000000000c1', '2027-01-04');
do $$ begin
  insert into work.instruction_sheets (user_id, day) values ('00000000-0000-0000-0000-0000000000c1', '2027-01-04');
  raise exception 'two sheets for one day allowed';
exception when unique_violation then null;
end $$;
do $$ begin
  insert into work.weekly_commitments (user_id, week_start, rank, outcome)
    values ('00000000-0000-0000-0000-0000000000c1', '2027-01-05', 1, 'Tuesday week');
  raise exception 'non-Monday week allowed';
exception when check_violation then null;
end $$;
insert into ai.drafts (capability_key, title, body, risk) values ('instruction.item', 'x', '{}', 'low');
rollback;
