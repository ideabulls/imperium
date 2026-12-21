-- 0045 Employee profiles: defaults, constraints, schedule and capacity helpers,
-- primary/secondary areas, and profile corrections through Company Context.
begin;
insert into core.users (id, full_name, work_email, status) values
  ('00000000-0000-0000-0000-0000000045a1', 'Queen', 'queen45@example.com', 'active'),
  ('00000000-0000-0000-0000-0000000045a2', 'Abdul', 'abdul45@example.com', 'active');
insert into core.hat_assignments (hat_id, owner_id, starts_on)
  select id, '00000000-0000-0000-0000-0000000045a1', '2027-01-01' from core.hats where key = 'coordination';
insert into core.holidays (day, name) values ('2027-01-01', 'New Year''s Day');
insert into core.leave_entries (user_id, kind, starts_on, ends_on) values
  ('00000000-0000-0000-0000-0000000045a1', 'casual', '2027-01-06', '2027-01-06');

-- Defaults come from the trigger on core.users.
do $$
declare p core.employee_profiles;
begin
  select * into p from core.employee_profiles where user_id = '00000000-0000-0000-0000-0000000045a1';
  if p.user_id is null then raise exception 'new user did not get a profile'; end if;
  if p.capacity_points <> 20 then raise exception 'default capacity should be 20'; end if;
  if p.working_days <> '{1,2,3,4,5}'::smallint[] then raise exception 'default week should be Mon-Fri'; end if;
  if p.start_time <> '08:00' or p.end_time <> '18:00' then raise exception 'default hours wrong'; end if;
  if p.skills <> '[]'::jsonb or p.kpi_targets <> '{}'::jsonb then raise exception 'json defaults wrong'; end if;
  if (select weight from core.hat_assignments where owner_id = p.user_id) <> 'primary' then
    raise exception 'assignments should default to primary';
  end if;
end $$;

-- A full profile saves.
do $$
begin
  update core.employee_profiles set
    job_title = 'Client and vendor coordinator',
    job_description = 'Coordinates clients, vendors, logistics and invoice follow-up.',
    skills = '[{"name": "Negotiation", "level": "expert"}]',
    years_in_role = 3.5, decision_authority = 'Approves vendor quotes',
    spend_limit = 500000, spend_currency = 'NGN',
    reports_to = '00000000-0000-0000-0000-0000000045a2',
    may_direct = '{00000000-0000-0000-0000-0000000045a2}',
    outside_projects = '{"Auditor liaison"}',
    working_days = '{1,2,3,4,5,6}', capacity_points = 24,
    kpi_targets = '{"done_on_time": 85}'
  where user_id = '00000000-0000-0000-0000-0000000045a1';
  if core.weekly_capacity('00000000-0000-0000-0000-0000000045a1') <> 24 then raise exception 'capacity not read'; end if;
  -- Saturday on a personal schedule does not override the company Mon-Fri calendar.
  if core.works_on('00000000-0000-0000-0000-0000000045a1', '2027-01-09') then
    raise exception 'Saturday should stay off under the company calendar';
  end if;
end $$;

-- Schedule, holiday and leave.
do $$
declare q uuid := '00000000-0000-0000-0000-0000000045a1';
        a uuid := '00000000-0000-0000-0000-0000000045a2';
begin
  update core.employee_profiles set working_days = '{1,2,3,4}' where user_id = a;  -- Abdul off Fridays
  if not core.works_on(a, '2027-01-04') then raise exception 'Monday should be a working day'; end if;
  if core.works_on(a, '2027-01-08') then raise exception 'Friday off schedule counted'; end if;
  if core.works_on(a, '2027-01-01') then raise exception 'holiday counted'; end if;
  if core.works_on(q, '2027-01-06') then raise exception 'leave day counted'; end if;
  if core.works_on(q, '2027-01-10') then raise exception 'Sunday counted'; end if;
  delete from core.employee_profiles where user_id = a;
  if not core.works_on(a, '2027-01-08') then raise exception 'no profile should mean company week'; end if;
  if core.weekly_capacity(a) <> 20 then raise exception 'no profile should mean capacity 20'; end if;
end $$;

-- Constraint checks: each statement must fail.
do $$
declare
  q uuid := '00000000-0000-0000-0000-0000000045a1';
  stmts text[] := array[
    format('update core.employee_profiles set capacity_points = 0 where user_id = %L', q),
    format('update core.employee_profiles set capacity_points = 201 where user_id = %L', q),
    format('update core.employee_profiles set working_days = ''{0,1}'' where user_id = %L', q),
    format('update core.employee_profiles set working_days = ''{}'' where user_id = %L', q),
    format('update core.employee_profiles set start_time = ''18:00'', end_time = ''08:00'' where user_id = %L', q),
    format('update core.employee_profiles set reports_to = user_id where user_id = %L', q),
    format('update core.employee_profiles set may_direct = array[user_id] where user_id = %L', q),
    format('update core.employee_profiles set spend_limit = 100, spend_currency = null where user_id = %L', q),
    format('update core.employee_profiles set spend_currency = ''ngn'' where user_id = %L', q),
    format('update core.employee_profiles set spend_limit = -1 where user_id = %L', q),
    format('update core.employee_profiles set years_in_role = -1 where user_id = %L', q),
    format('update core.employee_profiles set skills = ''{}'' where user_id = %L', q),
    format('update core.employee_profiles set kpi_targets = ''[]'' where user_id = %L', q),
    format('update core.employee_profiles set job_title = ''x'' where user_id = %L', q),
    format('update core.hat_assignments set weight = ''tertiary'' where owner_id = %L', q),
    format('insert into knowledge.hub_posts (author_id, kind, title, body, visibility, review_status) values (%L, ''profile_update'', ''Missing duty'', ''I also handle customs.'', ''everyone'', ''pending'')', q),
    format('insert into knowledge.hub_posts (author_id, kind, title, body, visibility) values (%L, ''profile_update'', ''Missing duty'', ''I also handle customs.'', ''bimad'')', q),
    format('insert into knowledge.hub_posts (author_id, kind, title, body, visibility, review_status) values (%L, ''profile_update'', ''Missing duty'', ''I also handle customs.'', ''bimad'', ''maybe'')', q)
  ];
  s text;
begin
  foreach s in array stmts loop
    begin
      execute s;
      raise exception 'should have failed: %', s using errcode = 'P0001';
    exception
      when check_violation or foreign_key_violation or invalid_text_representation then null;
      when sqlstate 'P0001' then raise;
    end;
  end loop;
end $$;

-- A valid profile correction goes to Bimad as pending; ordinary posts are unchanged.
do $$
declare q uuid := '00000000-0000-0000-0000-0000000045a1';
begin
  insert into knowledge.hub_posts (author_id, kind, title, body, visibility, review_status)
    values (q, 'profile_update', 'Missing duty', 'I also handle customs clearance.', 'bimad', 'pending');
  insert into knowledge.hub_posts (author_id, title, body) values (q, 'Client visit', 'Visited a client today.');
  if (select count(*) from knowledge.hub_posts where author_id = q and kind = 'profile_update' and review_status = 'pending') <> 1 then
    raise exception 'pending correction not stored';
  end if;
  if (select review_status from knowledge.hub_posts where author_id = q and kind = 'context') is not null then
    raise exception 'ordinary post should have no review state';
  end if;
  update knowledge.hub_posts set review_status = 'approved', reviewed_at = now()
    where author_id = q and kind = 'profile_update';
end $$;

-- A second profile for one user must fail.
do $$ begin
  insert into core.employee_profiles (user_id) values ('00000000-0000-0000-0000-0000000045a1');
  raise exception 'duplicate profile allowed' using errcode = 'P0001';
exception when unique_violation then null;
end $$;
rollback;
