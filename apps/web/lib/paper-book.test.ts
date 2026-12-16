import { test } from 'node:test'
import assert from 'node:assert/strict'
import { paperBookFromFills, type Fill } from './paper-book'

const day = new Date('2026-12-16T10:00:00')
const at = (h: number, m: number) => new Date(2026, 11, 16, h, m).toISOString()
const f = (symbol: string, side: string, qty: number, px: number, t: string, extra: Partial<Fill> = {}): Fill =>
  ({ symbol, side, status: 'FILLED', filled_quantity: qty, average_price: px, created_at: t, is_paper: true, ...extra })

test('a long that is closed books its profit', () => {
  const book = paperBookFromFills([
    f('BSE:SENSEX26D1784800PE', 'BUY', 400, 891.19, at(11, 34)),
    f('BSE:SENSEX26D1784800PE', 'SELL', 400, 1180.03, at(12, 31)),
  ], day)
  assert.equal(book.length, 1)
  assert.equal(book[0].quantity, 0)
  assert.equal(book[0].realised_pnl, 115536)
})

test('a sell before its buy is a short, not ignored', () => {
  const book = paperBookFromFills([
    f('BSE:SENSEX26D1784800CE', 'SELL', 400, 63.49, at(11, 42)),
    f('BSE:SENSEX26D1784800CE', 'BUY', 400, 72.41, at(11, 44)),
  ], day)
  assert.equal(book[0].quantity, 0)
  assert.equal(book[0].realised_pnl, -3568)
})

test('open quantity, other days, live orders and rejects are handled', () => {
  const book = paperBookFromFills([
    f('NSE:NIFTY26D2226000CE', 'BUY', 65, 40, at(10, 0)),
    f('NSE:NIFTY26D2226000CE', 'SELL', 65, 50, new Date(2026, 11, 15, 10, 0).toISOString()),
    f('NSE:NIFTY26D2226000CE', 'SELL', 65, 50, at(10, 5), { is_paper: false }),
    f('NSE:NIFTY26D2226000CE', 'SELL', 65, 50, at(10, 6), { status: 'REJECTED', filled_quantity: 0 }),
  ], day)
  assert.equal(book[0].quantity, 65)
  assert.equal(book[0].realised_pnl, 0)
  assert.equal(book[0].average_buy_price, 40)
})
