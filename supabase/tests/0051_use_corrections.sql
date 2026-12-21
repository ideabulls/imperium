-- 0051 The start date is set and a draft says what Imperium had read.
begin;
do $$ declare d ai.drafts; begin
  if (select value #>> '{}' from core.settings where key = 'corrections_from') is distinct from '2027-02-22' then
    raise exception 'no start date';
  end if;
  insert into ai.drafts (capability_key, title, body) values ('followup.question', 'x', '{}') returning * into d;
  if d.read_corrections <> '{}' or d.used_ids <> '{}' then raise exception 'not empty by default'; end if;
end $$;
rollback;
