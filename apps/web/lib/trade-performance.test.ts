/**
 * Node-run assertions for `lib/trade-performance.ts`: the client portal's performance charts
 * must come from closed round trips, never from random or straight-line placeholders.
 *
 * Run by `npm run test:lib`.
 */
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'

import { closedTrades, dailyPnl, drawdownSeries, equityCurve, istDay, monthGrid, monthlyPnl, winLoss } from './trade-performance.js'
import type { PerfOrder } from './trade-performance.js'

function fill(symbol: string, side: string, quantity: number, price: number, at: string, status = 'FILLED'): PerfOrder {
  return { symbol, side, quantity, price, status, filled_quantity: status === 'FILLED' ? quantity : 0, average_price: price, created_at: at }
}

test('a buy then a sell closes one trade with its real P&L', () => {
  const trades = closedTrades([
    fill('NSE:NIFTY26D1626000CE', 'BUY', 65, 100, '2026-12-16T04:00:00Z'),
    fill('NSE:NIFTY26D1626000CE', 'SELL', 65, 120, '2026-12-16T05:00:00Z'),
  ])
  assert.equal(trades.length, 1)
  assert.equal(trades[0].pnl, 1300)
  assert.equal(trades[0].quantity, 65)
})

test('a short sold first and bought back earns sell minus buy', () => {
  const trades = closedTrades([
    fill('BSE:SENSEX26D1785000PE', 'SELL', 20, 300, '2026-12-16T04:00:00Z'),
    fill('BSE:SENSEX26D1785000PE', 'BUY', 20, 250, '2026-12-16T06:00:00Z'),
  ])
  assert.deepEqual(trades.map(t => t.pnl), [1000])
})

test('partial exits close only the matched quantity, first in first out', () => {
  const trades = closedTrades([
    fill('NSE:RELIANCE-EQ', 'BUY', 10, 1000, '2026-12-16T04:00:00Z'),
    fill('NSE:RELIANCE-EQ', 'BUY', 10, 1100, '2026-12-16T04:10:00Z'),
    fill('NSE:RELIANCE-EQ', 'SELL', 15, 1200, '2026-12-16T05:00:00Z'),
  ])
  // 10 @ 1000 -> +2000, 5 @ 1100 -> +500
  assert.deepEqual(trades.map(t => [t.quantity, t.pnl]), [[15, 2500]])
})

test('rejected and unfilled orders are not trades', () => {
  const trades = closedTrades([
    fill('X', 'BUY', 1, 100, '2026-12-16T04:00:00Z'),
    fill('X', 'SELL', 1, 90, '2026-12-16T05:00:00Z', 'REJECTED'),
    fill('X', 'SELL', 1, 90, '2026-12-16T05:01:00Z', 'OPEN'),
  ])
  assert.equal(trades.length, 0)
  assert.deepEqual(winLoss(trades), { wins: 0, losses: 0 })
})

test('equity, drawdown, months and win/loss follow the closed trades', () => {
  const trades = closedTrades([
    fill('A', 'BUY', 1, 100, '2026-11-20T04:00:00Z'),
    fill('A', 'SELL', 1, 150, '2026-11-20T05:00:00Z'),   // +50 (Nov)
    fill('A', 'BUY', 1, 150, '2026-12-01T04:00:00Z'),
    fill('A', 'SELL', 1, 80, '2026-12-01T05:00:00Z'),    // -70 (Dec)
    fill('A', 'BUY', 1, 80, '2026-12-02T04:00:00Z'),
    fill('A', 'SELL', 1, 100, '2026-12-02T05:00:00Z'),   // +20 (Dec)
  ])
  const curve = equityCurve(trades)
  assert.deepEqual(curve, [0, 50, -20, 0])
  assert.deepEqual(drawdownSeries(curve), [0, 0, -70, -50])
  assert.deepEqual(monthlyPnl(trades), [{ month: '2026-11', pnl: 50 }, { month: '2026-12', pnl: -50 }])
  assert.deepEqual(winLoss(trades), { wins: 2, losses: 1 })
})

test('a fill late on the last day of a month counts in its IST month', () => {
  const trades = closedTrades([
    fill('A', 'BUY', 1, 100, '2026-11-30T18:00:00Z'),
    fill('A', 'SELL', 1, 110, '2026-11-30T19:00:00Z'), // 00:30 IST on Dec 1
  ])
  assert.deepEqual(monthlyPnl(trades), [{ month: '2026-12', pnl: 10 }])
})

test('daily P&L adds up the trades that closed on each IST day', () => {
  const trades = closedTrades([
    fill('A', 'BUY', 1, 100, '2026-12-16T04:00:00Z'),
    fill('A', 'SELL', 1, 130, '2026-12-16T05:00:00Z'),   // +30 on Dec 16
    fill('A', 'BUY', 2, 100, '2026-12-16T06:00:00Z'),
    fill('A', 'SELL', 2, 90, '2026-12-16T07:00:00Z'),    // -20 on Dec 16
    fill('B', 'BUY', 1, 50, '2026-12-16T19:00:00Z'),     // 00:30 IST Dec 17
    fill('B', 'SELL', 1, 55, '2026-12-16T19:30:00Z'),    // +5 on Dec 17 (IST)
  ])
  const days = dailyPnl(trades)
  assert.deepEqual(days.get('2026-12-16'), { day: '2026-12-16', pnl: 10, trades: 2 })
  assert.deepEqual(days.get('2026-12-17'), { day: '2026-12-17', pnl: 5, trades: 1 })
  assert.equal(istDay('not a date'), null)
})

test('the month grid starts on Monday and keeps every day of the month once', () => {
  const weeks = monthGrid(2026, 12) // Dec 1, 2026 is a Tuesday
  assert.equal(weeks[0][0], null)
  assert.equal(weeks[0][1], '2026-12-01')
  const days = weeks.flat().filter(Boolean)
  assert.equal(days.length, 31)
  assert.equal(days[30], '2026-12-31')
  assert.ok(weeks.every(w => w.length === 7))
})

test('the portal page no longer draws performance from random numbers', () => {
  const page = readFileSync(join(__dirname, '..', '..', 'app', 'portal', 'page.tsx'), 'utf8')
  assert.equal(/Math\.random\s*\(/.test(page), false)
})
