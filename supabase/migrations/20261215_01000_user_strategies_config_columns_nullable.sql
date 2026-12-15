-- Options leg builder: saving a strategy returned 500 on any database built from
-- these migrations (2026-12-15 demo test).
--
-- 20250704_00500 created `user_strategies.entry_time` as TIME NOT NULL. Since
-- 20260804_01800 the service writes entry_time and the overall SL/target fields into
-- the `config` jsonb column instead (see strategy_service._CONFIG_FIELDS), so the
-- insert leaves entry_time empty and Postgres rejects it with 23502. Production never
-- hit this because its table was created before the relational columns existed.
--
-- Non-destructive on purpose: the legacy columns are kept (an older row may still
-- carry a value) and only lose NOT NULL. Idempotent, and a no-op where the column
-- does not exist.
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'user_strategies'
      AND column_name = 'entry_time' AND is_nullable = 'NO'
  ) THEN
    ALTER TABLE public.user_strategies ALTER COLUMN entry_time DROP NOT NULL;
  END IF;
END $$;

-- squareoff_service.set_config writes created_at on first save. The table from
-- 20261003_02000 has no such column, so the first save failed (and the error was
-- swallowed by async_safe_execute, so the setting silently did not persist).
ALTER TABLE IF EXISTS public.squareoff_config
  ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT now();

NOTIFY pgrst, 'reload schema';
