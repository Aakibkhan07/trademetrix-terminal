/**
 * Trade Tracker client: read-only views of the signed-in user's trades, positions and P&L.
 * Backed by /api/v1/tracker/* (apps/api/routes/v1_tracker.py). None of these calls places an order.
 */
import { api } from './api'

export type Segment = 'EQ' | 'FO' | 'CD' | 'COM'
export type Side = 'BUY' | 'SELL'

export interface TrackerTrade {
  id: string | null
  broker: string
  symbol: string
  broker_symbol: string
  exchange: string
  segment: Segment
  product: string
  side: Side
  quantity: number
  price: number
  value: number
  traded_at: string
  order_id: string
  realised_pnl: number
  /** Delivery sale of shares bought on an earlier day: no P&L is computed for it here. */
  closes_holding: boolean
}

export interface TrackerBucket { trades: number; realised_pnl: number; turnover: number }

export interface TrackerSyncState {
  broker: string
  status: 'never' | 'ok' | 'token_expired' | 'error'
  last_synced_at: string | null
  last_error: string
  trades_today: number | null
}

export interface TrackerSummary {
  session: string
  trades: number
  turnover: number
  realised_pnl: number
  charges_included: false
  by_broker: Record<string, TrackerBucket>
  by_segment: Record<string, TrackerBucket>
  open_from_fills: { broker: string; symbol: string; product: string; quantity: number; avg_price: number }[]
  sync: TrackerSyncState[]
}

export interface TrackerPosition {
  broker: string
  symbol: string
  quantity: number
  product: string
  avg_buy: number
  avg_sell: number
  unrealised_pnl: number
  realised_pnl: number
  m2m: number
}

export interface TrackerNotification {
  id: string
  kind: 'fill' | 'loss_alert' | 'trades_alert' | 'sync' | 'announcement' | 'position_update'
  title: string
  body: string
  read_at: string | null
  created_at: string
}

const q = (params: Record<string, string | undefined>) => {
  const s = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]).toString()
  return s ? `?${s}` : ''
}

export const tracker = {
  trades: (opts: { session?: string; broker?: string } = {}) =>
    api.get<{ session: string; count: number; trades: TrackerTrade[] }>(`/tracker/trades${q(opts)}`),
  summary: (session?: string) => api.get<TrackerSummary>(`/tracker/summary${q({ session })}`),
  positions: () =>
    api.get<{ positions: TrackerPosition[]; errors: { broker: string; error: string }[]; as_of: string }>('/tracker/positions'),
  syncStatus: () => api.get<{ brokers: TrackerSyncState[] }>('/tracker/sync-status'),
  /** Pull trade books now, e.g. right after the user links a broker. */
  syncNow: () =>
    api.post<{ results: { broker: string; status: string; fetched?: number; new?: number; error?: string; reason?: string }[] }>('/tracker/sync'),
  alerts: () => api.get<{ daily_loss_alert: number; trades_alert: number }>('/tracker/alerts'),
  saveAlerts: (body: { daily_loss_alert: number; trades_alert: number }) =>
    api.put<{ daily_loss_alert: number; trades_alert: number }>('/tracker/alerts', body),
  notifications: () => api.get<{ unread: number; items: TrackerNotification[] }>('/tracker/notifications'),
  markNotificationsRead: () => api.post<{ ok: true }>('/tracker/notifications/read'),
  admin: {
    clients: (session?: string) =>
      api.get<{ session: string; clients: { user_id: string; trades: number; realised_pnl: number; turnover: number; brokers: string[] }[] }>(
        `/tracker/admin/clients${q({ session })}`,
      ),
    trades: (opts: { session?: string; user_id?: string } = {}) =>
      api.get<{ session: string; count: number; trades: (TrackerTrade & { user_id: string })[] }>(`/tracker/admin/trades${q(opts)}`),
  },
}

/** True when the broker needs the user to log in again before trades can sync. */
export const needsReconnect = (s: TrackerSyncState) => s.status === 'token_expired'
