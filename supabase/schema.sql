-- Supabase schema for Mock Matrix Hub cloud attempt sync.
-- Safe to run multiple times. Run in Supabase SQL Editor.

create table if not exists public.attempts (
  user_id uuid not null references auth.users(id) on delete cascade,
  att_key text not null,
  status text,
  score numeric,
  max_score numeric,
  total int,
  right_q int,
  wrong_q int,
  skip_q int,
  answers jsonb,
  marked jsonb,
  checked jsonb,
  q_time jsonb,
  sec_idx int,
  q_idx int,
  iface text,
  run_mode text,
  no_timer boolean,
  test_desc jsonb,
  scheme jsonb,
  updated_ms bigint,
  primary key (user_id, att_key)
);

grant select, insert, update, delete on public.attempts to authenticated;
alter table public.attempts enable row level security;

drop policy if exists "own attempts select" on public.attempts;
create policy "own attempts select" on public.attempts for select using (auth.uid() = user_id);
drop policy if exists "own attempts insert" on public.attempts;
create policy "own attempts insert" on public.attempts for insert with check (auth.uid() = user_id);
drop policy if exists "own attempts update" on public.attempts;
create policy "own attempts update" on public.attempts for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
drop policy if exists "own attempts delete" on public.attempts;
create policy "own attempts delete" on public.attempts for delete using (auth.uid() = user_id);

-- User profiles (editable from the app's Profile screen)
create table if not exists public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  email text,
  full_name text,
  username text,
  mobile text,
  updated_ms bigint
);

grant select, insert, update, delete on public.profiles to authenticated;
alter table public.profiles enable row level security;

drop policy if exists "own profile select" on public.profiles;
create policy "own profile select" on public.profiles for select using (auth.uid() = id);
drop policy if exists "own profile insert" on public.profiles;
create policy "own profile insert" on public.profiles for insert with check (auth.uid() = id);
drop policy if exists "own profile update" on public.profiles;
create policy "own profile update" on public.profiles for update using (auth.uid() = id) with check (auth.uid() = id);
drop policy if exists "own profile delete" on public.profiles;
create policy "own profile delete" on public.profiles for delete using (auth.uid() = id);
