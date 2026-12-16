'use client'
import { useApi } from '@/lib/use-api'
import { fmtMoney, fmtNum, NO_VALUE } from '@/lib/format'
import { journalNarrative, type JournalResponse } from '@/lib/journal'
import { useMountedToday } from '@/lib/use-mounted-today'
import { paperBookFromFills, type Fill } from '@/lib/paper-book'

/**
 * What `GET /ai/journal?lookback_days=1` actually answers — `ai/journal.py::analyze_trades`.
 *
 * This page used to declare a third shape that no endpoint returns:
 * `{ entries: [{ date, pnl, trades_count, win_rate }], total_pnl, total_trades, win_rate,
 * max_drawdown }`. Neither `/ai/journal` (`{ analysis, stats }`) nor `/ai/journal/entries`
 * (`{ entries }` of `journal_entries` rows, which carry `entry_type`/`content`/`tags`) matches
 * it, and `GET /reports/daily` — the endpoint named after this page — is a scaffold that says
 * so in its own body: *"Use /ai/journal?lookback_days=1 for real daily P&L"*.
 *
 * So four of the five tiles read `undefined`, and because the guard was `{data ? … : '—'}`
 * it checked the *envelope* rather than the *field*, which protected nothing. `max_drawdown`
 * then reached `.toFixed` on `undefined` and threw, putting the page into its error boundary:
 * "Something went wrong", twice over.
 *
 * `pnl`, `win_rate` and `max_drawdown` are not computed anywhere in the codebase. Rather than
 * keep tiles labelled with figures nothing produces, the tiles below are labelled with what the
 * response really carries, and the figures that do not exist are not shown at all. Adding them
 * later means adding them to `_compute_stats` first.
 */
export default function DailyReportPage() {
  // Was `new Date().toISOString().slice(0, 10)`, which is UTC. The server renders in UTC and the
  // browser runs in IST, so between 18:30 and 00:00 UTC — the middle of every Indian trading
  // evening — the two passes disagreed on the date and React threw #425, 9 times per load. The page
  // still looked correct, which is why it survived: only the hydration was wrong. `null` until after
  // mount makes both passes agree; see lib/use-mounted-today.ts.
  const today = useMountedToday()
  const { data, loading } = useApi<JournalResponse>(`/ai/journal?lookback_days=1`)
  const { data: ordersData } = useApi<{ orders: Fill[] }>('/engine/orders')
  const stats = data?.stats ?? {}
  // A setup note from the server ("... Configure OPENROUTER_API_KEY") is for the operator, not
  // the trader, so the journal card only shows a real narrative.
  const narrative = journalNarrative(data?.analysis)
  const analysisText = narrative && !/not available|configure/i.test(narrative) ? narrative : null
  // Today's realised paper P&L, from the same fills and the same FIFO book as Portfolio.
  const book = paperBookFromFills(ordersData?.orders ?? [])
  const realisedToday = ordersData ? book.reduce((s, r) => s + (r.realised_pnl || 0), 0) : null

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, maxWidth: 900, margin: '0 auto' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12 }}>
        <div>
          <h1 style={{ fontFamily: 'var(--font-display)', fontSize: 26, fontWeight: 700, margin: 0, letterSpacing: '-0.02em' }}>
            Daily Report — {today ?? '—'}
          </h1>
          <p style={{ color: 'var(--text-sub)', fontSize: 14, margin: '4px 0 0' }}>Today&apos;s paper trading at a glance</p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="t-btn" onClick={() => window.print()}>Print / Save PDF</button>
        </div>
      </div>

      {loading ? <div className="t-panel" style={{ padding: 20, textAlign: 'center' }}><span className="t-faint">Loading…</span></div> : (
        <div className="t-grid-4">
          <div className="t-panel" style={{ padding: '14px 16px' }}>
            <div style={{ fontSize: 12, fontWeight: 700, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--text-faint)' }}>Realised P&amp;L</div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 24, fontWeight: 700, marginTop: 4, color: realisedToday === null ? 'var(--text)' : realisedToday >= 0 ? 'var(--text-green)' : 'var(--text-red)' }}>
              {realisedToday === null ? NO_VALUE : `${realisedToday >= 0 ? '+' : '-'}₹${fmtMoney(Math.abs(realisedToday))}`}
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 2 }}>paper trades closed today</div>
          </div>
          {/* Labelled with what `_compute_stats` actually returns. The previous labels —
              Net P&L Today, Win Rate, Max DD — named figures no endpoint computes, so three
              of the four tiles were promises nothing kept. */}
          <div className="t-panel" style={{ padding: '14px 16px' }}>
            <div style={{ fontSize: 12, fontWeight: 700, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--text-faint)' }}>Total Trades</div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 24, fontWeight: 700, color: 'var(--text)', marginTop: 4 }}>{fmtNum(stats.total_trades, 0)}</div>
            <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 2 }}>
              {stats.total_trades ? `over ${stats.period_days ?? 1}d` : 'no trades in window'}
            </div>
          </div>
          <div className="t-panel" style={{ padding: '14px 16px' }}>
            <div style={{ fontSize: 12, fontWeight: 700, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--text-faint)' }}>Buys / Sells</div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 24, fontWeight: 700, color: 'var(--text)', marginTop: 4 }}>
              {fmtNum(stats.buy_trades, 0)} / {fmtNum(stats.sell_trades, 0)}
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 2 }}>order sides</div>
          </div>
          <div className="t-panel" style={{ padding: '14px 16px' }}>
            <div style={{ fontSize: 12, fontWeight: 700, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--text-faint)' }}>Traded Value</div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 24, fontWeight: 700, color: 'var(--text)', marginTop: 4 }}>
              {stats.total_value === undefined || stats.total_value === null ? NO_VALUE : `₹${fmtMoney(stats.total_value)}`}
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 2 }}>not P&amp;L — turnover</div>
          </div>
        </div>
      )}

      {/* The narrative is the one genuinely rich thing the endpoint returns, so it gets real
          estate instead of being buried. It reads as a plain sentence when the AI is not configured,
          which is itself worth showing rather than hiding. */}
      {analysisText && (
        <div className="t-panel" style={{ padding: 16 }}>
          <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text)', marginBottom: 8 }}>Journal</div>
          <div style={{ fontSize: 14, color: 'var(--text-sub)', lineHeight: 1.7, whiteSpace: 'pre-wrap' }}>
            {analysisText}
          </div>
        </div>
      )}

    </div>
  )
}
