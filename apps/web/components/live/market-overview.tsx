'use client'

import { useCallback, useState } from 'react'
import { api } from '@/lib/api'
import { usePolling } from '@/lib/use-polling'
import { Dot } from '@/components/ui/badge'
import { fmtNum } from './types'

const INDICES = ['NSE:NIFTY50-INDEX', 'BSE:SENSEX-INDEX', 'NSE:NIFTYBANK-INDEX']
const INDEX_LABEL: Record<string, string> = {
  'NSE:NIFTY50-INDEX': 'NIFTY 50',
  'BSE:SENSEX-INDEX': 'SENSEX',
  'NSE:NIFTYBANK-INDEX': 'BANK NIFTY',
}

interface IndexQuote {
  symbol: string
  last_price: number
  close: number
  broker?: string
}

/**
 * Market Overview header — the live session chip (OPEN / CLOSED with the
 * next open) plus index tiles (NIFTY 50 / SENSEX / BANK NIFTY). Quotes come from the
 * existing `/marketdata/quote` path; change% is `(last − close) / close`,
 * guarded by `last_price > 0`. Shows cached values when the market is closed.
 */
export function MarketOverview({ market, marketLoading, isOffline }: {
  market: { is_open: boolean; market: string; close_time: string; next_open: string } | null
  marketLoading: boolean
  isOffline: boolean
}) {
  const [quotes, setQuotes] = useState<Record<string, IndexQuote>>({})
  const [quoteError, setQuoteError] = useState(false)

  const refreshQuotes = useCallback(async () => {
    try {
      const res = await api.marketdata.quote(INDICES)
      const list = Array.isArray(res) ? res : (res ? [res] : [])
      const next: Record<string, IndexQuote> = {}
      for (const q of list) {
        if (q.last_price > 0) next[q.symbol] = q
      }
      setQuotes(next)
      setQuoteError(false)
    } catch {
      setQuoteError(true)
    }
  }, [])

  usePolling(refreshQuotes, 5000, true)

  const open = !!market?.is_open
  const sessionLabel = marketLoading ? 'Checking…' : open ? 'OPEN' : 'CLOSED'

  return (
    <div className="t-panel" style={{ marginBottom: 10 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px', borderBottom: '1px solid var(--border)', flexWrap: 'wrap' }}>
        <h3 style={{ margin: 0, fontSize: 13, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--text-sub)' }}>
          Market Overview
        </h3>
        <span className="t-badge" style={{ fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <Dot variant={open ? 'green' : 'amber'} pulse={open} />
          {sessionLabel}
        </span>
        {market && !marketLoading && (
          <span className="t-faint" style={{ fontSize: 12 }}>
            {open
              ? `Closes ${market.close_time.slice(11, 16)} IST`
              : `Next open ${new Date(market.next_open).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })} IST`}
          </span>
        )}
        <span className="t-faint" style={{ fontSize: 12, marginLeft: 'auto' }}>
          {isOffline ? 'offline' : quoteError ? 'quotes unavailable' : 'live'}
        </span>
      </div>

      <div className="tm-index-grid">
        {INDICES.map(sym => {
          const q = quotes[sym]
          const chg = q && q.last_price > 0 && q.close > 0 ? ((q.last_price - q.close) / q.close) * 100 : undefined
          const pts = q && q.last_price > 0 && q.close > 0 ? q.last_price - q.close : undefined
          const up = (chg ?? 0) >= 0
          return (
            <div key={sym} className="tm-index-tile" style={{ borderLeft: `3px solid ${chg === undefined ? 'var(--border)' : up ? 'var(--green)' : 'var(--red)'}` }}>
              <div className="tm-index-label">{INDEX_LABEL[sym]}</div>
              <div className="tm-index-value">{q ? fmtNum(q.last_price, 2) : '—'}</div>
              <div className={`tm-index-chg ${chg === undefined ? 't-faint' : up ? 't-up' : 't-down'}`}>
                {chg === undefined
                  ? (isOffline ? 'offline' : '—')
                  : `${up ? '+' : ''}${fmtNum(pts, 1)} (${up ? '+' : ''}${chg.toFixed(2)}%)`}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}