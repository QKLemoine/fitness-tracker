-- Activity store for fitness-tracker. Run once on a new Supabase project
-- (scripts/setup_supabase.py does it, or paste into the SQL editor).
-- Writes come only from scripts holding the secret key, which bypasses row level
-- security. Reads: the owner (signed in) sees everything; anyone sees public_summary.

create table if not exists public.activities (
  id          text primary key,              -- first source id, e.g. strava:123, google:abc
  start_date  timestamptz not null,
  sport_type  text,
  source      text,
  data        jsonb not null,                -- the full record (see scripts/store.py)
  updated_at  timestamptz not null default now()
);
create index if not exists activities_start_date on public.activities (start_date desc);

-- What the dashboard loads: one document, rebuilt by scripts/build.py.
create table if not exists public.dashboard (
  id          int primary key default 1 check (id = 1),
  data        jsonb not null,
  updated_at  timestamptz not null default now()
);

-- Route-free totals for the portfolio and other public uses.
create table if not exists public.public_summary (
  id          int primary key default 1 check (id = 1),
  data        jsonb not null,
  updated_at  timestamptz not null default now()
);

alter table public.activities     enable row level security;
alter table public.dashboard      enable row level security;
alter table public.public_summary enable row level security;

-- The owner's email; scripts/setup_supabase.py substitutes it.
create or replace function public.is_owner() returns boolean
  language sql stable security definer set search_path = ''
  as $$ select coalesce(auth.jwt() ->> 'email', '') = '__OWNER_EMAIL__' $$;

drop policy if exists owner_reads_activities on public.activities;
create policy owner_reads_activities on public.activities
  for select to authenticated using ((select public.is_owner()));

drop policy if exists owner_reads_dashboard on public.dashboard;
create policy owner_reads_dashboard on public.dashboard
  for select to authenticated using ((select public.is_owner()));

drop policy if exists anyone_reads_summary on public.public_summary;
create policy anyone_reads_summary on public.public_summary
  for select to anon, authenticated using (true);

revoke insert, update, delete on public.activities, public.dashboard, public.public_summary from anon, authenticated;
