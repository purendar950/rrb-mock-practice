-- Optional hardening for the StudyPlanner Supabase project. Run in the Supabase SQL Editor.
-- schema.sql is untouched; this file is separate so you can review each block before running it.

-- 1) Faster incremental sync (attempts for one user, newest first).
create index if not exists attempts_user_updated_idx
  on public.attempts (user_id, updated_ms desc);

-- 2) Cap the size of per-attempt JSON so one client bug cannot store megabytes per row.
--    NOT VALID = only checked for new/updated rows, so existing rows can never make this fail.
do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'attempts_json_size') then
    alter table public.attempts
      add constraint attempts_json_size check (
        octet_length(coalesce(answers::text, '')) < 200000 and
        octet_length(coalesce(q_time::text, ''))  < 200000 and
        octet_length(coalesce(test_desc::text, '')) < 200000
      ) not valid;
  end if;
end $$;

-- 3) Unique usernames (case-insensitive). If this fails, you have duplicates. Find them with:
--      select lower(username), count(*) from public.profiles
--      where username is not null group by 1 having count(*) > 1;
create unique index if not exists profiles_username_uq
  on public.profiles (lower(username)) where username is not null;

-- 4) Create the profile row automatically on signup (the app can still update it afterwards).
create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (id, email, updated_ms)
  values (new.id, new.email, (extract(epoch from now()) * 1000)::bigint)
  on conflict (id) do nothing;
  return new;
end $$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();
