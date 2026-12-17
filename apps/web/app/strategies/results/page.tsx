'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { api, friendlyApiError, type TrackRecordStrategy, type TrackRecordTrade } from '@/lib/api'
import { symbolName } from '@/lib/symbol-name'
import { fmtInr } from '@/components/live/types'

function pct(v: number | null | undefined, digits = 1) {
  return v === null || v === undefined ? '—' : `${v.toFixed(digits)}%`
}

function signedPct(v: number | null | undefined) {
  if (v === null || v === undefined) return '—'
  return `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: 'up' | 'down' }) {
  return (
    <div style={{ minWidth: 0 }}>
      <div className="t-faint" style={{ fontSize: 11, fontWeight: 600, letterSpacing: '0.04em', textTransform: 'uppercase' }}>{label}</div>
      <div className={tone === 'up' ? 't-up' : tone === 'down' ? 't-down' : ''} style={{ fontSize: 17, fontWeight: 700, fontFamily: 'var(--font-mono)' }}>{value}</div>
    </div>
  )
}

function istTime(iso: string | null) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
}

function TradeRow({ t, why }: { t: TrackRecordTrade; why: string }) {
  return (
    <div style={{ borderTop: '1px solid var(--border)', padding: '8px 0', display: 'grid', gap: 3 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
        <span style={{ fontSize: 13, fontWeight: 600, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{symbolName(t.symbol).name} <span className="t-faint" style={{ fontWeight: 400 }}>{symbolName(t.symbol).detail}</span></span>
        <span className={t.pnl >= 0 ? 't-up' : 't-down'} style={{ fontSize: 13, fontWeight: 700, fontFamily: 'var(--font-mono)' }}>
          {t.pnl >= 0 ? '+' : ''}{fmtInr(t.pnl)}
        </span>
      </div>
      <div className="t-faint" style={{ fontSize: 12 }}>
        {istTime(t.opened_at)} → {istTime(t.closed_at)} · {t.quantity} qty · ₹{t.entry_price} → ₹{t.exit_price}
      </div>
      <div style={{ fontSize: 12, color: 'var(--text-sub)' }}>
        <b>Why in:</b> {why} <b>Why out:</b> {t.exit_reason}.
      </div>
    </div>
  )
}

function StrategyCard({ s }: { s: TrackRecordStrategy }) {
  const bt = s.backtest
  const unseen = bt?.unseen
  const paper = s.paper
  const rules = [
    s.stop_loss_pct ? `Stop-loss ${s.stop_loss_pct}% of premium` : null,
    s.reward_risk ? `Target 1:${s.reward_risk}` : null,
    s.trailing_stop ? 'Trailing stop' : null,
  ].filter(Boolean).join(' · ')
  return (
    <div className="t-panel" style={{ padding: 16, display: 'grid', gap: 12 }}>
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10 }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: 16, fontWeight: 700 }}>{s.name}</div>
          <div className="t-faint" style={{ fontSize: 12, marginTop: 2 }}>{s.index} options · {rules || 'Option buying'}</div>
        </div>
        {bt && (
          <span className={`t-badge ${bt.passed ? 't-badge-green' : ''}`} style={{ whiteSpace: 'nowrap' }}>
            {bt.passed ? 'Passed backtest' : 'Under review'}
          </span>
        )}
      </div>

      <div>
        <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text-sub)', marginBottom: 6 }}>Backtest on unseen data</div>
        {unseen ? (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(90px, 1fr))', gap: 10 }}>
            <Stat label="Win rate" value={pct(unseen.win_rate)} />
            <Stat label="Return" value={signedPct(unseen.return_pct)} tone={(unseen.return_pct ?? 0) >= 0 ? 'up' : 'down'} />
            <Stat label="Profit factor" value={unseen.profit_factor === null ? '—' : unseen.profit_factor.toFixed(2)} />
            <Stat label="Max drawdown" value={pct(unseen.max_drawdown_pct)} />
            <Stat label="Trades" value={unseen.trades === null ? '—' : String(unseen.trades)} />
          </div>
        ) : (
          <div className="t-faint" style={{ fontSize: 13 }}>Backtest not run yet.</div>
        )}
      </div>

      <div>
        <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text-sub)', marginBottom: 6 }}>Paper trading on live prices</div>
        {paper.trades > 0 ? (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(90px, 1fr))', gap: 10 }}>
            <Stat label="Trades" value={String(paper.trades)} />
            <Stat label="Win rate" value={pct(paper.win_rate)} />
            <Stat label="Net P&L" value={paper.net_pnl === null ? '—' : `${paper.net_pnl >= 0 ? '+' : ''}${fmtInr(paper.net_pnl)}`} tone={(paper.net_pnl ?? 0) >= 0 ? 'up' : 'down'} />
          </div>
        ) : (
          <div className="t-faint" style={{ fontSize: 13 }}>Running. No closed trade yet.</div>
        )}
      </div>

      {s.rule && <div style={{ fontSize: 12, color: 'var(--text-sub)' }}><b>How it trades:</b> {s.rule}</div>}

      {(s.recent_trades?.length ?? 0) > 0 && (
        <details>
          <summary style={{ cursor: 'pointer', fontSize: 12, fontWeight: 700, color: 'var(--text-sub)' }}>
            Latest paper trades ({s.recent_trades!.length})
          </summary>
          <div style={{ marginTop: 6 }}>
            {s.recent_trades!.map((t, i) => <TradeRow key={`${t.closed_at}-${i}`} t={t} why={s.rule || 'Its rule fired.'} />)}
          </div>
        </details>
      )}
    </div>
  )
}

export default function StrategyResultsPage() {
  const [items, setItems] = useState<TrackRecordStrategy[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    api.trackRecord()
      .then(r => { if (alive) setItems(r.strategies) })
      .catch(e => { if (alive) setError(friendlyApiError(e)) })
    return () => { alive = false }
  }, [])

  const passed = items?.filter(s => s.backtest?.passed).length ?? 0

  return (
    <div style={{ maxWidth: 1100, margin: '0 auto', padding: '16px 12px 40px' }}>
      <div style={{ marginBottom: 16 }}>
        <h1 style={{ fontSize: 24, fontWeight: 800, margin: 0 }}>Strategy results</h1>
        <p className="t-faint" style={{ margin: '6px 0 0', fontSize: 14, lineHeight: 1.5 }}>
          Every strategy is tested twice before it runs for you: on past data it was tuned on, then on a later
          period it never saw. Only the second test is shown here, next to its paper trades on live NIFTY and SENSEX prices.
        </p>
        {items && (
          <p style={{ margin: '10px 0 0', fontSize: 14, fontWeight: 600 }}>
            {items.length} strategies running · {passed} passed the unseen-data test
          </p>
        )}
      </div>

      {error && <div className="t-panel" style={{ padding: 16, color: 'var(--red)' }}>{error}</div>}
      {!items && !error && (
        <div style={{ display: 'grid', gap: 12 }}>
          {[0, 1, 2].map(i => <div key={i} className="t-panel" style={{ height: 180 }} />)}
        </div>
      )}
      {items && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))', gap: 12 }}>
          {items.map(s => <StrategyCard key={s.strategy_id} s={s} />)}
        </div>
      )}

      <p className="t-faint" style={{ fontSize: 12, marginTop: 20, lineHeight: 1.5 }}>
        Backtests use historical 5-minute prices with estimated option premiums and no brokerage or taxes. Paper trades
        use live prices without real money. Past results do not promise future returns. Trade Metrix is a software
        provider, not an investment adviser. <Link href="/strategies" style={{ textDecoration: 'underline' }}>Manage strategies</Link>
      </p>
    </div>
  )
}
