'use client'

import { useEffect, useState } from 'react'
import { FEED_LABEL, useFeedState } from '@/lib/use-feed-state'

/**
 * Bottom status bar.
 *
 * It used to show CONNECTED / DISCONNECTED for this browser's own price socket, which
 * only opens on pages that show prices. On every other page it read DISCONNECTED while
 * the server's Fyers feed was live and strategies were trading, so it reported a fault
 * that did not exist. It now asks the server whether prices are flowing, and the clock
 * shows India time instead of the browser's time labelled "UTC".
 */

export default function StatusBar() {
  const state = useFeedState()
  const [time, setTime] = useState('')

  useEffect(() => {
    const update = () => setTime(new Date().toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: 'numeric', minute: '2-digit', second: '2-digit' }))
    update()
    const id = setInterval(update, 1000)
    return () => clearInterval(id)
  }, [])

  const label = FEED_LABEL[state.kind]
  const broker = 'broker' in state ? state.broker : undefined

  return (
    <div className="t-statusbar">
      <div className="t-statusbar-left">
        <span className="t-status-item" title="Whether the server is receiving live market prices" style={{ textTransform: 'uppercase' }}>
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
