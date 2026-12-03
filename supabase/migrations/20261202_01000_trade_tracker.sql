-- Trade Tracker: read-only copy of clients' executed trades, synced from their brokers.
--
-- Written only by the API (service role). Clients can read their own rows through RLS and
-- cannot insert, update or delete any of them. Nothing here represents an order the
-- platform placed: every row is a fill the client's broker reported.
--
-- Idempotent.

CREATE TABLE IF NOT EXISTS public.tracker_trades (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    broker             TEXT NOT NULL,
    broker_trade_key   TEXT NOT NULL,
    order_id           TEXT NOT NULL,
    exchange_order_id  TEXT NOT NULL DEFAULT '',
    trade_number       TEXT NOT NULL DEFAULT '',
    symbol             TEXT NOT NULL,
    display_symbol     TEXT NOT NULL,
    exchange           TEXT NOT NULL,
    segment            TEXT NOT NULL CHECK (segment IN ('EQ', 'FO', 'CD', 'COM')),
    product            TEXT NOT NULL,
    side               TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
    quantity           INTEGER NOT NULL CHECK (quantity > 0),
    price              NUMERIC(18, 4) NOT NULL CHECK (price >= 0),
    value              NUMERIC(20, 4) NOT NULL,
    traded_at          TIMESTAMPTZ NOT NULL,
    session_date       DATE NOT NULL,
    raw                JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT tracker_trades_dedupe UNIQUE (user_id, broker, broker_trade_key)
);

CREATE INDEX IF NOT EXISTS tracker_trades_user_session
    ON public.tracker_trades (user_id, session_date DESC, traded_at DESC);
CREATE INDEX IF NOT EXISTS tracker_trades_session
    ON public.tracker_trades (session_date, traded_at DESC);

COMMENT ON TABLE public.tracker_trades IS
    'Fills read from each client''s broker trade book. Read-only for clients; written by the sync service.';
COMMENT ON COLUMN public.tracker_trades.broker_trade_key IS
    'Fyers: orderNumber:tradeNumber. Dhan: orderId:exchangeTradeId:exchangeTime:qty:price '
    '(Dhan does not populate exchangeTradeId reliably).';

CREATE TABLE IF NOT EXISTS public.tracker_sync_state (
    user_id         UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    broker          TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'never' CHECK (status IN ('never', 'ok', 'token_expired', 'error')),
    last_synced_at  TIMESTAMPTZ,
    last_error      TEXT NOT NULL DEFAULT '',
    trades_today    INTEGER,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, broker)
);

CREATE TABLE IF NOT EXISTS public.tracker_alert_levels (
    user_id                    UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    daily_loss_alert           NUMERIC(14, 2) NOT NULL DEFAULT 5000 CHECK (daily_loss_alert >= 0),
    trades_alert               INTEGER NOT NULL DEFAULT 40 CHECK (trades_alert >= 0),
    last_loss_alert_session    DATE,
    last_trades_alert_session  DATE,
    updated_at                 TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON TABLE public.tracker_alert_levels IS
    'Notification thresholds only. Crossing one sends a message; nothing is stopped or closed.';

CREATE TABLE IF NOT EXISTS public.tracker_notifications (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('fill', 'loss_alert', 'trades_alert', 'sync', 'announcement')),
    title       TEXT NOT NULL,
    body        TEXT NOT NULL DEFAULT '',
    read_at     TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS tracker_notifications_user
    ON public.tracker_notifications (user_id, created_at DESC);

-- RLS: clients read their own rows. No client write policies exist, so only the service role writes.
ALTER TABLE public.tracker_trades        ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tracker_sync_state    ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tracker_alert_levels  ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tracker_notifications ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "tracker_trades_read_own" ON public.tracker_trades;
CREATE POLICY "tracker_trades_read_own" ON public.tracker_trades
    FOR SELECT USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "tracker_sync_state_read_own" ON public.tracker_sync_state;
CREATE POLICY "tracker_sync_state_read_own" ON public.tracker_sync_state
    FOR SELECT USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "tracker_alert_levels_read_own" ON public.tracker_alert_levels;
CREATE POLICY "tracker_alert_levels_read_own" ON public.tracker_alert_levels
    FOR SELECT USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "tracker_notifications_read_own" ON public.tracker_notifications;
CREATE POLICY "tracker_notifications_read_own" ON public.tracker_notifications
    FOR SELECT USING (auth.uid() = user_id);

GRANT SELECT, INSERT, UPDATE, DELETE ON
    public.tracker_trades, public.tracker_sync_state, public.tracker_alert_levels, public.tracker_notifications
    TO service_role;
GRANT SELECT ON
    public.tracker_trades, public.tracker_sync_state, public.tracker_alert_levels, public.tracker_notifications
    TO authenticated;
