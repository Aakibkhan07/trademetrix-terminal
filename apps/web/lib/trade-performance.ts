/**
 * Performance figures for the client portal, built only from the client's own filled orders.
 *
 * The portal used to draw Monthly Returns from `Math.random()` (new numbers on every refresh),
 * an equity curve and drawdown that were straight lines through the open P&L, and a "win rate"
 * that was filled orders over all orders. A subscriber reads those as their results, so every
 * figure here comes from round trips that actually closed, and an empty result means "not
 * enough data yet", never a placeholder.
 */

export interface PerfOrder {
  symbol: string
  side: string
  quantity: number
  price: number
  status: string
  filled_quantity?: number
  average_price?: number
  created_at: string
}

/** One closed round trip: the P&L of the quantity that was opened and then closed. */
export interface ClosedTrade {
  symbol: string
  closedAt: string
  quantity: number
  pnl: number
}

interface Lot { qty: number; price: number; sign: 1 | -1 }

function fillQty(o: PerfOrder): number {
  const filled = Number(o.filled_quantity || 0)
  if (filled > 0) return filled
  return o.status === 'FILLED' ? Number(o.quantity || 0) : 0
}

function fillPrice(o: PerfOrder): number {
  const avg = Number(o.average_price || 0)
  return avg > 0 ? avg : Number(o.price || 0)
}

/**
 * Match fills per symbol, first in first out. A sell against an open buy (or a buy against
 * an open short) closes that quantity and records its P&L; any remainder opens a new lot.
 * Orders without a fill quantity or a price are ignored, because they say nothing about P&L.
 */
export function closedTrades(orders: PerfOrder[]): ClosedTrade[] {
  const fills = orders
    .filter(o => fillQty(o) > 0 && fillPrice(o) > 0 && /^(BUY|SELL)$/i.test(o.side))
    .slice()
    .sort((a, b) => (a.created_at || '').localeCompare(b.created_at || ''))
  const open = new Map<string, Lot[]>()
  const out: ClosedTrade[] = []
  for (const o of fills) {
    const sign: 1 | -1 = o.side.toUpperCase() === 'BUY' ? 1 : -1
    let qty = fillQty(o)
    const price = fillPrice(o)
    const lots = open.get(o.symbol) ?? []
    let pnl = 0
    let closedQty = 0
    while (qty > 0 && lots.length > 0 && lots[0].sign !== sign) {
      const lot = lots[0]
      const take = Math.min(qty, lot.qty)
      // A long lot closed by a sell earns (sell - buy); a short lot closed by a buy earns (sell - buy) too.
      pnl += lot.sign === 1 ? (price - lot.price) * take : (lot.price - price) * take
      closedQty += take
      lot.qty -= take
      qty -= take
      if (lot.qty === 0) lots.shift()
    }
    if (qty > 0) lots.push({ qty, price, sign })
    open.set(o.symbol, lots)
    if (closedQty > 0) {
      out.push({ symbol: o.symbol, closedAt: o.created_at, quantity: closedQty, pnl: Math.round(pnl * 100) / 100 })
    }
  }
  return out
}

/** Cumulative realised P&L after each closed trade, starting from 0. */
export function equityCurve(trades: ClosedTrade[]): number[] {
  const points = [0]
  let total = 0
  for (const t of trades) {
    total += t.pnl
    points.push(Math.round(total * 100) / 100)
  }
  return points
}

/** How far below its own best point the curve sits at each step, in rupees (0 or negative). */
export function drawdownSeries(curve: number[]): number[] {
  let peak = -Infinity
  return curve.map(v => {
    peak = Math.max(peak, v)
    return Math.round((v - peak) * 100) / 100
  })
}

/** Realised P&L per calendar month (IST), oldest first, only for months with a closed trade. */
export function monthlyPnl(trades: ClosedTrade[]): { month: string; pnl: number }[] {
  const byMonth = new Map<string, number>()
  for (const t of trades) {
    const when = new Date(t.closedAt)
    if (Number.isNaN(when.getTime())) continue
    const ist = new Date(when.getTime() + 330 * 60_000)
    const key = `${ist.getUTCFullYear()}-${String(ist.getUTCMonth() + 1).padStart(2, '0')}`
    byMonth.set(key, (byMonth.get(key) ?? 0) + t.pnl)
  }
  return [...byMonth.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([month, pnl]) => ({ month, pnl: Math.round(pnl * 100) / 100 }))
}

/** The IST calendar day (YYYY-MM-DD) of a timestamp, or null when it doesn't parse. */
export function istDay(iso: string): string | null {
  const when = new Date(iso)
  if (Number.isNaN(when.getTime())) return null
  const ist = new Date(when.getTime() + 330 * 60_000)
  return `${ist.getUTCFullYear()}-${String(ist.getUTCMonth() + 1).padStart(2, '0')}-${String(ist.getUTCDate()).padStart(2, '0')}`
}

export interface DayPnl { day: string; pnl: number; trades: number }

/** Realised P&L and closed-trade count per IST calendar day, keyed by YYYY-MM-DD. */
export function dailyPnl(trades: ClosedTrade[]): Map<string, DayPnl> {
  const byDay = new Map<string, DayPnl>()
  for (const t of trades) {
    const day = istDay(t.closedAt)
    if (!day) continue
    const cur = byDay.get(day) ?? { day, pnl: 0, trades: 0 }
    cur.pnl = Math.round((cur.pnl + t.pnl) * 100) / 100
    cur.trades += 1
    byDay.set(day, cur)
  }
  return byDay
}

/** One month laid out as weeks (Monday first) for a calendar grid; days outside the month are null. */
export function monthGrid(year: number, month: number): (string | null)[][] {
  const first = new Date(Date.UTC(year, month - 1, 1))
  const days = new Date(Date.UTC(year, month, 0)).getUTCDate()
  const lead = (first.getUTCDay() + 6) % 7
  const cells: (string | null)[] = Array(lead).fill(null)
  for (let d = 1; d <= days; d++) {
    cells.push(`${year}-${String(month).padStart(2, '0')}-${String(d).padStart(2, '0')}`)
  }
  while (cells.length % 7) cells.push(null)
  const weeks: (string | null)[][] = []
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7))
  return weeks
}

/** Winning and losing closed trades. A trade that closed at exactly 0 is neither. */
export function winLoss(trades: ClosedTrade[]): { wins: number; losses: number } {
  return {
    wins: trades.filter(t => t.pnl > 0).length,
    losses: trades.filter(t => t.pnl < 0).length,
  }
}
