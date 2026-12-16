-- 0009 storage: private buckets. All file access is through 10-minute signed
-- links issued by the API after a permission check; nothing is public.
do $$
begin
  if exists (select 1 from information_schema.tables
              where table_schema = 'storage' and table_name = 'buckets') then
    insert into storage.buckets (id, name, public, file_size_limit) values
      ('knowledge-originals', 'knowledge-originals', false, 52428800),
      ('attachments', 'attachments', false, 20971520),
      ('avatars', 'avatars', false, 2097152),
      ('exports', 'exports', false, 209715200)
    on conflict (id) do nothing;
  end if;
end $$;
