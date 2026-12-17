'use client'

import { useMemo, useState } from 'react'
import { useOrderHistory } from '@/lib/queries/orders'
import { closedTrades, dailyPnl, istDay, monthGrid, type PerfOrder } from '@/lib/trade-performance'

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

function money(n: number) {
  const sign = n > 0 ? '+' : n < 0 ? '−' : ''
  const abs = Math.abs(n)
  const body = abs >= 100_000
    ? `${(abs / 100_000).toLocaleString('en-IN', { maximumFractionDigits: 2 })}L`
    : abs >= 1_000
      ? `${(abs / 1_000).toLocaleString('en-IN', { maximumFractionDigits: 1 })}K`
      : abs.toLocaleString('en-IN', { maximumFractionDigits: 0 })
  return `${sign}₹${body}`
}

function monthLabel(year: number, month: number) {
  return new Date(Date.UTC(year, month - 1, 1)).toLocaleDateString('en-IN', { month: 'long', year: 'numeric', timeZone: 'UTC' })
}

/**
 * Realised P&L per trading day for one month, from the user's own closed round trips.
 * Green days made money, red days lost it, and the stronger the colour the bigger the day
 * compared with the month's largest day. Days with no closed trade stay blank.
 */
export function PnlCalendar() {
  const { data, isLoading } = useOrderHistory()
  const orders = useMemo(() => ((data as { orders?: PerfOrder[] } | undefined)?.orders) || [], [data])
  const days = useMemo(() => dailyPnl(closedTrades(orders)), [orders])

  const today = istDay(new Date().toISOString()) || '2026-01-01'
  const [ym, setYm] = useState(() => ({ year: Number(today.slice(0, 4)), month: Number(today.slice(5, 7)) }))
  const weeks = useMemo(() => monthGrid(ym.year, ym.month), [ym])

  const prefix = `${ym.year}-${String(ym.month).padStart(2, '0')}`
  const monthDays = [...days.values()].filter(d => d.day.startsWith(prefix))
  const monthTotal = Math.round(monthDays.reduce((s, d) => s + d.pnl, 0) * 100) / 100
  const greenDays = monthDays.filter(d => d.pnl > 0).length
  const redDays = monthDays.filter(d => d.pnl < 0).length
  const biggest = Math.max(1, ...monthDays.map(d => Math.abs(d.pnl)))
  const tradeCount = monthDays.reduce((s, d) => s + d.trades, 0)

  const shift = (delta: number) => setYm(({ year, month }) => {
    const m = month + delta
    if (m < 1) return { year: year - 1, month: 12 }
    if (m > 12) return { year: year + 1, month: 1 }
    return { year, month: m }
  })
  const atCurrentMonth = prefix >= today.slice(0, 7)

  return (
    <div className="t-panel" style={{ padding: 0 }}>
      <div className="t-panel-header" style={{ flexWrap: 'wrap', gap: 8 }}>
        <h3 className="t-panel-title">P&amp;L Calendar</h3>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <button className="t-btn t-btn-ghost" style={{ padding: '4px 10px' }} onClick={() => shift(-1)} aria-label="Previous month">‹</button>
          <span style={{ fontSize: 13, fontWeight: 600, minWidth: 120, textAlign: 'center' }}>{monthLabel(ym.year, ym.month)}</span>
          <button className="t-btn t-btn-ghost" style={{ padding: '4px 10px' }} onClick={() => shift(1)} disabled={atCurrentMonth} aria-label="Next month">›</button>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(110px, 1fr))', gap: 8, padding: '12px 16px 4px' }}>
        <Stat label="Month P&L" value={monthDays.length ? money(monthTotal) : '—'} tone={monthTotal > 0 ? 'up' : monthTotal < 0 ? 'down' : undefined} />
        <Stat label="Green days" value={String(greenDays)} tone={greenDays ? 'up' : undefined} />
        <Stat label="Red days" value={String(redDays)} tone={redDays ? 'down' : undefined} />
        <Stat label="Closed trades" value={String(tradeCount)} />
      </div>

      <div style={{ padding: '8px 12px 14px' }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, minmax(0, 1fr))', gap: 4 }}>
          {WEEKDAYS.map(w => (
            <div key={w} className="t-faint" style={{ fontSize: 11, textAlign: 'center', paddingBottom: 2 }}>{w}</div>
          ))}
          {weeks.flat().map((day, i) => {
            if (!day) return <div key={`e${i}`} />
            const d = days.get(day)
            const strength = d ? 0.14 + 0.5 * Math.min(1, Math.abs(d.pnl) / biggest) : 0
            const bg = !d || d.pnl === 0
              ? 'var(--panel)'
              : d.pnl > 0 ? `rgba(52, 211, 153, ${strength})` : `rgba(248, 113, 113, ${strength})`
            const isToday = day === today
            return (
              <div
                key={day}
                title={d ? `${day}: ${money(d.pnl)} from ${d.trades} closed trade${d.trades === 1 ? '' : 's'}` : day}
                style={{
                  background: bg,
                  border: `1px solid ${isToday ? 'var(--border-accent)' : 'var(--border)'}`,
                  borderRadius: 6,
                  minHeight: 46,
                  padding: '4px 4px 3px',
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'space-between',
                  overflow: 'hidden',
                }}
              >
                <span className="t-faint" style={{ fontSize: 10 }}>{Number(day.slice(8))}</span>
                {d && (
                  <span className="t-num" style={{ fontSize: 11, fontWeight: 700, color: d.pnl > 0 ? 'var(--green)' : d.pnl < 0 ? 'var(--red)' : 'var(--text-sub)', whiteSpace: 'nowrap', textAlign: 'right' }}>
                    {money(d.pnl)}
                  </span>
                )}
              </div>
            )
          })}
        </div>
        {!isLoading && monthDays.length === 0 && (
          <p className="t-faint" style={{ fontSize: 12, margin: '10px 4px 0' }}>No closed trades this month yet. Each day fills in once a trade is exited.</p>
        )}
      </div>
    </div>
  )
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: 'up' | 'down' }) {
  return (
    <div style={{ background: 'var(--panel)', border: '1px solid var(--border)', borderRadius: 8, padding: '8px 10px' }}>
      <div className="t-faint" style={{ fontSize: 11 }}>{label}</div>
      <div className={`t-num ${tone === 'up' ? 't-up' : tone === 'down' ? 't-down' : ''}`} style={{ fontSize: 16, fontWeight: 700 }}>{value}</div>
    </div>
  )
}
