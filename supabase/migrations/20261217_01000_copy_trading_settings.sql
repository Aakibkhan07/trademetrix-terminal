-- Per-follower switch for copying the admin's manual paper trades.
-- No row means copy trading is on with a multiplier of 1.
create table if not exists public.copy_trading_settings (
  user_id uuid primary key references auth.users(id) on delete cascade,
  enabled boolean not null default true,
  multiplier integer not null default 1 check (multiplier between 1 and 50),
  updated_at timestamptz not null default now()
);

alter table public.copy_trading_settings enable row level security;

drop policy if exists "copy_trading_settings_own_read" on public.copy_trading_settings;
create policy "copy_trading_settings_own_read" on public.copy_trading_settings
  for select using (auth.uid() = user_id);
