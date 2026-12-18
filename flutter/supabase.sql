-- DropRadar 정규화 스키마
-- Supabase 대시보드 → SQL Editor에 붙여넣고 Run 하세요. (다시 실행해도 안전)
--
--   auth.users ─1:N─ prize_favorites ─N:1─ prize_events ─N:1─ event_categories
--
--   auth.users        회원 (Supabase Auth가 관리, 별도 회원 테이블 없음)
--   event_categories  카테고리 (이름만, 중복 없음)
--   prize_events      경품 이벤트 정보는 여기 한 곳에만 (RSS guid가 PK)
--   prize_favorites   회원↔이벤트 연결만 (user_id, event_id, 추가일)
--
-- 같은 이벤트를 여러 회원이 즐겨찾기해도 이벤트 정보는 1행만 저장됩니다.

-- ─────────────────────────────────────────────
-- 0) 예전 구조(스냅샷형 prize_favorites / favorites)가 있으면
--    legacy로 이름만 바꿔 두고, 아래에서 데이터를 옮깁니다. (삭제 안 함)
-- ─────────────────────────────────────────────
do $$
begin
  if exists (
    select 1 from information_schema.columns
    where table_schema = 'public' and table_name = 'prize_favorites'
      and column_name = 'title'
  ) then
    alter table public.prize_favorites rename to prize_favorites_legacy;
  end if;
end;
$$;

-- ─────────────────────────────────────────────
-- 1) 카테고리
-- ─────────────────────────────────────────────
create table if not exists public.event_categories (
  id bigint generated always as identity primary key,
  name text not null unique,
  created_at timestamptz not null default now()
);

alter table public.event_categories enable row level security;

drop policy if exists "event_categories_select" on public.event_categories;
create policy "event_categories_select" on public.event_categories
  for select to anon, authenticated using (true);

drop policy if exists "event_categories_insert" on public.event_categories;
create policy "event_categories_insert" on public.event_categories
  for insert to authenticated with check (true);

drop policy if exists "event_categories_update" on public.event_categories;
create policy "event_categories_update" on public.event_categories
  for update to authenticated using (true) with check (true);

-- ─────────────────────────────────────────────
-- 2) 경품 이벤트 (정보의 단일 보관처)
-- ─────────────────────────────────────────────
create table if not exists public.prize_events (
  id text primary key,                  -- RSS guid (고정 ID)
  title text not null,
  event_name text,
  link text not null default '',
  category_id bigint references public.event_categories (id),
  prize_name text,
  start_date date,
  end_date date,
  announce_date date,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists prize_events_end_date_idx
  on public.prize_events (end_date);
create index if not exists prize_events_category_idx
  on public.prize_events (category_id);

alter table public.prize_events enable row level security;

drop policy if exists "prize_events_select" on public.prize_events;
create policy "prize_events_select" on public.prize_events
  for select to anon, authenticated using (true);

-- 로그인한 회원이 즐겨찾기할 때 이벤트 행을 만들거나 최신 정보로 갱신
drop policy if exists "prize_events_insert" on public.prize_events;
create policy "prize_events_insert" on public.prize_events
  for insert to authenticated with check (true);

drop policy if exists "prize_events_update" on public.prize_events;
create policy "prize_events_update" on public.prize_events
  for update to authenticated using (true) with check (true);

-- ─────────────────────────────────────────────
-- 3) 경품 즐겨찾기 (연결 테이블)
-- ─────────────────────────────────────────────
create table if not exists public.prize_favorites (
  user_id uuid not null references auth.users (id) on delete cascade,
  event_id text not null references public.prize_events (id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key (user_id, event_id)
);

create index if not exists prize_favorites_event_idx
  on public.prize_favorites (event_id);

alter table public.prize_favorites enable row level security;

drop policy if exists "prize_favorites_select_own" on public.prize_favorites;
create policy "prize_favorites_select_own" on public.prize_favorites
  for select to authenticated using (auth.uid() = user_id);

drop policy if exists "prize_favorites_insert_own" on public.prize_favorites;
create policy "prize_favorites_insert_own" on public.prize_favorites
  for insert to authenticated with check (auth.uid() = user_id);

drop policy if exists "prize_favorites_delete_own" on public.prize_favorites;
create policy "prize_favorites_delete_own" on public.prize_favorites
  for delete to authenticated using (auth.uid() = user_id);

-- ─────────────────────────────────────────────
-- 4) 예전 스냅샷 데이터 이전 (있을 때만)
--    prize_favorites_legacy 또는 favorites → 카테고리/이벤트/연결로 분해
-- ─────────────────────────────────────────────
do $$
declare
  src text;
begin
  foreach src in array array['prize_favorites_legacy', 'favorites']
  loop
    if to_regclass('public.' || src) is not null then
      execute format($q$
        insert into public.event_categories (name)
        select distinct coalesce(nullif(category, ''), '기타') from public.%I
        on conflict (name) do nothing
      $q$, src);

      execute format($q$
        insert into public.prize_events
          (id, title, event_name, link, category_id, prize_name,
           start_date, end_date, announce_date)
        select distinct on (f.event_id)
          f.event_id, f.title, f.title, f.link, c.id, f.prize_name,
          f.start_date, f.end_date, f.announce_date
        from public.%I f
        left join public.event_categories c
          on c.name = coalesce(nullif(f.category, ''), '기타')
        on conflict (id) do nothing
      $q$, src);

      execute format($q$
        insert into public.prize_favorites (user_id, event_id, created_at)
        select user_id, event_id, created_at from public.%I
        on conflict (user_id, event_id) do nothing
      $q$, src);
    end if;
  end loop;
end;
$$;

-- ─────────────────────────────────────────────
-- 5) 테이블 권한 (RLS 정책과 별개로 GRANT가 있어야 접근 가능)
-- ─────────────────────────────────────────────
grant select on public.event_categories to anon, authenticated;
grant insert, update on public.event_categories to authenticated;
grant select on public.prize_events to anon, authenticated;
grant insert, update on public.prize_events to authenticated;
grant select, insert, delete on public.prize_favorites to authenticated;
grant usage, select on all sequences in schema public to authenticated;

-- ─────────────────────────────────────────────
-- 6) 관리자 봇 설정 (bot_settings)
--    읽기: 누구나(수집 봇이 publishable key로 읽음)
--    쓰기: 관리자 본인 이메일로 로그인한 경우만
-- ─────────────────────────────────────────────
create table if not exists public.bot_settings (
  key text primary key,
  value boolean not null,
  updated_at timestamptz not null default now()
);

alter table public.bot_settings enable row level security;

drop policy if exists "bot_settings_select" on public.bot_settings;
create policy "bot_settings_select" on public.bot_settings
  for select to anon, authenticated using (true);

drop policy if exists "bot_settings_admin_write" on public.bot_settings;
create policy "bot_settings_admin_write" on public.bot_settings
  for all to authenticated
  using ((auth.jwt() ->> 'email') in ('louis.develog@gmail.com', 'toxa-dev@naver.com'))
  with check ((auth.jwt() ->> 'email') in ('louis.develog@gmail.com', 'toxa-dev@naver.com'));

grant select on public.bot_settings to anon, authenticated;
grant insert, update, delete on public.bot_settings to authenticated;
