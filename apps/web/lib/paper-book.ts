/**
 * Today's paper positions, rebuilt from the day's filled paper orders.
 *
 * The portfolio page used to show the live broker's positions beside a P&L worked out
 * from paper orders, so the two never agreed. This builds one book from the paper fills
 * alone, so the positions, the realised P&L and the open count all come from the same
 * trades. A sell that comes before its buy opens a short, which the old sum skipped.
 */
export interface Fill {
  symbol: string
  side: string
  status: string
  filled_quantity: number
  average_price: number
  price?: number
  created_at: string
  is_paper?: boolean
}

export interface BookRow {
  symbol: string
  quantity: number
  buy_quantity: number
  sell_quantity: number
  average_buy_price: number
  average_sell_price: number
  realised_pnl: number
}

interface Lot { qty: number; price: number }

export function isSameLocalDay(iso: string, day: Date): boolean {
  return new Date(iso).toDateString() === day.toDateString()
}

export function paperBookFromFills(orders: Fill[], day: Date = new Date()): BookRow[] {
  const fills = orders
    .filter(o => o.is_paper !== false && o.status === 'FILLED' && o.filled_quantity > 0 && isSameLocalDay(o.created_at, day))
    .sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime())

  const book = new Map<string, { row: BookRow; longs: Lot[]; shorts: Lot[]; buyCost: number; sellCost: number }>()
  for (const f of fills) {
    const px = f.average_price || f.price || 0
    if (px <= 0) continue
    const entry = book.get(f.symbol) || {
      row: { symbol: f.symbol, quantity: 0, buy_quantity: 0, sell_quantity: 0, average_buy_price: 0, average_sell_price: 0, realised_pnl: 0 },
      longs: [], shorts: [], buyCost: 0, sellCost: 0,
    }
    let qty = f.filled_quantity
    if (f.side.toUpperCase() === 'BUY') {
      entry.row.buy_quantity += qty
      entry.buyCost += qty * px
      while (qty > 0 && entry.shorts.length) {
        const lot = entry.shorts[0]
        const take = Math.min(qty, lot.qty)
        entry.row.realised_pnl += (lot.price - px) * take
        lot.qty -= take
        qty -= take
        if (lot.qty === 0) entry.shorts.shift()
      }
      if (qty > 0) entry.longs.push({ qty, price: px })
    } else {
      entry.row.sell_quantity += qty
      entry.sellCost += qty * px
      while (qty > 0 && entry.longs.length) {
        const lot = entry.longs[0]
        const take = Math.min(qty, lot.qty)
        entry.row.realised_pnl += (px - lot.price) * take
        lot.qty -= take
        qty -= take
        if (lot.qty === 0) entry.longs.shift()
      }
      if (qty > 0) entry.shorts.push({ qty, price: px })
    }
    entry.row.quantity = entry.row.buy_quantity - entry.row.sell_quantity
    entry.row.average_buy_price = entry.row.buy_quantity ? entry.buyCost / entry.row.buy_quantity : 0
    entry.row.average_sell_price = entry.row.sell_quantity ? entry.sellCost / entry.row.sell_quantity : 0
    book.set(f.symbol, entry)
  }
  return Array.from(book.values()).map(e => ({ ...e.row, realised_pnl: Math.round(e.row.realised_pnl * 100) / 100 }))
}
