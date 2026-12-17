'use client'

import { useEffect, useState } from 'react'
import { api } from '@/lib/api'
import { FEED_PROBE, feedState, marketOpen, type FeedState, type FeedStatus } from '@/lib/feed-state'

/**
 * Bottom status bar.
 *
 * It used to show CONNECTED / DISCONNECTED for this browser's own price socket, which
 * only opens on pages that show prices. On every other page it read DISCONNECTED while
 * the server's Fyers feed was live and strategies were trading, so it reported a fault
 * that did not exist. It now asks the server whether prices are flowing, and the clock
 * shows India time instead of the browser's time labelled "UTC".
 */

const LABEL: Record<FeedState['kind'], { dot: string; text: (b?: string) => string }> = {
  loading: { dot: 't-dot-amber', text: () => 'CHECKING PRICES' },
  offline: { dot: 't-dot-red', text: () => 'SERVER UNREACHABLE' },
  live: { dot: 't-dot-green t-dot-pulse', text: (b) => `LIVE PRICES · ${(b || '').toUpperCase()}` },
  delayed: { dot: 't-dot-amber', text: (b) => `PRICES DELAYED · ${(b || '').toUpperCase()}` },
  none: { dot: 't-dot-red', text: () => 'NO LIVE PRICES · LOG IN TO BROKER' },
  closed: { dot: 't-dot-gray', text: () => 'MARKET CLOSED' },
}

export default function StatusBar() {
  const [state, setState] = useState<FeedState>({ kind: 'loading' })
  const [time, setTime] = useState('')

  useEffect(() => {
    const update = () => setTime(new Date().toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: 'numeric', minute: '2-digit', second: '2-digit' }))
    update()
    const id = setInterval(update, 1000)
    return () => clearInterval(id)
  }, [])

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

  const label = LABEL[state.kind]
  const broker = 'broker' in state ? state.broker : undefined

  return (
    <div className="t-statusbar">
      <div className="t-statusbar-left">
        <span className="t-status-item" title="Whether the server is receiving live market prices">
          <span className={`t-dot ${label.dot}`} />
          {label.text(broker)}
        </span>
        <span className="t-status-item">PAPER MODE</span>
        <span className="t-status-item" style={{ fontFamily: 'var(--font-mono)', fontSize: 11 }}>
          v{process.env.NEXT_PUBLIC_APP_VERSION || '0.0.0'}
        </span>
      </div>
      <div className="t-statusbar-right">
        <span>{time} IST</span>
      </div>
    </div>
  )
}
