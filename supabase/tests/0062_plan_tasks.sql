-- 0062 One open proposal per quarter, decided changes are locked, no task twice.
begin;
do $$
declare
  u uuid; p uuid; q uuid; i uuid; t uuid;
begin
  insert into core.users (full_name, work_email, role, status)
    values ('Task Founder', 'task-founder@example.com', 'founder', 'active') returning id into u;
  insert into work.plans (year, version, status, created_by)
    values (2031, 1, 'pending_approval', u) returning id into p;
  insert into work.task_proposals (kind, plan_id, period, created_by)
    values ('quarter', p, '2031-Q1', u) returning id into q;
  begin
    insert into work.task_proposals (kind, plan_id, period, created_by)
      values ('quarter', p, '2031-Q1', u);
    raise exception 'two open proposals for one quarter';
  exception when unique_violation then null;
  end;
  insert into work.task_proposal_items (proposal_id, action, content, original)
    values (q, 'new', '{}', '{}') returning id into i;
  insert into work.tasks (title, state, proposal_item_id) values ('Once', 'approved', i)
    returning id into t;
  begin
    insert into work.tasks (title, state, proposal_item_id) values ('Twice', 'approved', i);
    raise exception 'one item became two tasks';
  exception when unique_violation then null;
  end;
  begin
    update work.task_proposal_items set decision = 'approved', decided_by = u,
      decided_at = now() where id = i;
    raise exception 'approved without a task';
  exception when check_violation then null;
  end;
  update work.task_proposal_items set decision = 'approved', task_id = t, decided_by = u,
    decided_at = now() where id = i;
  begin
    update work.task_proposal_items set content = '{"title": "x"}' where id = i;
    raise exception 'a decided item was changed';
  exception when raise_exception then
    if sqlerrm <> 'a decided task change is locked' then raise; end if;
  end;
end $$;
rollback;
