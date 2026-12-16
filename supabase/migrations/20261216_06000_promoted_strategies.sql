-- Research strategies promoted to paper trading. The buyer runner starts every
-- active row each day alongside its built-in strategies.
CREATE TABLE IF NOT EXISTS public.promoted_strategies (
    strategy_id  TEXT PRIMARY KEY,
    strategy_key TEXT NOT NULL,
    index        TEXT NOT NULL,
    params       JSONB NOT NULL DEFAULT '{}'::jsonb,
    run_id       TEXT,
    active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE public.promoted_strategies ENABLE ROW LEVEL SECURITY;
