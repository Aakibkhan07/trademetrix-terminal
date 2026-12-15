-- Orders placed by a builder strategy (user_strategies) need their own key.
--
-- orders.strategy_id references the catalog table `strategies`, so storing a
-- user_strategies.id there fails the foreign key. The paper broker swallowed that
-- error, so a builder strategy's paper orders were never stored, and the timed
-- square-off, which reads a strategy's open legs from its orders, found nothing to
-- close. Additive and nullable: existing rows and writers are unaffected.
ALTER TABLE IF EXISTS public.orders
    ADD COLUMN IF NOT EXISTS user_strategy_id UUID
    REFERENCES public.user_strategies(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_orders_user_strategy_id
    ON public.orders (user_strategy_id)
    WHERE user_strategy_id IS NOT NULL;

NOTIFY pgrst, 'reload schema';
