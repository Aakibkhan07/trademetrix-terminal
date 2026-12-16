-- Results of the strategy research runs: each candidate's in-sample and
-- out-of-sample backtest. Written by the API with the service key only.
CREATE TABLE IF NOT EXISTS public.strategy_research_results (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id           TEXT NOT NULL,
    strategy_id      TEXT NOT NULL,
    strategy_key     TEXT NOT NULL,
    index            TEXT NOT NULL,
    params           JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_trades        INTEGER, is_win_rate NUMERIC, is_return_pct NUMERIC,
    is_profit_factor NUMERIC, is_max_dd_pct NUMERIC,
    oos_trades       INTEGER, oos_win_rate NUMERIC, oos_return_pct NUMERIC,
    oos_profit_factor NUMERIC, oos_max_dd_pct NUMERIC,
    passed           BOOLEAN NOT NULL DEFAULT FALSE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS strategy_research_results_run_idx
    ON public.strategy_research_results (run_id, oos_return_pct DESC);
ALTER TABLE public.strategy_research_results ENABLE ROW LEVEL SECURITY;
