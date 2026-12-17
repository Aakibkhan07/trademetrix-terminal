'use client'

import { useEffect, useState, useCallback, useMemo, memo } from 'react'
import { api, credRole, BrokerMeta, BrokerFieldMeta, type CredentialRole } from '@/lib/api'
import { getAppVersion } from '@/components/app-version'
import { BrokerLogo } from '@/components/broker-logos'
import { useMarketData } from '@/lib/use-market-data'
import { displayPrice, positionPnl } from '@/lib/positions'
import { closedTrades, drawdownSeries, equityCurve, monthlyPnl, winLoss } from '@/lib/trade-performance'

/* ========== Types ========== */

interface Position {
  symbol: string; quantity: number; average_buy_price: number
  /**
   * The basis for a short. Absent from this interface until now, which is *why* the short
   * P&L was wrong: with no field to price a short off, the code fell back to the long
   * formula. `PortfolioPosition` has always returned it.
   */
  average_sell_price: number
  unrealised_pnl: number; last_price: number; product: string; instrument_type: string
}
interface Order {
  id: string; symbol: string; side: string; quantity: number
  price: number; status: string; filled_quantity: number
  average_price: number; created_at: string; is_paper: boolean
}
interface Funds { total_margin: number; used_margin: number; available_margin: number; broker: string }
interface Strategy { strategy_key: string; name: string; description: string; required_tier: string }

/**
 * Tier keys as words. `app/pricing/page.tsx` builds the same map locally for the same reason —
 * no endpoint serves a label.
 */
const TIER_LABELS: Record<string, string> = {
  free: 'Free',
  monthly: 'Monthly',
  quarterly: 'Quarterly',
  halfyearly: 'Half-Yearly',
  yearly: 'Yearly',
}
interface BrokerInfo { id: string; broker: string; is_active: boolean; created_at: string }
interface UserInfo { id: string; email: string; full_name: string; phone: string; subscription_tier: string }

/* ========== Helpers ========== */

function fmt(n: number) { return n.toLocaleString('en-IN', { maximumFractionDigits: 2 }) }
function fmtDate(iso?: string) {
  if (!iso) return '-'
  return new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
}
function otpInputStyle(active: boolean) {
  return {
    width: 44, height: 48, textAlign: 'center' as const, fontSize: 24, fontWeight: 700 as const,
    fontFamily: 'var(--font-mono)', border: `2px solid ${active ? 'var(--cyan)' : 'var(--border)'}`,
    borderRadius: 8, background: active ? 'color-mix(in srgb, var(--cyan) 6%, transparent)' : 'var(--bg-tertiary)',
    color: 'var(--text)', outline: 'none', caretColor: 'var(--cyan)',
    transition: 'border-color 0.15s, background 0.15s',
  }
}

/* ===================================================================
   CHART COMPONENTS (Equity Curve + Histogram + Donut)
   =================================================================== */

const EquityChart = memo(function EquityChart({ points, height = 160 }: { points: number[]; height?: number }) {
  if (points.length < 2) return null
  const min = Math.min(...points)
  const max = Math.max(...points)
  const range = max - min || 1
  const w = 600; const pad = { top: 16, right: 16, bottom: 24, left: 52 }
  const cw = w - pad.left - pad.right; const ch = height - pad.top - pad.bottom
  const start = points[0]; const end = points[points.length - 1]
  const up = end >= start; const color = up ? 'var(--green)' : 'var(--red)'
  const x = (i: number) => pad.left + (i / (points.length - 1)) * cw
  const y = (v: number) => pad.top + ch - ((v - min) / range) * ch
  const line = points.map((p, i) => `${i === 0 ? 'M' : 'L'}${x(i)},${y(p)}`).join('')
  return (
    <svg viewBox={`0 0 ${w} ${height}`} style={{ width: '100%', height: 'auto' }}>
      <defs><linearGradient id="eg" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stopColor={color} stopOpacity="0.2" />
        <stop offset="100%" stopColor={color} stopOpacity="0.02" />
      </linearGradient></defs>
      {Array.from({ length: 5 }).map((_, i) => {
        const yy = pad.top + (i / 5) * ch
        return (
          <g key={i}>
            <line x1={pad.left} y1={yy} x2={w - pad.right} y2={yy} stroke="color-mix(in srgb, var(--violet) 8%, transparent)" strokeWidth={1} />
            <text x={pad.left - 6} y={yy + 3} textAnchor="end" fill="var(--text-faint)" fontSize={11} fontFamily="var(--font-mono)">
              {(min + (range / 5) * (5 - i)).toFixed(0)}
            </text>
          </g>
        )
      })}
      <path d={`${line}L${x(points.length - 1)},${pad.top + ch}L${x(0)},${pad.top + ch}Z`} fill="url(#eg)" />
      <path d={line} fill="none" stroke={color} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
})

const MonthlyChart = memo(function MonthlyChart({ returns: r }: { returns: number[] }) {
  if (r.length < 1) return null
  const mx = Math.max(...r.map(Math.abs), 1)
  const w = 600; const pad = { top: 12, right: 12, bottom: 24, left: 42 }
  const cw = w - pad.left - pad.right; const bw = Math.max(cw / r.length - 2, 6)
  const ch = 120; const mid = pad.top + ch / 2
  return (
    <svg viewBox={`0 0 ${w} ${pad.top + ch + pad.bottom}`} style={{ width: '100%', height: 'auto' }}>
      <line x1={pad.left} y1={mid} x2={w - pad.right} y2={mid} stroke="var(--border)" strokeWidth={1} />
      {r.map((v, i) => {
        const barH = (Math.abs(v) / mx) * (ch / 2 - 4)
        const xp = pad.left + i * (bw + 2) + 1
        const yp = v >= 0 ? mid - barH : mid
        return (
          <rect key={i} x={xp} y={yp} width={bw} height={Math.max(barH, 1)} rx={2}
            fill={v >= 0 ? 'var(--green)' : 'var(--red)'} opacity={0.8} />
        )
      })}
      <text x={pad.left} y={mid - 8} fill="var(--text-faint)" fontSize={11} fontFamily="var(--font-mono)">+{mx.toFixed(0)}</text>
      <text x={pad.left} y={mid + 18} fill="var(--text-faint)" fontSize={11} fontFamily="var(--font-mono)">-{mx.toFixed(0)}</text>
    </svg>
  )
})

const WinDonut = memo(function WinDonut({ wins, losses }: { wins: number; losses: number }) {
  const total = wins + losses
  if (total === 0) return null
  const pct = total > 0 ? (wins / total) * 100 : 0
  const r = 36; const circ = 2 * Math.PI * r
  const wOff = circ * (1 - pct / 100)
  return (
    <svg width={100} height={100} viewBox="0 0 100 100">
      <circle cx={50} cy={50} r={r} fill="none" stroke="var(--panel-2)" strokeWidth={10} />
      <circle cx={50} cy={50} r={r} fill="none" stroke="var(--green)" strokeWidth={10}
        strokeDasharray={circ} strokeDashoffset={wOff} transform="rotate(-90 50 50)" strokeLinecap="round" />
      <text x={50} y={48} textAnchor="middle" fill="var(--text)" fontSize={22} fontWeight={700} fontFamily="var(--font-mono)">
        {pct.toFixed(0)}%
      </text>
      <text x={50} y={62} textAnchor="middle" fill="var(--text-faint)" fontSize={11}>win</text>
    </svg>
  )
})

/** `drawdowns` are rupees below the running best (0 or negative), from `drawdownSeries`. */
const DrawdownChart = memo(function DrawdownChart({ drawdowns: dd }: { drawdowns: number[] }) {
  if (dd.length < 2) return null
  const min = Math.min(...dd, -1); const max = 0
  const range = max - min || 1
  const w = 600; const pad = { top: 16, right: 16, bottom: 24, left: 52 }
  const cw = w - pad.left - pad.right; const ch = 100 - pad.top - pad.bottom
  const x = (i: number) => pad.left + (i / (dd.length - 1)) * cw
  const y = (v: number) => pad.top + ch - ((v - min) / range) * ch
  const fill = dd.map((v, i) => `${i === 0 ? 'M' : 'L'}${x(i)},${y(v)}`).join('')
  return (
    <svg viewBox={`0 0 ${w} ${pad.top + ch + pad.bottom}`} style={{ width: '100%', height: 'auto' }}>
      <line x1={pad.left} y1={y(0)} x2={w - pad.right} y2={y(0)} stroke="color-mix(in srgb, var(--violet) 10%, transparent)" strokeWidth={1} />
      {[0.25, 0.5, 0.75, 1].map(f => min * f).map(v => (
        <g key={v}>
          <line x1={pad.left} y1={y(v)} x2={w - pad.right} y2={y(v)} stroke="color-mix(in srgb, var(--red) 6%, transparent)" strokeWidth={1} />
          <text x={pad.left - 4} y={y(v) + 3} textAnchor="end" fill="var(--text-faint)" fontSize={10} fontFamily="var(--font-mono)">{'\u20B9'}{Math.round(v)}</text>
        </g>
      ))}
      <path d={`${fill}L${x(dd.length - 1)},${pad.top + ch}L${x(0)},${pad.top + ch}Z`}
        fill="color-mix(in srgb, var(--red) 8%, transparent)" />
      <path d={fill} fill="none" stroke="var(--red)" strokeWidth={1.5} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
})

/* ===================================================================
   AUTHENTICATED DASHBOARD
   =================================================================== */

function ClientDashboard({ email, user, onSignOut }: { email: string; user: UserInfo | null; onSignOut: () => void }) {
  const { ticks, connected, subscribe, startFeed } = useMarketData()
  const [positions, setPositions] = useState<Position[]>([])
  const [orders, setOrders] = useState<Order[]>([])
  const [funds, setFunds] = useState<Funds | null>(null)
  const [strategies, setStrategies] = useState<Strategy[]>([])
  const [brokers, setBrokers] = useState<BrokerInfo[]>([])
  const [availBrokers, setAvailBrokers] = useState<string[]>([])
  const [brokerMeta, setBrokerMeta] = useState<BrokerMeta[]>([])
  const [plan, setPlan] = useState<{ tier: string; tier_label: string; capabilities: Record<string, unknown> } | null>(null)
  const [loading, setLoading] = useState(true)
  const [activeTab, setActiveTab] = useState<'overview' | 'plan' | 'positions' | 'orders' | 'performance' | 'strategies' | 'brokers'>('overview')
  const [orderPage, setOrderPage] = useState(0)
  const [positionPage, setPositionPage] = useState(0)
  const PAGE_SIZE = 20

  const loadData = useCallback(async () => {
    try {
      // Three sources, all real. `api.portal.me()` was a 404 — the backend has no `/portal/*`
      // route — and the `if (portal)` block below skipped everything, so the Plan tab, the strategy
      // list and the broker connections on this page had never rendered for anyone.
      //
      // `/auth/me/capabilities` returns its fields **flat**, so the nested `capabilities` object the
      // page renders is assembled here rather than assumed to exist in the response.
      const caps = await api.auth.myCapabilities()
        .catch((e: unknown) => { console.error('load capabilities', e); return null })
      const builtin = await api.strategies.listBuiltin()
        .catch((e: unknown) => { console.error('load builtin strategies', e); return { strategies: [] as { key: string; name: string; description: string; required_tier: string }[] } })
      const p = await api.engine.positions().catch((e: unknown) => { console.error('load positions', e); return { positions: [] } })
      const o = await api.engine.orders().catch((e: unknown) => { console.error('load orders', e); return { orders: [] } })
      const f = await api.engine.funds().catch((e: unknown) => { console.error('load funds', e); return { funds: null } })
      const bc = await api.brokers.credentials().catch((e: unknown) => { console.error('load credentials', e); return { credentials: [] } })
      const bl = await api.brokers.list().catch((e: unknown) => { console.error('load broker list', e); return { brokers: [] } })
      const bm = await api.brokers.metadata().catch((e: unknown) => { console.error('load broker metadata', e); return { brokers: [] } })

      if (caps) {
        const { tier, ...rest } = caps
        // `tier_label` is not served by any endpoint; it is the tier written out. Inventing a plan
        // name here would put a product name on screen that nothing in the system chose.
        setPlan({
          tier,
          tier_label: TIER_LABELS[tier] ?? tier,
          capabilities: rest as unknown as Record<string, unknown>,
        })
        setStrategies((builtin.strategies || []).map(s => ({
          strategy_key: s.key, name: s.name, description: s.description, required_tier: s.required_tier,
        })))
        // `bc` is the credentials fetch above — the same rows, already in hand.
        setBrokers((bc.credentials || []).map(c => ({
          id: c.id, broker: c.broker, is_active: c.is_active, created_at: c.created_at,
        })))
      }

      setPositions((p as { positions: Position[] }).positions || [])
      setOrders((o as { orders: Order[] }).orders || [])
      setFunds((f as { funds: Funds }).funds || null)
      setAvailBrokers((bl as { brokers: string[] }).brokers || [])
      setBrokerMeta((bm as { brokers: BrokerMeta[] }).brokers || [])
    } catch (e) { console.error('loadData', e) } finally { setLoading(false) }
  }, [])

  useEffect(() => {
    const symbols = ['NSE:NIFTY50-INDEX', 'NSE:BANKNIFTY-INDEX', 'NSE:FINNIFTY-INDEX',
      'BSE:SENSEX-INDEX', 'NSE:INDIAVIX-INDEX']
    subscribe(symbols)
    startFeed().catch(() => {})
    loadData()
    const interval = setInterval(loadData, 15000)
    return () => clearInterval(interval)
  }, [subscribe, startFeed, loadData])

  const handleCancelOrder = useCallback(async (orderId: string) => {
    if (!confirm('Cancel this order?')) return
    try { await api.engine.cancelOrder(orderId); loadData() }
    catch (e) { alert(e instanceof Error ? e.message : 'Cancel failed') }
  }, [loadData])

  const handleModifyOrder = useCallback(async (orderId: string) => {
    const qty = prompt('New quantity (leave blank to keep):')
    const price = prompt('New price (leave blank to keep):')
    const changes: { quantity?: number; price?: number } = {}
    if (qty && !isNaN(Number(qty))) changes.quantity = Number(qty)
    if (price && !isNaN(Number(price))) changes.price = Number(price)
    if (!Object.keys(changes).length) return
    try { await api.engine.modifyOrder(orderId, changes); loadData() }
    catch (e) { alert(e instanceof Error ? e.message : 'Modify failed') }
  }, [loadData])

  const totalPnl = useMemo(() => positions.reduce((s, p) => {
    const live = ticks[p.symbol]
    return s + (live ? p.quantity * (live.last_price - p.average_buy_price) : p.unrealised_pnl || 0)
  }, 0), [positions, ticks])

  // Every performance figure comes from round trips that actually closed (see lib/trade-performance).
  const perf = useMemo(() => {
    const trades = closedTrades(orders)
    const curve = equityCurve(trades)
    return {
      trades,
      curve,
      drawdowns: drawdownSeries(curve),
      months: monthlyPnl(trades),
      ...winLoss(trades),
    }
  }, [orders])

  const orderStats = {
    total: orders.length,
    filled: orders.filter(o => o.status === 'FILLED').length,
    open: orders.filter(o => ['OPEN', 'PENDING', 'PARTIALLY_FILLED'].includes(o.status)).length,
    rejected: orders.filter(o => o.status === 'REJECTED').length,
  }

  const activeStrategies = strategies

  /* === Broker Connect State === */
  const [connectForm, setConnectForm] = useState<{
    broker: string
    /** Which job this credential does. Defaults to execution, as everywhere else. */
    role: CredentialRole
    fields: Record<string, string>; additional_params: Record<string, string>
  } | null>(null)
  const [connecting, setConnecting] = useState(false)
  const [brokerError, setBrokerError] = useState('')
  const [authUrl, setAuthUrl] = useState<string | null>(null)

  const getBrokerMeta = useCallback((b: string) => brokerMeta.find(m => m.broker === b), [brokerMeta])

  const handleConnectBroker = async () => {
    if (!connectForm) return
    setConnecting(true); setBrokerError('')
    try {
      const f = connectForm.fields
      const ap = connectForm.additional_params
      // `role` is not optional here. This page shares its state shape with the broker
      // picker, and a market-data credential saved without it would land on the
      // execution row and replace the broker that places orders.
      const payload: Record<string, unknown> = { broker: connectForm.broker, role: connectForm.role }
      if (f.api_key) payload.api_key = f.api_key
      if (f.secret_key) payload.secret_key = f.secret_key
      if (f.client_id) payload.client_id = f.client_id
      if (f.client_code) payload.client_code = f.client_code
      if (f.access_token) payload.access_token = f.access_token
      if (Object.keys(ap).length > 0) payload.additional_params = ap

      await api.brokers.saveCredentials(payload as Parameters<typeof api.brokers.saveCredentials>[0])

      const meta = getBrokerMeta(connectForm.broker)
      if (meta?.oauth_available) {
        try {
          const authRes = await api.brokers.authUrl(connectForm.broker) as { auth_url: string }
          setAuthUrl(authRes.auth_url)
        } catch (e) { console.error('broker auth url', e) }
      }
      await loadData()
      setConnectForm(null)
    } catch (e: unknown) {
      setBrokerError(e instanceof Error ? e.message : 'Failed to connect')
    } finally { setConnecting(false) }
  }

  const handleDisconnectBroker = async (broker: string) => {
    try {
      await api.brokers.deleteCredentials(broker)
      setBrokers(brokers.filter(b => b.broker !== broker))
    } catch (e) { console.error('disconnect broker', e) }
  }

  // Role-aware: this panel lists one row per credential, so a tenant holding a broker for
  // orders and another for prices sees two rows. `activate` resolves a broker *name*, so
  // without the role it would switch the execution credential while the user believes
  // they switched something else.
  const handleActivateBroker = async (broker: string, role: CredentialRole = 'execution') => {
    try {
      await api.brokers.activate(broker, role)
      const bc = await api.brokers.credentials()
      setBrokers((bc as { credentials: BrokerInfo[] }).credentials || [])
    } catch (e) { console.error('activate broker', e) }
  }

  /* == P&L by Symbol == */
  // P&L and LTP come from `lib/positions` rather than being recomputed here.
  //
  // The previous inline version was wrong twice over, and both errors were silent:
  // `p.quantity * (ltp - p.average_buy_price)` is the long formula, so every short
  // (negative netQty, e.g. the -192 recorded in AGENTS.md v1.5.7) was priced off the
  // wrong basis and with the sign inverted; and `live?.last_price || 0` treated an
  // unresolvable symbol's zero price as real, turning one tick into a large fabricated
  // loss on a live row. Both helpers fall back to the broker's own `unrealised_pnl`.
  const pnlBySymbol = positions.map(p => {
    const live = ticks[p.symbol]
    const ltp = displayPrice(p, live?.last_price)
    const pnl = positionPnl(p, live?.last_price)
    return {
      symbol: p.symbol.split(':').pop() || p.symbol,
      qty: p.quantity,
      avg: p.average_buy_price,
      ltp,
      pnl,
    }
  }).sort((a, b) => Math.abs(b.pnl) - Math.abs(a.pnl))

  /* === CSV Export === */
  const csvDownload = (headers: string[], rows: string[][], filename: string) => {
    const csv = [headers, ...rows].map(r => r.map(c => `"${c}"`).join(',')).join('\n')
    const blob = new Blob(['\uFEFF' + csv], { type: 'text/csv' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob); a.download = filename; a.click()
    setTimeout(() => URL.revokeObjectURL(a.href!), 1000)
  }

  return (
    <div style={{ minHeight: '100vh', background: 'var(--bg)', display: 'flex', flexDirection: 'column' }}>

      {/* === Header === */}
      <header style={{
        height: 48, display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        padding: '0 16px', borderBottom: '1px solid var(--border)',
        background: 'var(--bg-secondary)',
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span style={{
            fontFamily: 'var(--font-display)', fontSize: 17, fontWeight: 700,
            background: 'var(--gradient-primary)', WebkitBackgroundClip: 'text',
            WebkitTextFillColor: 'transparent',
          }}>TradeMetrix</span>
          <span className="t-badge t-badge-cyan" style={{ fontSize: 11, letterSpacing: '0.06em' }}>CLIENT PORTAL</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <span className={`t-dot ${connected ? 't-dot-green t-dot-pulse' : 't-dot-red'}`} />
          <span style={{ fontSize: 12, color: 'var(--text-sub)', fontFamily: 'var(--font-mono)' }}>
            {connected ? 'LIVE' : 'OFF'}
          </span>
          <span style={{ fontSize: 12, color: 'var(--text-sub)' }}>{user?.full_name || email}</span>
          <button className="t-btn t-btn-xs t-btn-ghost" onClick={onSignOut}
            style={{ color: 'var(--text-red)' }}>Sign Out</button>
        </div>
      </header>

      {/* === Tabs === */}
      <div style={{ padding: '8px 16px 0', borderBottom: '1px solid var(--border)', display: 'flex', gap: 0, overflowX: 'auto' }}>
        {[
          { key: 'overview' as const, label: 'Overview' },
          { key: 'plan' as const, label: 'My Plan' },
          { key: 'positions' as const, label: 'Positions' },
          { key: 'orders' as const, label: 'Orders' },
          { key: 'performance' as const, label: 'Performance' },
          { key: 'strategies' as const, label: 'Strategies' },
          { key: 'brokers' as const, label: 'Brokers' },
        ].map(tab => (
          <button key={tab.key} onClick={() => setActiveTab(tab.key)} style={{
            padding: '8px 16px', fontSize: 13, fontWeight: 600, letterSpacing: '0.03em',
            border: 'none', background: 'none', cursor: 'pointer', whiteSpace: 'nowrap',
            color: activeTab === tab.key ? 'var(--cyan)' : 'var(--text-sub)',
            borderBottom: `2px solid ${activeTab === tab.key ? 'var(--cyan)' : 'transparent'}`,
            transition: 'color 0.12s, border-color 0.12s',
            fontFamily: 'var(--font-sans)',
          }}>
            {tab.label}
          </button>
        ))}
      </div>

      <div style={{ flex: 1, padding: 16, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 16 }}>

        {/* ============= OVERVIEW ============= */}
        {activeTab === 'overview' && (
          <>
            {funds && (
              <div style={{
                padding: '14px 18px', borderRadius: 10,
                background: 'linear-gradient(135deg, color-mix(in srgb, var(--cyan) 8%, transparent), color-mix(in srgb, var(--violet) 8%, transparent))',
                border: '1px solid rgba(230, 180, 60, 0.2)',
              }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
                  <span style={{ fontSize: 12, color: 'var(--text-sub)', fontWeight: 600, letterSpacing: '0.04em' }}>
                    CAPITAL UTILIZATION
                  </span>
                  <span style={{ fontSize: 12, fontFamily: 'var(--font-mono)', color: 'var(--text)' }}>
                    {funds.used_margin > 0 ? Math.round((funds.used_margin / funds.total_margin) * 100) : 0}%
                  </span>
                </div>
                <div style={{ height: 6, borderRadius: 3, background: 'var(--panel-2)', overflow: 'hidden', marginBottom: 10 }}>
                  <div style={{
                    width: funds.total_margin > 0 ? `${(funds.used_margin / funds.total_margin) * 100}%` : '0%',
                    height: '100%', borderRadius: 3,
                    background: 'linear-gradient(90deg, var(--cyan), var(--violet))',
                    transition: 'width 0.5s ease',
                  }} />
                </div>
                <div className="t-grid-3" style={{ gap: 8 }}>
                  <div><div className="t-faint" style={{ fontSize: 11 }}>Total Capital</div>
                    <div style={{ fontSize: 19, fontWeight: 700, fontFamily: 'var(--font-mono)' }}>\u20B9{fmt(funds.total_margin)}</div></div>
                  <div><div className="t-faint" style={{ fontSize: 11 }}>Used</div>
                    <div style={{ fontSize: 19, fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--cyan)' }}>\u20B9{fmt(funds.used_margin)}</div></div>
                  <div><div className="t-faint" style={{ fontSize: 11 }}>Available</div>
                    <div style={{ fontSize: 19, fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--text-green)' }}>\u20B9{fmt(funds.available_margin)}</div></div>
                </div>
              </div>
            )}
            <div className="t-grid-4" style={{ gap: 10 }}>
              {[
                { label: 'TOTAL P&L', value: `${totalPnl >= 0 ? '+' : ''}\u20B9${fmt(Math.abs(totalPnl))}`, color: totalPnl >= 0 ? 'var(--text-green)' : 'var(--text-red)' },
                { label: 'POSITIONS', value: positions.length.toString() },
                { label: 'FILLED ORDERS', value: orderStats.filled.toString(), color: 'var(--green)' },
                { label: 'STRATEGIES', value: activeStrategies.length.toString(), color: 'var(--violet)' },
              ].map(c => (
                <div key={c.label} className="t-panel" style={{ padding: '12px 14px' }}>
                  <div className="t-faint" style={{ fontSize: 11, fontWeight: 600, letterSpacing: '0.04em' }}>{c.label}</div>
                  <div style={{ fontSize: 26, fontWeight: 700, fontFamily: 'var(--font-mono)', color: c.color || 'var(--text)' }}>
                    {c.value}
                  </div>
                </div>
              ))}
            </div>
            {positions.length > 0 && (
              <div className="t-panel" style={{ padding: 0 }}>
                <div className="t-panel-header" style={{ minHeight: 28, padding: '6px 12px' }}>
                  <h3 className="t-panel-title" style={{ fontSize: 13 }}>Open Positions</h3>
                  <span className="t-faint" style={{ fontSize: 11 }}>{positions.length} active</span>
                </div>
                <div className="t-table-wrap">
                  <table className="t-table" style={{ fontSize: 12 }}>
                    <thead><tr><th>Symbol</th><th>Qty</th><th>Avg</th><th>LTP</th><th>P&L</th></tr></thead>
                    <tbody>
                      {positions.map((p, i) => {
                        const live = ticks[p.symbol]
                        const ltp = live?.last_price || 0
                        const pnl = live ? p.quantity * (ltp - p.average_buy_price) : p.unrealised_pnl || 0
                        return (
                          <tr key={p.symbol}>
                            <td style={{ fontWeight: 600 }}>{p.symbol.split(':').pop()}</td>
                            <td className="t-num">{p.quantity}</td>
                            <td className="t-num">\u20B9{fmt(p.average_buy_price)}</td>
                            <td className="t-num">{ltp ? `\u20B9${fmt(ltp)}` : '-'}</td>
                            <td className={`t-num ${pnl >= 0 ? 't-up' : 't-down'}`} style={{ fontWeight: 600 }}>
                              {pnl >= 0 ? '+' : ''}\u20B9{fmt(pnl)}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
            {Object.keys(ticks).length > 0 && (
              <div className="portal-index-cards">
                {['NSE:NIFTY50-INDEX', 'NSE:BANKNIFTY-INDEX', 'NSE:FINNIFTY-INDEX', 'BSE:SENSEX-INDEX'].map(sym => {
                  const t = ticks[sym]; if (!t) return null
                  const pct = t.change_pct ?? 0
                  return (
                    <div key={sym} style={{ padding: '8px 12px', borderRadius: 8, background: 'var(--panel-2)', border: '1px solid var(--border)', display: 'flex', flexDirection: 'column', gap: 2 }}>
                      <span className="t-faint" style={{ fontSize: 11, fontWeight: 600 }}>{sym.split(':')[1]?.split('-')[0] || sym}</span>
                      <span style={{ fontSize: 17, fontWeight: 700, fontFamily: 'var(--font-mono)' }}>{t.last_price?.toFixed(1)}</span>
                      <span style={{ fontSize: 12, fontFamily: 'var(--font-mono)', color: pct >= 0 ? 'var(--text-green)' : 'var(--text-red)' }}>{pct >= 0 ? '+' : ''}{pct.toFixed(2)}%</span>
                    </div>
                  )
                })}
              </div>
            )}
            {!loading && positions.length === 0 && Object.keys(ticks).length === 0 && (
              <div style={{ textAlign: 'center', padding: 40 }}>
                <div style={{ fontSize: 38, marginBottom: 8, opacity: 0.2 }}>T</div>
                <h3 style={{ fontSize: 19, marginBottom: 4 }}>Your trading dashboard</h3>
                <p className="t-faint" style={{ fontSize: 14, maxWidth: 360, margin: '0 auto' }}>
                  Connect a broker and start trading to see live data here.
                </p>
              </div>
            )}
          </>
        )}

        {/* ============= POSITIONS ============= */}
        {activeTab === 'positions' && (
          <div className="t-panel" style={{ padding: 0 }}>
            <div className="t-panel-header">
              <h3 className="t-panel-title">All Positions ({positions.length})</h3>
              {positions.length > 0 && (
                <button className="t-btn t-btn-xs t-btn-ghost" onClick={() => csvDownload(
                  ['Symbol', 'Qty', 'Avg Price', 'LTP', 'P&L', 'Product', 'Type'],
                  positions.map(p => {
                    const ltp = ticks[p.symbol]?.last_price || 0
                    const pnl = ticks[p.symbol] ? p.quantity * (ltp - p.average_buy_price) : p.unrealised_pnl || 0
                    return [p.symbol, String(p.quantity), fmt(p.average_buy_price), fmt(ltp), fmt(pnl), p.product, p.instrument_type]
                  }),
                  'positions.csv',
                )}>Export CSV</button>
              )}
            </div>
            {positions.length > 0 ? (
              <>
              <div className="t-table-wrap">
                <table className="t-table">
                  <thead><tr><th>Symbol</th><th>Qty</th><th>Avg</th><th>LTP</th><th>P&L</th><th>Product</th><th>Type</th></tr></thead>
                  <tbody>
                    {positions.slice(positionPage * PAGE_SIZE, (positionPage + 1) * PAGE_SIZE).map((p) => {
                      const live = ticks[p.symbol]
                      const ltp = live?.last_price || 0
                      const pnl = live ? p.quantity * (ltp - p.average_buy_price) : p.unrealised_pnl || 0
                      return (
                        <tr key={p.symbol}>
                          <td style={{ fontWeight: 600 }}>{p.symbol}</td>
                          <td className="t-num">{p.quantity}</td>
                          <td className="t-num">\u20B9{fmt(p.average_buy_price)}</td>
                          <td className="t-num">{ltp ? `\u20B9${fmt(ltp)}` : '-'}</td>
                          <td className={`t-num ${pnl >= 0 ? 't-up' : 't-down'}`} style={{ fontWeight: 700 }}>{pnl >= 0 ? '+' : ''}\u20B9{fmt(pnl)}</td>
                          <td><span className={`t-badge ${p.product === 'INTRADAY' ? 't-badge-cyan' : 't-badge-violet'}`} style={{ fontSize: 11 }}>{p.product}</span></td>
                          <td><span className="t-badge t-badge-sub" style={{ fontSize: 11 }}>{p.instrument_type}</span></td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              {positions.length > PAGE_SIZE && (
                <div style={{ display: 'flex', justifyContent: 'center', gap: 8, padding: '8px 16px', alignItems: 'center' }}>
                  <button className="t-btn t-btn-xs" disabled={positionPage === 0} onClick={() => setPositionPage(p => p - 1)}>Prev</button>
                  <span style={{ fontSize: 12, color: 'var(--text-faint)' }}>Page {positionPage + 1} of {Math.ceil(positions.length / PAGE_SIZE)}</span>
                  <button className="t-btn t-btn-xs" disabled={(positionPage + 1) * PAGE_SIZE >= positions.length} onClick={() => setPositionPage(p => p + 1)}>Next</button>
                </div>
              )}
              </>
            ) : (
              <div className="t-panel-body" style={{ textAlign: 'center', padding: 24 }}>
                <span className="t-faint">No open positions</span>
              </div>
            )}
          </div>
        )}

        {/* ============= ORDERS ============= */}
        {activeTab === 'orders' && (
          <div className="t-panel" style={{ padding: 0 }}>
            <div className="t-panel-header">
              <h3 className="t-panel-title">Order History ({orders.length})</h3>
              {orders.length > 0 && (
                <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <span className="t-badge t-badge-green" style={{ fontSize: 11 }}>{orderStats.filled} Filled</span>
                  <span className="t-badge t-badge-cyan" style={{ fontSize: 11 }}>{orderStats.open} Open</span>
                  {orderStats.rejected > 0 && <span className="t-badge t-badge-red" style={{ fontSize: 11 }}>{orderStats.rejected} Rejected</span>}
                  <button className="t-btn t-btn-xs t-btn-ghost" onClick={() => csvDownload(
                    ['Symbol', 'Side', 'Qty', 'Price', 'Status', 'Time'],
                    orders.map(o => [o.symbol, o.side, String(o.quantity), fmt(o.price || 0), o.status, o.created_at]),
                    'orders.csv',
                  )}>Export CSV</button>
                </div>
              )}
            </div>
            {orders.length > 0 ? (
              <>
              <div className="t-table-wrap">
                <table className="t-table">
                  <thead><tr><th>Symbol</th><th>Side</th><th>Qty</th><th>Price</th><th>Filled</th><th>Avg</th><th>Status</th><th>Time</th><th>Actions</th></tr></thead>
                  <tbody>
                    {orders.slice(orderPage * PAGE_SIZE, (orderPage + 1) * PAGE_SIZE).map(o => (
                      <tr key={o.id}>
                        <td style={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: 4 }}>
                          {o.symbol}
                          {o.is_paper ? <span className="t-badge t-badge-amber" style={{ fontSize: 10, padding: '0 4px', lineHeight: '14px' }}>PAPER</span> : <span className="t-badge t-badge-cyan" style={{ fontSize: 10, padding: '0 4px', lineHeight: '14px' }}>LIVE</span>}
                        </td>
                        <td className={o.side === 'BUY' ? 't-up' : 't-down'} style={{ fontWeight: 600 }}>{o.side}</td>
                        <td className="t-num">{o.quantity}</td>
                        <td className="t-num">{o.price ? `\u20B9${fmt(o.price)}` : '-'}</td>
                        <td className="t-num">{o.filled_quantity || 0}</td>
                        <td className="t-num">{o.average_price ? `\u20B9${fmt(o.average_price)}` : '-'}</td>
                        <td><span className={`t-badge ${o.status === 'FILLED' ? 't-badge-green' : o.status === 'REJECTED' ? 't-badge-red' : o.status === 'CANCELLED' ? 't-badge-amber' : 't-badge-cyan'}`} style={{ fontSize: 11 }}>{o.status}</span></td>
                        <td className="t-faint t-num" style={{ fontSize: 11 }}>{fmtDate(o.created_at)}</td>
                        <td>
                          {(o.status === 'OPEN' || o.status === 'PENDING' || o.status === 'TRIGGER_PENDING') && (
                            <div style={{ display: 'flex', gap: 4 }}>
                              <button className="t-btn t-btn-xs" style={{ fontSize: 10, color: 'var(--red)' }} onClick={() => handleCancelOrder(o.id)}>Cancel</button>
                              <button className="t-btn t-btn-xs" style={{ fontSize: 10 }} onClick={() => handleModifyOrder(o.id)}>Modify</button>
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {orders.length > PAGE_SIZE && (
                <div style={{ display: 'flex', justifyContent: 'center', gap: 8, padding: '8px 16px', alignItems: 'center' }}>
                  <button className="t-btn t-btn-xs" disabled={orderPage === 0} onClick={() => setOrderPage(p => p - 1)}>Prev</button>
                  <span style={{ fontSize: 12, color: 'var(--text-faint)' }}>Page {orderPage + 1} of {Math.ceil(orders.length / PAGE_SIZE)}</span>
                  <button className="t-btn t-btn-xs" disabled={(orderPage + 1) * PAGE_SIZE >= orders.length} onClick={() => setOrderPage(p => p + 1)}>Next</button>
                </div>
              )}
              </>
            ) : (
              <div className="t-panel-body" style={{ textAlign: 'center', padding: 24 }}>
                <span className="t-faint">No orders yet</span>
              </div>
            )}

            {/* Trade Journal Notes */}
            <div className="t-panel" style={{ padding: '10px 14px', marginTop: 8 }}>
              <h3 style={{ margin: '0 0 8px', fontSize: 13, fontWeight: 600 }}>Trade Notes</h3>
              <div style={{ display: 'flex', gap: 6, marginBottom: 8 }}>
                <select id="note-order-select" className="t-select" style={{ fontSize: 12, maxWidth: 120 }}>
                  <option value="">Select order...</option>
                  {orders.slice(0, 20).map(o => (
                    <option key={o.id} value={o.id}>{o.symbol} #{o.id.slice(0, 6)}</option>
                  ))}
                </select>
                <input id="note-tags" className="t-input" placeholder="Tags (comma)" style={{ width: 120, fontSize: 12 }} />
              </div>
              <div style={{ display: 'flex', gap: 6 }}>
                <textarea id="note-content" className="t-input" placeholder="Write a note about this trade..."
                  style={{ flex: 1, fontSize: 12, minHeight: 40, resize: 'vertical' }} />
                <button className="t-btn t-btn-sm" onClick={async () => {
                  const sel = document.getElementById('note-order-select') as HTMLSelectElement
                  const txt = document.getElementById('note-content') as HTMLTextAreaElement
                  const tagsEl = document.getElementById('note-tags') as HTMLInputElement
                  if (!sel.value || !txt.value.trim()) return
                  try {
                    await api.journal.addOrderNote(sel.value, {
                      note: txt.value, tags: tagsEl.value.split(',').map(t => t.trim()).filter(Boolean),
                    })
                    txt.value = ''; tagsEl.value = ''
                  } catch (e) { alert(e instanceof Error ? e.message : 'Failed') }
                }} style={{ fontSize: 12 }}>Save</button>
              </div>
            </div>
          </div>
        )}

        {/* ============= PERFORMANCE ============= */}
        {activeTab === 'performance' && (
          <>
            <div className="t-grid-4" style={{ gap: 10 }}>
              {[
                { label: 'CLOSED TRADES', value: perf.trades.length.toString() },
                { label: 'WIN RATE', value: perf.wins + perf.losses > 0 ? `${Math.round((perf.wins / (perf.wins + perf.losses)) * 100)}%` : '-', color: perf.wins + perf.losses > 0 ? 'var(--text-green)' : 'var(--text-faint)' },
                { label: 'OPEN P&L', value: `${totalPnl >= 0 ? '+' : ''}\u20B9${fmt(Math.abs(totalPnl))}`, color: totalPnl >= 0 ? 'var(--text-green)' : 'var(--text-red)' },
                { label: 'STRATEGIES', value: activeStrategies.length.toString(), color: 'var(--violet)' },
              ].map(c => (
                <div key={c.label} className="t-panel" style={{ padding: '12px 14px' }}>
                  <div className="t-faint" style={{ fontSize: 11, fontWeight: 600, letterSpacing: '0.04em' }}>{c.label}</div>
                  <div style={{ fontSize: 26, fontWeight: 700, fontFamily: 'var(--font-mono)', color: c.color || 'var(--text)' }}>{c.value}</div>
                </div>
              ))}
            </div>

            {perf.trades.length === 0 ? (
              <div className="t-panel" style={{ padding: '18px 14px', textAlign: 'center' }}>
                <span className="t-faint" style={{ fontSize: 12 }}>
                  No closed trades yet. The equity curve, drawdown, monthly P&amp;L and win rate appear once a position is opened and closed.
                </span>
              </div>
            ) : (
              <>
                <div className="t-panel" style={{ padding: '12px 14px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                    <h3 style={{ margin: 0, fontSize: 13, fontWeight: 600, letterSpacing: '0.03em' }}>Equity Curve (realised P&amp;L)</h3>
                    <span className="t-faint" style={{ fontSize: 11 }}>{perf.trades.length} closed trades</span>
                  </div>
                  <EquityChart points={perf.curve} height={160} />
                </div>

                <div className="t-panel" style={{ padding: '12px 14px' }}>
                  <h3 style={{ margin: '0 0 8px', fontSize: 13, fontWeight: 600, letterSpacing: '0.03em' }}>Drawdown</h3>
                  <DrawdownChart drawdowns={perf.drawdowns} />
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 120px', gap: 12, alignItems: 'start' }}>
                  <div className="t-panel" style={{ padding: '12px 14px' }}>
                    <h3 style={{ margin: '0 0 8px', fontSize: 13, fontWeight: 600, letterSpacing: '0.03em' }}>Monthly P&amp;L (realised)</h3>
                    <MonthlyChart returns={perf.months.map(m => m.pnl)} />
                    <div className="t-faint" style={{ display: 'flex', gap: 10, flexWrap: 'wrap', fontSize: 11, marginTop: 4 }}>
                      {perf.months.map(m => (
                        <span key={m.month}>{m.month}: {m.pnl >= 0 ? '+' : '-'}{'\u20B9'}{fmt(Math.abs(m.pnl))}</span>
                      ))}
                    </div>
                  </div>
                  <div className="t-panel" style={{ padding: '12px', display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                    <h3 style={{ margin: '0 0 4px', fontSize: 13, fontWeight: 600 }}>Win / Loss</h3>
                    <WinDonut wins={perf.wins} losses={perf.losses} />
                    <div style={{ display: 'flex', gap: 12, marginTop: 6, fontSize: 11 }}>
                      <span style={{ color: 'var(--text-green)' }}>{perf.wins} W</span>
                      <span style={{ color: 'var(--text-red)' }}>{perf.losses} L</span>
                    </div>
                  </div>
                </div>
              </>
            )}

            {/* P&L by Symbol */}
            {pnlBySymbol.length > 0 && (
              <div className="t-panel" style={{ padding: 0 }}>
                <div className="t-panel-header">
                  <h3 className="t-panel-title">P&amp;L by Symbol</h3>
                  <span className="t-faint" style={{ fontSize: 11 }}>{pnlBySymbol.length} active</span>
                </div>
                <div className="t-table-wrap">
                  <table className="t-table" style={{ fontSize: 12 }}>
                    <thead><tr><th>Symbol</th><th>Qty</th><th>Avg</th><th>LTP</th><th>P&amp;L</th></tr></thead>
                    <tbody>
                      {pnlBySymbol.map((p) => (
                        <tr key={p.symbol}>
                          <td style={{ fontWeight: 600 }}>{p.symbol}</td>
                          <td className="t-num">{p.qty}</td>
                          <td className="t-num">\u20B9{fmt(p.avg)}</td>
                          <td className="t-num">{p.ltp ? `\u20B9${fmt(p.ltp)}` : '-'}</td>
                          <td className={`t-num ${p.pnl >= 0 ? 't-up' : 't-down'}`} style={{ fontWeight: 700 }}>
                            {p.pnl >= 0 ? '+' : ''}\u20B9{fmt(p.pnl)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* Strategy Cards */}
            {activeStrategies.length > 0 && (
              <div className="t-grid-2" style={{ gap: 10 }}>
                {activeStrategies.map(s => (
                  <div key={s.strategy_key} className="t-panel" style={{ padding: '14px 16px', borderLeft: '3px solid var(--violet)', transition: 'transform 0.12s' }}
                    onMouseEnter={e => { e.currentTarget.style.transform = 'translateY(-1px)' }}
                    onMouseLeave={e => { e.currentTarget.style.transform = '' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                      <span style={{ fontSize: 16, fontWeight: 700 }}>{s.name}</span>
                      <span className={`t-badge ${s.required_tier === 'free' ? 't-badge-green' : s.required_tier === 'pro' ? 't-badge-violet' : 't-badge-amber'}`} style={{ fontSize: 11, textTransform: 'capitalize' }}>{s.required_tier}</span>
                    </div>
                    <p className="t-faint" style={{ margin: 0, fontSize: 12, lineHeight: 1.4 }}>{s.description}</p>
                  </div>
                ))}
              </div>
            )}

            {/* Download Full Report */}
            {orders.length > 0 && (
              <div style={{ textAlign: 'center', padding: 8 }}>
                <button className="t-btn t-btn-sm t-btn-ghost" onClick={() => csvDownload(
                  ['Symbol', 'Side', 'Qty', 'Price', 'Status', 'P&L', 'Time'],
                  orders.map(o => [o.symbol, o.side, String(o.quantity), fmt(o.price || 0), o.status, '', o.created_at]),
                  `trademetrix-report-${new Date().toISOString().slice(0, 10)}.csv`,
                )}>
                  Download Full Report (CSV)
                </button>
              </div>
            )}
          </>
        )}

        {/* ============= STRATEGIES ============= */}
        {activeTab === 'strategies' && (
          <>
            <div className="t-panel" style={{ padding: 0 }}>
              <div className="t-panel-header">
                <h3 className="t-panel-title">My Strategies ({activeStrategies.length})</h3>
              </div>
              {activeStrategies.length > 0 ? (
                <div style={{ display: 'flex', flexDirection: 'column' }}>
                  {activeStrategies.map(s => (
                    <div key={s.strategy_key} style={{
                      display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                      padding: '14px 16px', borderBottom: '1px solid var(--border)',
                      borderLeft: '3px solid var(--violet)',
                    }}>
                      <div style={{ flex: 1 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 2 }}>
                          <span style={{ fontSize: 16, fontWeight: 700 }}>{s.name}</span>
                          <span className={`t-badge ${s.required_tier === 'free' ? 't-badge-green' : s.required_tier === 'pro' ? 't-badge-violet' : 't-badge-amber'}`} style={{ fontSize: 11, textTransform: 'capitalize' }}>{s.required_tier}</span>
                        </div>
                        <p className="t-faint" style={{ margin: 0, fontSize: 12, lineHeight: 1.4 }}>{s.description}</p>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="t-panel-body" style={{ textAlign: 'center', padding: 20 }}>
                  <span className="t-faint">No strategies assigned yet. Contact your admin to get started.</span>
                </div>
              )}
            </div>
          </>
        )}

        {/* ============= MY PLAN ============= */}
        {activeTab === 'plan' && plan && (
          <>
            {/* Plan Header */}
            <div className="t-panel" style={{ padding: '16px 18px', background: 'linear-gradient(135deg, color-mix(in srgb, var(--violet) 8%, transparent), color-mix(in srgb, var(--cyan) 8%, transparent))', border: '1px solid color-mix(in srgb, var(--violet) 12%, transparent)' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <div>
                  <div style={{ fontSize: 11, fontWeight: 700, letterSpacing: '0.06em', color: 'var(--text-sub)', marginBottom: 4 }}>YOUR PLAN</div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    <span style={{ fontSize: 29, fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--violet)' }}>{plan.tier_label}</span>
                    <span style={{ padding: '3px 10px', borderRadius: 6, background: 'color-mix(in srgb, var(--violet) 12%, transparent)', color: 'var(--violet)', fontSize: 12, fontWeight: 600, border: '1px solid color-mix(in srgb, var(--violet) 20%, transparent)' }}>
                      {plan.tier}
                    </span>
                  </div>
                </div>
                <a href="/pricing" style={{ fontSize: 13, fontWeight: 600, color: 'var(--cyan)', textDecoration: 'none' }}>
                  Upgrade Plan
                </a>
              </div>
            </div>

            {/* Capabilities Grid */}
            <div style={{ marginBottom: 16 }}>
              <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 10, letterSpacing: '0.03em' }}>
                PLAN CAPABILITIES
              </div>
              <div className="t-grid-3" style={{ gap: 10 }}>
                {[
                  { label: 'Max Active Strategies', value: String((plan.capabilities.max_active_strategies as number) || 1), desc: 'Number of strategies you can run simultaneously' },
                  { label: 'Live Trading', value: (plan.capabilities.live_trading_allowed as boolean) ? 'Enabled' : 'Disabled', desc: 'Deploy strategies in live markets', color: (plan.capabilities.live_trading_allowed as boolean) ? 'var(--green)' : 'var(--text-sub)' },
                  { label: 'Backtest Allowed', value: (plan.capabilities.backtest_allowed as boolean) ? 'Yes' : 'No', desc: 'Run historical strategy tests', color: (plan.capabilities.backtest_allowed as boolean) ? 'var(--green)' : 'var(--text-sub)' },
                  { label: 'Backtest Years', value: String((plan.capabilities.backtest_years as number) || 0), desc: 'Historical data depth for backtests' },
                  { label: 'Builder Allowed', value: (plan.capabilities.builder_allowed as boolean) ? 'Yes' : 'No', desc: 'Create custom strategies', color: (plan.capabilities.builder_allowed as boolean) ? 'var(--green)' : 'var(--text-sub)' },
                  { label: 'Daily Loss Floor', value: `₹${(plan.capabilities.daily_loss_floor as number) || 0}`, desc: 'Maximum daily loss before auto-stop' },
                  { label: 'Trailing SL', value: (plan.capabilities.trailing_sl_allowed as boolean) ? 'Enabled' : 'Disabled', desc: 'Use trailing stop-loss orders', color: (plan.capabilities.trailing_sl_allowed as boolean) ? 'var(--green)' : 'var(--text-sub)' },
                  { label: 'Paper Crypto/Forex', value: (plan.capabilities.paper_crypto_forex_allowed as boolean) ? 'Yes' : 'No', desc: 'Paper trade crypto and forex pairs', color: (plan.capabilities.paper_crypto_forex_allowed as boolean) ? 'var(--green)' : 'var(--text-sub)' },
                  { label: 'Reentry Squareoff', value: (plan.capabilities.reentry_squareoff_allowed as boolean) ? 'Yes' : 'No', desc: 'Re-enter after squareoff', color: (plan.capabilities.reentry_squareoff_allowed as boolean) ? 'var(--green)' : 'var(--text-sub)' },
                ].map(item => (
                  <div key={item.label} className="t-panel" style={{ padding: '12px 14px' }}>
                    <div className="t-faint" style={{ fontSize: 11, fontWeight: 600, marginBottom: 4, letterSpacing: '0.03em' }}>{item.label}</div>
                    <div style={{ fontSize: 22, fontWeight: 700, fontFamily: 'var(--font-mono)', color: item.color || 'var(--text)', marginBottom: 2 }}>
                      {item.value}
                    </div>
                    <div className="t-faint" style={{ fontSize: 11, lineHeight: 1.3 }}>{item.desc}</div>
                  </div>
                ))}
              </div>
            </div>

            {/* Active Strategies Summary */}
            {strategies.length > 0 && (
              <div className="t-panel" style={{ padding: '14px 16px' }}>
                <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 10, letterSpacing: '0.03em' }}>
                  ASSIGNED STRATEGIES ({strategies.length})
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {strategies.map(s => (
                    <div key={s.strategy_key} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', background: 'var(--panel-2)', borderRadius: 6, border: '1px solid var(--border)' }}>
                      <div style={{ flex: 1 }}>
                        <div style={{ fontWeight: 600, fontSize: 14 }}>{s.name}</div>
                        <div className="t-faint" style={{ fontSize: 11 }}>{s.description}</div>
                      </div>
                      <span style={{ padding: '2px 8px', borderRadius: 4, fontSize: 11, fontWeight: 600, background: 'color-mix(in srgb, var(--violet) 12%, transparent)', color: 'var(--violet)', border: '1px solid color-mix(in srgb, var(--violet) 20%, transparent)', textTransform: 'capitalize' }}>
                        {s.required_tier}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Broker Connections Summary */}
            <div className="t-panel" style={{ padding: '14px 16px' }}>
              <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 10, letterSpacing: '0.03em' }}>
                BROKER CONNECTIONS
              </div>
              <div className="t-grid-3" style={{ gap: 10 }}>
                <div className="t-panel" style={{ padding: '12px 14px', textAlign: 'center' }}>
                  <div style={{ fontSize: 29, fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--cyan)' }}>{brokers.length}</div>
                  <div className="t-faint" style={{ fontSize: 11 }}>Total Connected</div>
                </div>
                <div className="t-panel" style={{ padding: '12px 14px', textAlign: 'center' }}>
                  <div style={{ fontSize: 29, fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--green)' }}>{brokers.filter(b => b.is_active).length}</div>
                  <div className="t-faint" style={{ fontSize: 11 }}>Active</div>
                </div>
                <div className="t-panel" style={{ padding: '12px 14px', textAlign: 'center' }}>
                  <div style={{ fontSize: 29, fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--text-sub)' }}>{brokers.length - brokers.filter(b => b.is_active).length}</div>
                  <div className="t-faint" style={{ fontSize: 11 }}>Inactive</div>
                </div>
              </div>
              <div style={{ marginTop: 12 }}>
                <a href="/portal/brokers" style={{ fontSize: 13, fontWeight: 600, color: 'var(--cyan)', textDecoration: 'none' }}>
                  Manage Broker Connections →
                </a>
              </div>
            </div>
          </>
        )}

        {/* ============= BROKERS ============= */}
        {activeTab === 'brokers' && (
          <>
            <div className="t-panel" style={{ padding: 0 }}>
              <div className="t-panel-header">
                <h3 className="t-panel-title">Connected Brokers ({brokers.length})</h3>
              </div>
              {brokers.length > 0 ? (
                <div style={{ display: 'flex', flexDirection: 'column' }}>
                  {brokers.map(b => {
                    const meta = getBrokerMeta(b.broker)
                    const displayName = meta?.display_name || b.broker
                    return (
                      <div key={b.id} style={{
                        display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                        padding: '12px 16px', borderBottom: '1px solid var(--border)',
                      }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                          <BrokerLogo broker={b.broker} size={28} />
                          <span style={{ fontWeight: 600, fontSize: 16 }}>{displayName}</span>
                          {/* Two rows for one broker are otherwise two identical names. */}
                          <span className="t-faint" style={{ fontSize: 12 }}>
                            {credRole(b) === 'market_data' ? 'market data' : 'execution'}
                          </span>
                          {b.is_active && <span className="t-badge t-badge-green" style={{ fontSize: 11 }}>Active</span>}
                        </div>
                        <div style={{ display: 'flex', gap: 6 }}>
                          {!b.is_active && (
                            <button className="t-btn t-btn-xs t-btn-ghost" onClick={() => handleActivateBroker(b.broker, credRole(b))}
                              style={{ color: 'var(--cyan)' }}>Activate</button>
                          )}
                          {meta?.oauth_available && (
                            <button className="t-btn t-btn-xs t-btn-primary" style={{ fontSize: 11 }}
                              onClick={async () => {
                                try {
                                  let url = ''
                                  const r = await api.brokers.authUrl(b.broker) as { auth_url: string }
                                  url = r.auth_url
                                  if (url) window.open(url, '_blank')
                                } catch (e) { console.error('authorize broker', e) }
                              }}>
                              Authorize
                            </button>
                          )}
                          <button className="t-btn t-btn-xs t-btn-ghost" onClick={() => handleDisconnectBroker(b.broker)}
                            style={{ color: 'var(--text-red)' }}>Remove</button>
                        </div>
                      </div>
                    )
                  })}
                </div>
              ) : (
                <div className="t-panel-body" style={{ textAlign: 'center', padding: 20 }}>
                  <span className="t-faint">No brokers connected yet</span>
                </div>
              )}
            </div>

            <div className="t-panel" style={{ padding: '14px 16px' }}>
              <h3 style={{ margin: '0 0 8px', fontSize: 13, fontWeight: 600, letterSpacing: '0.03em' }}>
                {connectForm ? `Connect ${(getBrokerMeta(connectForm.broker)?.display_name || connectForm.broker)}` : 'Available Brokers'}
              </h3>
              {authUrl && (
                <div style={{
                  padding: '8px 12px', borderRadius: 6, fontSize: 12, marginBottom: 10,
                  background: 'color-mix(in srgb, var(--green) 8%, transparent)', color: 'var(--text-green)',
                  border: '1px solid color-mix(in srgb, var(--green) 12%, transparent)',
                }}>
                  Credentials saved.{' '}
                  <a href={authUrl} target="_blank" rel="noopener noreferrer"
                    style={{ color: 'var(--cyan)', textDecoration: 'underline' }}>
                    Click here to authorize via OAuth
                  </a>
                </div>
              )}
              {connectForm ? (() => {
                const meta = getBrokerMeta(connectForm.broker)
                return (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    {meta?.instructions && (
                      <div style={{ fontSize: 12, color: 'var(--text-faint)', whiteSpace: 'pre-line', lineHeight: 1.5, padding: '6px 10px', background: 'var(--bg-sub)', borderRadius: 6 }}>
                        {meta.instructions}
                      </div>
                    )}

                    {/* Same two roles as the /brokers dialog, same wording. The wrong
                        answer is silent: saved as execution, it replaces the broker that
                        places orders. */}
                    <div>
                      <label className="t-label" style={{ fontSize: 12 }}>This credential is for</label>
                      <div style={{ display: 'flex', gap: 8 }}>
                        {([
                          ['execution', 'Placing orders', 'Executes your trades.'],
                          ['market_data', 'Pricing only', 'Reads quotes; cannot place orders.'],
                        ] as const).map(([value, label, hint]) => (
                          <button
                            key={value}
                            type="button"
                            onClick={() => setConnectForm({ ...connectForm, role: value })}
                            className={`t-btn t-btn-xs ${connectForm.role === value ? 't-btn-primary' : 't-btn-ghost'}`}
                            style={{ flex: 1, textAlign: 'left', padding: '6px 8px', lineHeight: 1.35 }}
                          >
                            <span style={{ display: 'block', fontWeight: 600 }}>{label}</span>
                            <span style={{ display: 'block', fontSize: 11, opacity: 0.7 }}>{hint}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                    {meta?.fields.map((field: BrokerFieldMeta) => (
                      <div key={field.key}>
                        <label className="t-label" style={{ fontSize: 12 }}>{field.label}</label>
                        <input className="t-input" style={{ width: '100%' }}
                          type={field.type === 'password' ? 'password' : 'text'}
                          placeholder={field.placeholder || ''}
                          value={connectForm.fields[field.key] || ''}
                          onChange={e => setConnectForm({
                            ...connectForm,
                            fields: { ...connectForm.fields, [field.key]: e.target.value },
                          })} />
                      </div>
                    ))}
                    {meta?.has_additional_params && meta.additional_params_fields?.map((field: BrokerFieldMeta) => (
                      <div key={field.key}>
                        <label className="t-label" style={{ fontSize: 12 }}>{field.label}</label>
                        <input className="t-input" style={{ width: '100%' }}
                          type={field.type === 'password' ? 'password' : 'text'}
                          placeholder={field.placeholder || ''}
                          value={connectForm.additional_params[field.key] || ''}
                          onChange={e => setConnectForm({
                            ...connectForm,
                            additional_params: { ...connectForm.additional_params, [field.key]: e.target.value },
                          })} />
                      </div>
                    ))}
                    {brokerError && <span className="t-down" style={{ fontSize: 12 }}>{brokerError}</span>}
                    <div style={{ display: 'flex', gap: 8 }}>
                      <button className="t-btn t-btn-sm t-btn-primary" onClick={handleConnectBroker} disabled={connecting}>
                        {connecting ? 'Connecting...' : 'Connect'}
                      </button>
                      <button className="t-btn t-btn-sm t-btn-ghost" onClick={() => { setConnectForm(null); setBrokerError('') }}>
                        Cancel
                      </button>
                    </div>
                    {meta?.oauth_available && (
                      <div className="t-faint" style={{ fontSize: 11, lineHeight: 1.4 }}>
                        After saving credentials, you’ll need to authorize via OAuth.
                      </div>
                    )}
                  </div>
                )
              })() : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {brokerMeta.filter(m => availBrokers.includes(m.broker)).map(m => {
                    const connected = brokers.some(c => c.broker === m.broker)
                    return (
                      <div key={m.broker} style={{
                        display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                        padding: '10px 12px', borderRadius: 6,
                        background: 'var(--bg-sub)', border: '1px solid var(--border)',
                      }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <BrokerLogo broker={m.broker} size={24} />
                          <span style={{ fontWeight: 600, fontSize: 14 }}>{m.display_name}</span>
                          <span className="t-faint" style={{ fontSize: 11, marginLeft: 6, textTransform: 'none' }}>({m.auth_type})</span>
                          <p style={{ margin: '2px 0 0', fontSize: 11, color: 'var(--text-faint)', lineHeight: 1.3 }}>{m.description}</p>
                        </div>
                        <button className={`t-btn t-btn-xs ${connected ? 't-btn-ghost' : 't-btn-primary'}`}
                          onClick={() => {
                            if (!connected) {
                              setConnectForm({ broker: m.broker, role: 'execution', fields: {}, additional_params: {} })
                            }
                          }}
                          disabled={connected}>
                          {connected ? '\u2713 Connected' : '+ Connect'}
                        </button>
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          </>
        )}

      </div>

      {/* === Footer === */}
      <footer style={{
        height: 32, display: 'flex', alignItems: 'center', justifyContent: 'center',
        borderTop: '1px solid var(--border)', fontSize: 11, color: 'var(--text-faint)',
        fontFamily: 'var(--font-mono)',
      }}>
        TradeMetrix Terminal v{getAppVersion()} &middot; Client Portal &middot; Data refreshes every 15s
      </footer>
    </div>
  )
}

/* ===================================================================
   OTP LOGIN / SIGNUP SCREEN
   =================================================================== */

function OTPScreen({ onVerify }: { onVerify: (email: string) => void }) {
  const [step, setStep] = useState<'email' | 'otp' | 'register'>('email')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [fullName, setFullName] = useState('')
  const [phone, setPhone] = useState('')
  const [otp, setOtp] = useState(['', '', '', '', '', ''])
  const [sending, setSending] = useState(false)
  const [verifying, setVerifying] = useState(false)
  const [error, setError] = useState('')
  const [resendTimer, setResendTimer] = useState(0)
  const [userExists, setUserExists] = useState<boolean | null>(null)
  const [debugOtp, setDebugOtp] = useState('')

  useEffect(() => {
    if (resendTimer <= 0) return
    const t = setInterval(() => setResendTimer(p => p - 1), 1000)
    return () => clearInterval(t)
  }, [resendTimer])

  const handleSendOTP = async () => {
    if (!email || !email.includes('@')) { setError('Enter a valid email'); return }
    setError(''); setSending(true)
    try {
      const res = await api.auth.sendOTP({ email })
      setUserExists(res.exists)
      setSending(false)
      if (res.exists) {
        setStep('otp')
        setResendTimer(30)
      } else {
        setStep('register')
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to send OTP')
      setSending(false)
    }
  }

  const handleRegister = async () => {
    if (!email) { setError('Email is required'); return }
    // Registration. The copy here said 6 while /auth/register-with-otp enforces 8 plus
    // upper, lower, digit and symbol, so the form accepted values the API rejected with a
    // reason the user had never been shown.
    if (password.length < 8) { setError('Password must be at least 8 characters long'); return }
    if (!/[A-Z]/.test(password)) { setError('Password must contain at least one uppercase letter'); return }
    if (!/[a-z]/.test(password)) { setError('Password must contain at least one lowercase letter'); return }
    if (!/[0-9]/.test(password)) { setError('Password must contain at least one digit'); return }
    if (!/[^A-Za-z0-9]/.test(password)) { setError('Password must contain at least one special character'); return }
    setError(''); setSending(true)
    try {
      const res = await api.auth.registerWithOTP({ email, password, full_name: fullName || undefined, phone: phone || undefined })
      setSending(false)
      setStep('otp')
      setResendTimer(30)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Registration failed')
      setSending(false)
    }
  }

  const handleVerifyOTP = async () => {
    const entered = otp.join('')
    if (entered.length !== 6) { setError('Enter the full 6-digit code'); return }
    setError(''); setVerifying(true)
    try {
      await api.auth.verifyOTP({ email, otp: entered })
      setVerifying(false)
      onVerify(email)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Invalid OTP')
      setVerifying(false)
    }
  }

  const handleResend = async () => {
    if (resendTimer > 0) return
    setError(''); setSending(true)
    try {
      const res = await api.auth.sendOTP({ email })
      setSending(false)
      setResendTimer(30)
      setOtp(['', '', '', '', '', ''])
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to resend')
      setSending(false)
    }
  }

  const handleOtpInput = (i: number, val: string) => {
    if (!/^\d?$/.test(val)) return
    const newOtp = [...otp]; newOtp[i] = val; setOtp(newOtp)
    if (val && i < 5) document.getElementById(`otp-${i + 1}`)?.focus()
  }
  const handleOtpKey = (i: number, key: string) => {
    if (key === 'Backspace' && !otp[i] && i > 0) document.getElementById(`otp-${i - 1}`)?.focus()
    if (key === 'Enter') handleVerifyOTP()
  }

  return (
    <div style={{
      minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center',
      background: 'var(--bg)', padding: 16,
    }}>
      <div style={{
        width: '100%', maxWidth: 400,
        padding: '32px 28px', borderRadius: 12,
        border: '1px solid var(--border)',
        background: 'var(--bg-secondary)',
        boxShadow: '0 8px 32px rgba(0,0,0,0.3)',
      }}>
        <div style={{ textAlign: 'center', marginBottom: 28 }}>
          <div style={{
            display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
            width: 48, height: 48, borderRadius: 12,
            background: 'var(--gradient-primary)', marginBottom: 12,
            fontSize: 24, fontWeight: 700, color: 'var(--text-inverse)',
          }}>TM</div>
          <h2 style={{ fontSize: 22, fontWeight: 700, margin: '0 0 4px' }}>Client Portal</h2>
          <p className="t-faint" style={{ fontSize: 13, margin: 0 }}>
            {step === 'email' ? 'Sign in to view your trading dashboard' :
             step === 'register' ? 'Create your account' :
             `Enter the code sent to ${email}`}
          </p>
        </div>

        {step === 'email' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <label className="t-label" style={{ fontSize: 12 }}>Email Address</label>
            <input className="t-input" type="email" placeholder="you@example.com" value={email}
              onChange={e => setEmail(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && handleSendOTP()}
              autoFocus />
            {error && <span className="t-down" style={{ fontSize: 12 }}>{error}</span>}
            <button className="t-btn t-btn-primary" onClick={handleSendOTP} disabled={sending}
              style={{ width: '100%', height: 36 }}>
              {sending ? 'Sending OTP...' : 'Send OTP'}
            </button>
          </div>
        )}

        {step === 'register' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <label className="t-label" style={{ fontSize: 12 }}>Full Name</label>
            <input className="t-input" placeholder="Your name" value={fullName}
              onChange={e => setFullName(e.target.value)} autoFocus />
            <label className="t-label" style={{ fontSize: 12 }}>Email Address</label>
            <input className="t-input" type="email" placeholder="you@example.com" value={email}
              onChange={e => setEmail(e.target.value)} />
            <label className="t-label" style={{ fontSize: 12 }}>Phone (for OTP)</label>
            <input className="t-input" type="tel" placeholder="+919876543210" value={phone}
              onChange={e => setPhone(e.target.value)} />
            <label className="t-label" style={{ fontSize: 12 }}>Password</label>
            <input className="t-input" type="password" placeholder="Min 6 characters" value={password}
              onChange={e => setPassword(e.target.value)} />
            {error && <span className="t-down" style={{ fontSize: 12 }}>{error}</span>}
            <button className="t-btn t-btn-primary" onClick={handleRegister} disabled={sending}
              style={{ width: '100%', height: 36 }}>
              {sending ? 'Creating account...' : 'Create Account & Send OTP'}
            </button>
            <div style={{ textAlign: 'center' }}>
              <button style={{
                background: 'none', border: 'none', color: 'var(--text-sub)', fontSize: 12,
                cursor: 'pointer', fontFamily: 'var(--font-sans)',
                textDecoration: 'underline', textUnderlineOffset: 2,
              }} onClick={() => setStep('email')}>
                Already have an account? Sign in
              </button>
            </div>
          </div>
        )}

        {step === 'otp' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16, alignItems: 'center' }}>
            <div style={{
              padding: '8px 12px', borderRadius: 6, fontSize: 12,
              background: 'color-mix(in srgb, var(--green) 8%, transparent)', color: 'var(--text-green)',
              width: '100%', textAlign: 'center',
              border: '1px solid color-mix(in srgb, var(--green) 12%, transparent)',
            }}>
              OTP sent to {email}
            </div>
            {debugOtp && (
              <div style={{
                padding: '8px 12px', borderRadius: 6, fontSize: 14,
                background: 'color-mix(in srgb, var(--amber) 10%, transparent)', color: '#ffc107',
                width: '100%', textAlign: 'center', fontFamily: 'var(--font-mono)',
                border: '1px solid color-mix(in srgb, var(--amber) 20%, transparent)',
              }}>
                Dev OTP: <strong>{debugOtp}</strong>
              </div>
            )}
            <div style={{ display: 'flex', gap: 8 }}>
              {otp.map((d, i) => (
                  <input key={i} id={`otp-${i}`}
                  style={otpInputStyle(d !== '')}
                  type="text" inputMode="numeric" maxLength={1}
                  value={d}
                  onChange={e => handleOtpInput(i, e.target.value)}
                  onKeyDown={e => handleOtpKey(i, e.key)}
                  autoFocus={i === 0}
                />
              ))}
            </div>
            {error && <span className="t-down" style={{ fontSize: 12 }}>{error}</span>}
            <button className="t-btn t-btn-primary" onClick={handleVerifyOTP} disabled={verifying}
              style={{ width: '100%', height: 36 }}>
              {verifying ? 'Verifying...' : 'Verify & Sign In'}
            </button>
            <button className="t-btn t-btn-ghost" onClick={handleResend} disabled={sending || resendTimer > 0}
              style={{ width: '100%', height: 32, fontSize: 13 }}>
              {resendTimer > 0 ? `Resend in ${resendTimer}s` : sending ? 'Resending...' : 'Resend OTP'}
            </button>
            <button style={{
              background: 'none', border: 'none', color: 'var(--text-sub)', fontSize: 12,
              cursor: 'pointer', fontFamily: 'var(--font-sans)',
            }} onClick={() => { setStep('email'); setError(''); setUserExists(null) }}>
              Change email
            </button>
          </div>
        )}
      </div>
    </div>
  )
}

/* ===================================================================
   PORTAL PAGE ROOT
   =================================================================== */

export default function PortalPage() {
  const [authenticated, setAuthenticated] = useState(false)
  const [email, setEmail] = useState('')
  const [user, setUser] = useState<UserInfo | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const savedEmail = sessionStorage.getItem('tm_portal_email')
    const savedUser = sessionStorage.getItem('tm_portal_user')
    if (savedEmail) {
      setEmail(savedEmail)
      if (savedUser) {
        try { setUser(JSON.parse(savedUser)) } catch (e) { console.error('Failed to parse saved user', e) }
      }
      setAuthenticated(true)
    }
    setLoading(false)
  }, [])

  const handleVerify = async (newEmail: string) => {
    sessionStorage.setItem('tm_portal_email', newEmail)
    setEmail(newEmail)
    try {
      const me = await api.auth.me()
      const info: UserInfo = {
        id: me.id, email: me.email, full_name: me.full_name || '',
        phone: (me as { phone?: string }).phone || '',
        subscription_tier: me.subscription_tier || 'free',
      }
      sessionStorage.setItem('tm_portal_user', JSON.stringify(info))
      setUser(info)
    } catch {
      setUser(null)
    }
    setAuthenticated(true)
  }

  const handleSignOut = () => {
    sessionStorage.removeItem('tm_portal_email')
    sessionStorage.removeItem('tm_portal_user')
    api.auth.signout().catch(() => {})
    setAuthenticated(false)
    setEmail('')
    setUser(null)
  }

  if (loading) return <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'var(--bg)' }}>
    <div className="t-dot t-dot-green t-dot-pulse" />
  </div>

  if (!authenticated) {
    return <OTPScreen onVerify={handleVerify} />
  }

  return <ClientDashboard email={email} user={user} onSignOut={handleSignOut} />
}