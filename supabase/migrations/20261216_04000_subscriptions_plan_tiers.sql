-- The pricing plans are Monthly, Quarterly, Half-Yearly and Yearly (plus Enterprise), and the
-- API's capability map (core/capabilities.py) and checkout use those names. A database built
-- from 20250628000100_init.sql kept that file's older subscriptions table: a `plan` column
-- limited to starter/pro/enterprise, a status list without 'created', and no `tier`,
-- `razorpay_plan_id` or `trial_end` columns. 20250705_00600_subscriptions.sql uses
-- CREATE TABLE IF NOT EXISTS, so it never added them. A Razorpay checkout then failed on its
-- insert, and no profile could hold a monthly/quarterly/halfyearly/yearly tier.
--
-- Idempotent: on a database that already has the newer table every ADD COLUMN is skipped.

ALTER TABLE public.subscriptions ADD COLUMN IF NOT EXISTS tier TEXT;
ALTER TABLE public.subscriptions ADD COLUMN IF NOT EXISTS razorpay_plan_id TEXT;
ALTER TABLE public.subscriptions ADD COLUMN IF NOT EXISTS trial_end TIMESTAMPTZ;

DO $$ BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'subscriptions' AND column_name = 'plan'
  ) THEN
    ALTER TABLE public.subscriptions ALTER COLUMN plan DROP NOT NULL;
    ALTER TABLE public.subscriptions DROP CONSTRAINT IF EXISTS subscriptions_plan_check;
    ALTER TABLE public.subscriptions ADD CONSTRAINT subscriptions_plan_check
      CHECK (plan IS NULL OR plan IN (
        'starter', 'pro', 'enterprise', 'monthly', 'quarterly', 'halfyearly', 'yearly'));
  END IF;
END $$;

-- Only the text status column of the older table carries this check; the enum column of the
-- newer table is unaffected.
ALTER TABLE public.subscriptions DROP CONSTRAINT IF EXISTS subscriptions_status_check;
DO $$ BEGIN
  IF (SELECT data_type FROM information_schema.columns
      WHERE table_schema = 'public' AND table_name = 'subscriptions' AND column_name = 'status') = 'text'
  THEN
    ALTER TABLE public.subscriptions ADD CONSTRAINT subscriptions_status_check
      CHECK (status IN ('created', 'authenticated', 'active', 'halted', 'paused',
                        'cancelled', 'completed', 'expired'));
  END IF;
END $$;

ALTER TABLE public.profiles DROP CONSTRAINT IF EXISTS profiles_subscription_tier_check;
ALTER TABLE public.profiles ADD CONSTRAINT profiles_subscription_tier_check
  CHECK (subscription_tier IN (
    'free', 'starter', 'pro', 'enterprise', 'monthly', 'quarterly', 'halfyearly', 'yearly'));
