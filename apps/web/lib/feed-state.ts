/** What the status bar says about live prices, from the server's feed status. */

export type FeedStatus = {
  running_feeds?: string[]
  seconds_since_last_tick?: Record<string, number | null>
}

export type FeedState =
  | { kind: 'loading' }
  | { kind: 'offline' }
  | { kind: 'live'; broker: string }
  | { kind: 'delayed'; broker: string }
  | { kind: 'none' }
  | { kind: 'closed'; broker?: string }

export const FEED_PROBE = 'NSE:NIFTY50-INDEX'
/** A tick older than this during market hours means prices have stopped. */
export const FEED_STALE_SEC = 120

/** Indian cash market hours, 9:15 to 15:30 IST, Monday to Friday. Holidays are not known here. */
export function marketOpen(now: Date = new Date()): boolean {
  const ist = new Date(now.getTime() + 330 * 60000)
  const day = ist.getUTCDay()
  const minutes = ist.getUTCHours() * 60 + ist.getUTCMinutes()
  return day >= 1 && day <= 5 && minutes >= 9 * 60 + 15 && minutes <= 15 * 60 + 30
}

export function feedState(status: FeedStatus | null, open: boolean): FeedState {
  if (!status) return { kind: 'offline' }
  const broker = (status.running_feeds || [])[0]
  if (!open) return { kind: 'closed', broker }
  if (!broker) return { kind: 'none' }
  const age = status.seconds_since_last_tick?.[FEED_PROBE]
  if (age == null || age > FEED_STALE_SEC) return { kind: 'delayed', broker }
  return { kind: 'live', broker }
}
