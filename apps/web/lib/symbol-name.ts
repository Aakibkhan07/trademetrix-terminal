/**
 * Readable names for Fyers symbols, for screens that show them to traders.
 *
 *   BSE:SENSEX26D1783600CE  -> { name: 'SENSEX 83600 CE', detail: '17 Dec' }
 *   NSE:NIFTY26DEC25600PE   -> { name: 'NIFTY 25600 PE', detail: 'Dec' }
 *   NSE:NIFTY26DECFUT       -> { name: 'NIFTY FUT', detail: 'Dec' }
 *   NSE:RELIANCE-EQ         -> { name: 'RELIANCE', detail: '' }
 *
 * Weekly option codes use one character for the month (1-9, O, N, D) and two
 * digits for the day; monthly ones use the three-letter month. Anything that
 * does not match is shown as the symbol without its exchange prefix.
 */
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const WEEKLY_MONTH: Record<string, number> = {
  '1': 0, '2': 1, '3': 2, '4': 3, '5': 4, '6': 5, '7': 6, '8': 7, '9': 8, O: 9, N: 10, D: 11,
}
const MONTHLY_MONTH: Record<string, number> = Object.fromEntries(MONTHS.map((m, i) => [m.toUpperCase(), i]))

export interface SymbolName {
  name: string
  detail: string
}

export function symbolName(symbol: string | null | undefined): SymbolName {
  const raw = (symbol || '').trim()
  const bare = raw.includes(':') ? raw.slice(raw.indexOf(':') + 1) : raw
  if (!bare) return { name: '', detail: '' }

  const weekly = /^([A-Z&]+?)(\d{2})([1-9OND])(\d{2})(\d+(?:\.\d+)?)(CE|PE)$/.exec(bare)
  if (weekly) {
    const [, root, , m, dd, strike, kind] = weekly
    return { name: `${root} ${strike} ${kind}`, detail: `${Number(dd)} ${MONTHS[WEEKLY_MONTH[m]]}` }
  }
  const monthly = /^([A-Z&]+?)(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)(\d+(?:\.\d+)?)(CE|PE)$/.exec(bare)
  if (monthly) {
    const [, root, , mon, strike, kind] = monthly
    return { name: `${root} ${strike} ${kind}`, detail: MONTHS[MONTHLY_MONTH[mon]] }
  }
  const future = /^([A-Z&]+?)(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)FUT$/.exec(bare)
  if (future) {
    const [, root, , mon] = future
    return { name: `${root} FUT`, detail: MONTHS[MONTHLY_MONTH[mon]] }
  }
  return { name: bare.replace(/-(EQ|INDEX|BE)$/, ''), detail: '' }
}
