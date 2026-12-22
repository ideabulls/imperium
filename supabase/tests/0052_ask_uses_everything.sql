-- 0052 Posts are searchable; questions and answers have safe defaults.
begin;
do $$ begin
  if not (to_tsvector('english', 'x') is not null and exists (
      select 1 from information_schema.columns where table_schema = 'knowledge'
         and table_name = 'hub_posts' and column_name = 'search' and is_generated = 'ALWAYS')) then
    raise exception 'posts are not searchable';
  end if;
  if (select column_default from information_schema.columns where table_schema = 'ai'
       and table_name = 'approved_answers' and column_name = 'founder_only') <> 'false' then
    raise exception 'founder_only default';
  end if;
end $$;
rollback;
