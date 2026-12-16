'use client'

import Link from 'next/link'

// Every admin tool in one row, so the side menu needs a single Admin link.
const ADMIN_TABS: { tab: string; label: string; href?: string }[] = [
  { tab: 'dashboard', label: 'Overview' },
  { tab: 'trade-router', label: 'Place Trade' },
  { tab: 'positions-book', label: 'Trades & Positions' },
  { tab: 'buyer-strategies', label: 'Buyer Strategies' },
  { tab: 'strategies', label: 'Assignments' },
  { tab: 'user-strategies', label: 'User Algos' },
  { tab: 'pnl', label: 'P&L' },
  { tab: 'strategy-perf', label: 'Performance' },
  { tab: 'trading-logs', label: 'Trading Logs' },
  { tab: 'users', label: 'Users' },
  { tab: 'brokers', label: 'User Brokers' },
  { tab: 'risk', label: 'Risk Controls' },
  { tab: 'activity', label: 'Activity' },
  { tab: 'audit', label: 'Audit Log' },
  { tab: 'ip-whitelist', label: 'IP Whitelist' },
  { tab: 'admins', label: 'Admins', href: '/admin/admins' },
]

export function AdminTabs({ current }: { current: string }) {
  return (
    <nav aria-label="Admin sections" style={{
      display: 'flex', gap: 6, overflowX: 'auto', paddingBottom: 6, marginBottom: 14,
      borderBottom: '1px solid var(--border)',
    }}>
      {ADMIN_TABS.map(t => {
        const href = t.href || (t.tab === 'dashboard' ? '/dashboard' : `/dashboard?tab=${t.tab}`)
        const active = t.tab === current
        return (
          <Link key={t.tab} href={href} aria-current={active ? 'page' : undefined} style={{
            flex: '0 0 auto', padding: '6px 12px', borderRadius: 'var(--radius-md)',
            fontSize: 13, fontWeight: 600, textDecoration: 'none', whiteSpace: 'nowrap',
            color: active ? 'var(--cyan)' : 'var(--text-sub)',
            background: active ? 'var(--bg-tertiary)' : 'transparent',
          }}>
            {t.label}
          </Link>
        )
      })}
    </nav>
  )
}
