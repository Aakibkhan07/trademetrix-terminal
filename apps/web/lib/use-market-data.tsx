'use client'

import { createContext, useContext, useEffect, useRef, useState, useCallback, type ReactNode } from 'react'
import { api, getAuthToken } from '@/lib/api'

export interface TickData {
  symbol: string
  last_price: number
  bid: number
  ask: number
  bid_qty: number
  ask_qty: number
  volume: number
  oi: number
  change: number
  change_pct: number
  timestamp: string
  exchange: string
}

interface QuoteData {
  symbol: string
  exchange?: string
  last_price: number
  close?: number
  bid?: number
  ask?: number
  bid_qty?: number
  ask_qty?: number
  volume?: number
  oi?: number
  timestamp?: string
}

function quoteToTick(q: QuoteData): TickData {
  const prev = q.close && q.close > 0 ? q.close : 0
  const change = prev ? q.last_price - prev : 0
  return {
    symbol: q.symbol,
    exchange: q.exchange ?? '',
    last_price: q.last_price,
    bid: q.bid ?? 0,
    ask: q.ask ?? 0,
    bid_qty: q.bid_qty ?? 0,
    ask_qty: q.ask_qty ?? 0,
    volume: q.volume ?? 0,
    oi: q.oi ?? 0,
    change: Math.round(change * 100) / 100,
    change_pct: prev ? Math.round((change / prev) * 10000) / 100 : 0,
    timestamp: q.timestamp ?? new Date().toISOString(),
  }
}

export type FeedMode = 'idle' | 'simulator' | 'broker'

interface MarketDataContextType {
  ticks: Record<string, TickData>
  connected: boolean
  feedMode: FeedMode
  subscribe: (symbols: string[]) => void
  unsubscribe: (symbols: string[]) => void
  startFeed: () => Promise<void>
  stopFeed: () => Promise<void>
}

const MarketDataContext = createContext<MarketDataContextType>({
  ticks: {},
  connected: false,
  feedMode: 'idle',
  subscribe: () => {},
  unsubscribe: () => {},
  startFeed: async () => {},
  stopFeed: async () => {},
})

export function MarketDataProvider({ children }: { children: ReactNode }) {
  const [ticks, setTicks] = useState<Record<string, TickData>>({})
  const [connected, setConnected] = useState(false)
  const [feedMode, setFeedMode] = useState<FeedMode>('idle')
  const wsRef = useRef<WebSocket | null>(null)
  const subscribedRef = useRef<Set<string>>(new Set())
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const reconnectAttemptRef = useRef(0)
  const tickBufferRef = useRef<Record<string, TickData>>({})
  const flushTimerRef = useRef<ReturnType<typeof setInterval> | null>(null)

  const startFeed = useCallback(async () => {
    try {
      const res = await api.post<{ broker?: string }>('/marketdata/feed/start')
      setFeedMode(res?.broker === 'simulator' ? 'simulator' : 'broker')
    } catch (e) {
      console.error('startFeed', e)
      setFeedMode('idle')
    }
  }, [])

  const stopFeed = useCallback(async () => {
    try { await api.post('/marketdata/feed/stop') } catch (e) { console.error('stopFeed', e) }
    setFeedMode('idle')
  }, [])

  // The socket only sends a price when it changes, so outside market hours (or before the
  // first tick) every price would read "--". Fill each new symbol once with its last quote;
  // live ticks replace it as soon as they arrive.
  const seededRef = useRef<Set<string>>(new Set())
  const seedQueueRef = useRef<Set<string>>(new Set())
  const seedTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const seedFromQuotes = useCallback((symbols: string[]) => {
    for (const s of symbols) {
      if (!seededRef.current.has(s)) {
        seededRef.current.add(s)
        seedQueueRef.current.add(s)
      }
    }
    if (seedTimerRef.current || seedQueueRef.current.size === 0) return
    seedTimerRef.current = setTimeout(async () => {
      seedTimerRef.current = null
      const pending = Array.from(seedQueueRef.current)
      seedQueueRef.current.clear()
      for (let i = 0; i < pending.length; i += 25) {
        const chunk = pending.slice(i, i + 25)
        try {
          const res = await api.get<QuoteData | QuoteData[]>(
            `/marketdata/quote?symbols=${encodeURIComponent(chunk.join(','))}`,
          )
          const quotes = Array.isArray(res) ? res : res ? [res] : []
          const seeded: Record<string, TickData> = {}
          for (const q of quotes) {
            if (q?.symbol && q.last_price > 0) seeded[q.symbol] = quoteToTick(q)
          }
          if (Object.keys(seeded).length > 0) {
            // A live tick that arrived meanwhile wins over the older quote.
            setTicks((prev) => {
              const next = { ...prev }
              for (const k in seeded) if (!next[k]) next[k] = seeded[k]
              return next
            })
          }
        } catch (e) {
          console.error('seed quotes', e)
        }
      }
    }, 300)
  }, [])

  const subscribe = useCallback(async (symbols: string[]) => {
    for (const s of symbols) subscribedRef.current.add(s)
    seedFromQuotes(symbols)
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action: 'subscribe', symbols }))
      return
    }
    if (!wsRef.current) {
      connectRef.current?.()
      try { await startFeed() } catch (e) { console.error('subscribe startFeed', e) }
    }
  }, [startFeed, seedFromQuotes])

  const unsubscribe = useCallback((symbols: string[]) => {
    for (const s of symbols) subscribedRef.current.delete(s)
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action: 'unsubscribe', symbols }))
    }
    // The feed is shared by every user and kept running by the server in market hours,
    // so leaving a page must not switch it off for everyone else.
  }, [])

  const reconnect = useCallback(() => {
    reconnectTimerRef.current = setTimeout(() => {
      reconnectAttemptRef.current++
      connectRef.current?.()
    }, Math.min(1000 * Math.pow(2, reconnectAttemptRef.current), 30000))
  }, [])

  const connectRef = useRef<() => void>()

  connectRef.current = () => {
    const baseUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1'
    const wsBase = baseUrl.replace(/^http/, 'ws').replace(/\/api\/v1\/?$/, '')
    const wsUrl = `${wsBase}/api/v1/marketdata/ws`

    try {
      const ws = new WebSocket(wsUrl)
      ws.onopen = () => {
        setConnected(true)
        reconnectAttemptRef.current = 0
        // The API is on another site, so browsers that block third-party cookies send no
        // session cookie with this socket. Send the stored token first; the server reads
        // it only when the cookie is missing.
        const token = getAuthToken()
        if (token) ws.send(JSON.stringify({ action: 'auth', token }))
        if (subscribedRef.current.size > 0) {
          ws.send(JSON.stringify({ action: 'subscribe', symbols: Array.from(subscribedRef.current) }))
        }
      }
      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data)
          if (msg.type === 'tick') {
            tickBufferRef.current[msg.symbol] = msg
          }
        } catch (e) { console.error('ws parse', e) }
      }
      ws.onclose = () => {
        setConnected(false)
        reconnect()
      }
      ws.onerror = () => { ws.close() }
      wsRef.current = ws
    } catch (e) { console.error('ws connect', e) }
  }

  useEffect(() => {
    flushTimerRef.current = setInterval(() => {
      const buf = tickBufferRef.current
      if (Object.keys(buf).length === 0) return
      tickBufferRef.current = {}
      setTicks((prev) => {
        let changed = false
        for (const k in buf) {
          if (prev[k]?.last_price !== buf[k].last_price || prev[k]?.bid !== buf[k].bid) {
            changed = true
            break
          }
        }
        return changed ? { ...prev, ...buf } : prev
      })
    }, 1000)
    return () => {
      if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current)
      if (flushTimerRef.current) clearInterval(flushTimerRef.current)
      if (seedTimerRef.current) clearTimeout(seedTimerRef.current)
      wsRef.current?.close()
    }
  }, [])

  return (
    <MarketDataContext.Provider value={{ ticks, connected, feedMode, subscribe, unsubscribe, startFeed, stopFeed }}>
      {children}
    </MarketDataContext.Provider>
  )
}

export function useMarketData() {
  return useContext(MarketDataContext)
}
