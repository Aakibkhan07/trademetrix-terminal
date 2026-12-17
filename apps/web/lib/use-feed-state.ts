'use client'

import { useEffect, useState } from 'react'
import { api } from '@/lib/api'
import { FEED_PROBE, feedState, marketOpen, type FeedState, type FeedStatus } from '@/lib/feed-state'

/** Server's live-price state, checked every 30 seconds. */
export function useFeedState(): FeedState {
  const [state, setState] = useState<FeedState>({ kind: 'loading' })
  useEffect(() => {
    let cancelled = false
    const check = async () => {
      let status: FeedStatus | null = null
      try {
        status = await api.get<FeedStatus>(`/marketdata/feed/status?symbols=${encodeURIComponent(FEED_PROBE)}`)
      } catch {
        status = null
      }
      if (!cancelled) setState(feedState(status, marketOpen()))
    }
    check()
    const id = setInterval(check, 30000)
    return () => { cancelled = true; clearInterval(id) }
  }, [])
  return state
}

export const FEED_LABEL: Record<FeedState['kind'], { dot: string; text: (b?: string) => string }> = {
  loading: { dot: 't-dot-amber', text: () => 'Checking prices' },
  offline: { dot: 't-dot-red', text: () => 'Server unreachable' },
  live: { dot: 't-dot-green t-dot-pulse', text: (b) => `Live prices · ${b ? b.charAt(0).toUpperCase() + b.slice(1) : ''}` },
  delayed: { dot: 't-dot-amber', text: (b) => `Prices delayed · ${b ? b.charAt(0).toUpperCase() + b.slice(1) : ''}` },
  none: { dot: 't-dot-red', text: () => 'No live prices · log in to your broker' },
  closed: { dot: 't-dot-gray', text: () => 'Market closed' },
}
