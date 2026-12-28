-- 0061 A decided plan version is locked, and only one is in force.
begin;
do $$
declare
  u uuid; a uuid; b uuid; i uuid;
begin
  insert into core.users (full_name, work_email, role, status)
    values ('Plan Founder', 'plan-founder@example.com', 'founder', 'active') returning id into u;
  insert into work.plans (year, version, status, created_by)
    values (2030, 1, 'pending_approval', u) returning id into a;
  insert into work.plan_items (plan_id, kind, period, content, original)
    values (a, 'strategy', '2030', '{"title": "x"}', '{"title": "x"}') returning id into i;
  update work.plan_items set content = '{"title": "y"}' where id = i;
  update work.plans set status = 'active', decided_by = u, decided_at = now(),
    effective_on = '2030-01-01' where id = a;

  begin
    update work.plan_items set content = '{"title": "z"}' where id = i;
    raise exception 'an approved item was changed';
  exception when raise_exception then
    if sqlerrm <> 'plan version is locked' then raise; end if;
  end;
  begin
    delete from work.plan_items where id = i;
    raise exception 'an approved item was deleted';
  exception when raise_exception then
    if sqlerrm <> 'plan version is locked' then raise; end if;
  end;
  begin
    update work.plans set decision_note = 'later' where id = a;
    raise exception 'an approved plan was changed';
  exception when raise_exception then
    if sqlerrm <> 'plan version is locked' then raise; end if;
  end;
  begin
    update work.plans set status = 'pending_approval' where id = a;
    raise exception 'an active plan was reopened';
  exception when raise_exception then
    if sqlerrm not like 'a active plan cannot become%' then raise; end if;
  end;
  begin
    delete from work.plans where id = a;
    raise exception 'a plan was deleted';
  exception when raise_exception then
    if sqlerrm <> 'plan versions are kept' then raise; end if;
  end;
  begin
    insert into work.plans (year, version, status, created_by, decided_by, decided_at, effective_on)
      values (2030, 2, 'active', u, u, now(), '2030-01-01');
    raise exception 'two versions in force';
  exception when unique_violation then null;
  end;
  update work.plans set status = 'superseded', superseded_at = now() where id = a;
  insert into work.plans (year, version, status, created_by, decided_by, decided_at, effective_on)
    values (2030, 2, 'active', u, u, now(), '2030-01-01') returning id into b;
end $$;
rollback;
