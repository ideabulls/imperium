begin;
insert into core.users (id, full_name, work_email, status) values
  ('00000000-0000-0000-0000-0000000000a1', 'Queen', 'queen@example.com', 'active'),
  ('00000000-0000-0000-0000-0000000000a2', 'Joy', 'joy@example.com', 'active');
insert into core.hat_assignments (hat_id, owner_id, backup_id, starts_on)
  select id, '00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-0000000000a2', '2027-01-01'
    from core.hats where key = 'coordination';
insert into core.holidays (day, name) values ('2027-01-01', 'New Year''s Day');
insert into core.leave_entries (user_id, kind, starts_on, ends_on) values
  ('00000000-0000-0000-0000-0000000000a1', 'casual', '2027-01-06', '2027-01-06');
insert into core.leave_entries (user_id, kind, starts_on, ends_on, half_day) values
  ('00000000-0000-0000-0000-0000000000a1', 'casual', '2027-01-07', '2027-01-07', 'morning');

do $$
declare hat uuid := (select id from core.hats where key = 'coordination');
begin
  if (select count(*) from core.hats) <> 12 then raise exception 'expected 12 hats'; end if;
  if core.is_working_day('2027-01-01') then raise exception 'holiday counted as working day'; end if;
  if core.is_working_day('2027-01-02') then raise exception 'Saturday counted as working day'; end if;
  if not core.is_working_day('2027-01-04') then raise exception 'Monday not a working day'; end if;
  if core.is_working_day('2027-01-06', '00000000-0000-0000-0000-0000000000a1') then raise exception 'leave day counted'; end if;
  if not core.is_working_day('2027-01-07', '00000000-0000-0000-0000-0000000000a1') then raise exception 'half day should still be a working day'; end if;
  -- Thu 31 Dec 2026 to Tue 5 Jan 2027: Fri 1 Jan holiday, weekend -> Mon 4, Tue 5 = 2.
  if core.working_days_between('2026-12-31', '2027-01-05') <> 2 then raise exception 'working day count wrong'; end if;
  if core.hat_responder(hat, '2027-01-06') <> '00000000-0000-0000-0000-0000000000a2' then raise exception 'backup should answer on leave'; end if;
  if core.hat_responder(hat, '2027-01-05') <> '00000000-0000-0000-0000-0000000000a1' then raise exception 'owner should answer'; end if;
end $$;

do $$ begin
  insert into core.leave_entries (user_id, kind, starts_on, ends_on, half_day) values
    ('00000000-0000-0000-0000-0000000000a1', 'annual', '2027-01-10', '2027-01-12', 'morning');
  raise exception 'multi-day half-day leave was allowed';
exception when check_violation then null; end $$;

insert into core.founder_leave (starts_on, ends_on) values ('2027-02-01', '2027-02-05');
do $$ begin
  if not core.founder_on_leave('2027-02-03') then raise exception 'founder leave not detected'; end if;
  if core.founder_on_leave('2027-02-08') then raise exception 'founder leave over-reported'; end if;
end $$;
rollback;
