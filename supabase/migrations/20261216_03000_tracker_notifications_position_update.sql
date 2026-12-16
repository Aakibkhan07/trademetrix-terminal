-- The scheduled square-off leaves delivery / carry-forward positions open and tells the
-- user about them instead. Those notes use the new kind 'position_update'.
ALTER TABLE public.tracker_notifications
    DROP CONSTRAINT IF EXISTS tracker_notifications_kind_check;
ALTER TABLE public.tracker_notifications
    ADD CONSTRAINT tracker_notifications_kind_check
    CHECK (kind IN ('fill', 'loss_alert', 'trades_alert', 'sync', 'announcement', 'position_update'));
