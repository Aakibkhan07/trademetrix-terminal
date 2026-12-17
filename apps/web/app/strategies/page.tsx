'use client'

import { useEffect, useState, useCallback } from 'react'
import { Dialog } from '@/components/ui/dialog'
import { api } from '@/lib/api'
import Link from 'next/link'
import { SkeletonCard } from '@/components/skeleton'
import { ErrorMessage } from '@/components/error-message'
import DeployWizard from '@/components/workspace/strategy-builder/deploy-wizard'
import { traderStatusMeta } from '@/lib/strategy-labels'

interface Strategy {
  id: string
  name: string
  type: string
  is_active: boolean
  created_at: string
}

interface BuilderStrategy {
  id: string
  name?: string
  type?: string
  status?: string
  created_at?: string
  updated_at?: string
  deployment?: { mode?: string; broker?: string; symbol?: string }
  template?: string
}

interface RuntimeEntry {
  strategy_id: string
  status: string
  started_at: string
  symbol: string
  interval: string
  mode?: string
  candles?: number
  signals?: number
  orders_placed?: number
  orders_filled?: number
  orders_rejected?: number
  errors?: number
  last_error?: string
  last_activity?: string
  avg_latency_ms?: number
  pnl?: number
  health?: string
}

function Stat({ label, value, danger }: { label: string; value?: number; danger?: boolean }) {
  return (
    <span style={{ fontSize: 12, color: danger ? 'var(--red)' : 'var(--text-faint)' }}>
      {label}: <b style={{ color: danger ? 'var(--red)' : 'var(--text)' }}>{value ?? 0}</b>
    </span>
  )
}

export default function StrategiesPage() {
  const [strategies, setStrategies] = useState<Strategy[]>([])
  const [builderStrategies, setBuilderStrategies] = useState<BuilderStrategy[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [showCreate, setShowCreate] = useState(false)
  const [name, setName] = useState('')
  const [strategyType, setStrategyType] = useState('trend_rider')
  const [symbol, setSymbol] = useState('NIFTY')
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState('')
  const [running, setRunning] = useState<RuntimeEntry[]>([])
  const [killBusy, setKillBusy] = useState('')
  const [deployTarget, setDeployTarget] = useState<BuilderStrategy | null>(null)
  const [busyId, setBusyId] = useState('')

  const loadDashboard = useCallback(async () => {
    try {
      const d = await api.builder.dashboard()
      // Same distinction as app/paper: the dashboard list keeps stopped strategies, so its
      // length is not the running count. See the note there.
      const entries = (d as { running: RuntimeEntry[] }).running || []
      setRunning(entries.filter((r) => r.status === 'running'))
    } catch {
      setRunning([])
    }
  }, [])

  useEffect(() => { loadDashboard() }, [loadDashboard])

  useEffect(() => {
    const t = setInterval(loadDashboard, 30000)
    return () => clearInterval(t)
  }, [loadDashboard])

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const [d, b] = await Promise.all([
        api.strategies.list(),
        api.builder.list().catch(() => ({ strategies: [] as BuilderStrategy[] })),
      ])
      setStrategies((d as { strategies: Strategy[] }).strategies || [])
      setBuilderStrategies((b as { strategies: BuilderStrategy[] }).strategies || [])
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load strategies')
      setStrategies([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const handleEmergencyStop = async () => {
    if (!window.confirm('EMERGENCY STOP: halt every running strategy for your account now?')) return
    setKillBusy('halting')
    try {
      await api.runtime.emergencyStop()
      await loadDashboard()
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Emergency stop failed')
    } finally {
      setKillBusy('')
    }
  }

  const handleRelease = async () => {
    if (!window.confirm('Release the emergency stop? Strategies will pause-only; resume manually.')) return
    setKillBusy('releasing')
    try {
      await api.runtime.release()
      await loadDashboard()
    } finally {
      setKillBusy('')
    }
  }

  const handleRowEmergency = async (id: string) => {
    if (!window.confirm(`Emergency stop the running strategy ${id}?`)) return
    try {
      await api.runtime.emergencyStop(id, 'Emergency stop from strategies console')
      await loadDashboard()
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Emergency stop failed')
    }
  }

  const handleCreate = async () => {
    if (!name.trim()) return
    setCreating(true)
    setCreateError('')
    try {
      await api.strategies.create({ name, type: 'builtin', config: { type: strategyType, symbol } })
      setShowCreate(false)
      setName('')
      load()
    } catch (e) {
      setCreateError(e instanceof Error ? e.message : 'Failed to create strategy')
    } finally {
      setCreating(false)
    }
  }

  const handleToggle = async (s: Strategy) => {
    await api.strategies.update(s.id, { is_active: !s.is_active })
    load()
  }

  const handleDelete = async (id: string) => {
    if (!window.confirm(`Delete strategy ${id}?`)) return
    try {
      await api.strategies.delete(id)
      load()
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Delete failed')
    }
  }

  const runAction = async (id: string, fn: () => Promise<unknown>, label: string) => {
    setBusyId(id)
    try {
      await fn()
      await Promise.all([load(), loadDashboard()])
    } catch (e) {
      window.alert(`${label} failed: ${e instanceof Error ? e.message : e}`)
    } finally {
      setBusyId('')
    }
  }

  const statusOf = (s: BuilderStrategy) => {
    const st = (s.status || '').toUpperCase()
    const mode = s.deployment?.mode
    const isRun = running.some(r => r.strategy_id === s.id && r.status === 'running')
    return traderStatusMeta(isRun && !['LIVE', 'PAPER'].includes(st) ? (mode === 'live' ? 'LIVE' : 'PAPER') : st, isRun ? (mode || 'paper') : undefined)
  }

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 24, flexWrap: 'wrap', gap: 8 }}>
        <div>
          <h1 className="t-page-title">Strategies</h1>
          <p className="t-page-subtitle" style={{ marginTop: 4 }}>
            Pick a strategy, test it on past data, then run it in paper mode on live prices.
          </p>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <a href="/strategies/results" className="t-btn t-btn-sm t-btn-primary">Results</a>
          <a href="/strategies/catalog" className="t-btn t-btn-sm">Catalog</a>
          <a href="/strategies/multi-leg" className="t-btn t-btn-sm">Multi-Leg</a>
          <button className="t-btn-primary" onClick={() => setShowCreate(true)}>
            + New Strategy
          </button>
        </div>
      </div>

      {strategies.length === 0 && builderStrategies.length === 0 && !loading && (
        <div style={{ background: 'color-mix(in srgb, var(--cyan) 6%, transparent)', border: '1px solid rgba(230, 180, 60, 0.25)', borderRadius: 10, padding: '12px 16px', marginBottom: 20, display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <div>
            <p style={{ margin: 0, fontSize: 16, color: 'var(--cyan)', fontWeight: 500 }}>No strategies yet</p>
            <p style={{ margin: '2px 0 0', fontSize: 14, color: 'var(--text-faint)' }}>Create your first strategy or explore the built-in types below.</p>
          </div>
          <button className="t-btn t-btn-sm" onClick={() => setShowCreate(true)}>Create Strategy</button>
        </div>
      )}

      {showCreate && (
        <Dialog onClose={() => setShowCreate(false)} maxWidth={400} title={<h2 style={{ fontFamily: 'var(--font-sans)', fontSize: 22, margin: '0 0 16px' }}>Create Strategy</h2>}>
          <div style={{ marginBottom: 12 }}>
            <label className="t-stat-label" style={{ display: 'block', marginBottom: 4 }}>Name</label>
            <input className="t-input" value={name} onChange={(e) => setName(e.target.value)} placeholder="My Strategy" />
          </div>
          <div style={{ marginBottom: 12 }}>
            <label className="t-stat-label" style={{ display: 'block', marginBottom: 4 }}>Type</label>
            <select className="t-select" value={strategyType} onChange={(e) => setStrategyType(e.target.value)}>
              <option value="trend_rider">Trend Rider</option>
              <option value="orb_pro">ORB Pro</option>
              <option value="smc_sniper">SMC Sniper</option>
              <option value="expiry_hunter">Expiry Hunter</option>
              <option value="rsi_mean_reversion">RSI Mean Reversion</option>
              <option value="bollinger_bandit">Bollinger Bandit</option>
              <option value="macd_cross">MACD Crossover</option>
              <option value="vwap_band">VWAP Band</option>
            </select>
          </div>
          <div style={{ marginBottom: 12 }}>
            <label className="t-stat-label" style={{ display: 'block', marginBottom: 4 }}>Symbol</label>
            <input className="t-input" value={symbol} onChange={(e) => setSymbol(e.target.value)} placeholder="NIFTY" />
          </div>
          {createError && (
            <div style={{ background: 'color-mix(in srgb, var(--red) 10%, transparent)', border: '1px solid rgba(248,113,113,0.2)', borderRadius: 8, padding: '8px 12px', marginBottom: 12, fontSize: 14, color: 'var(--red)' }}>
              {createError}
            </div>
          )}
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
            <button className="t-btn" onClick={() => setShowCreate(false)} disabled={creating}>Cancel</button>
            <button className="t-btn-primary" onClick={handleCreate} disabled={creating}>
              {creating ? 'Creating...' : 'Create Strategy'}
            </button>
          </div>
        </Dialog>
      )}

      {deployTarget && (
        <DeployWizard
          strategyId={deployTarget.id}
          status={(deployTarget.status || '').toUpperCase()}
          defaultSymbol={deployTarget.deployment?.symbol || symbol}
          onClose={() => setDeployTarget(null)}
          onDeployed={() => { setDeployTarget(null); load(); loadDashboard() }}
        />
      )}

      {loading ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {Array.from({ length: 3 }).map((_, i) => <SkeletonCard key={i} />)}
        </div>
      ) : error ? (
        <ErrorMessage message={error} onRetry={load} />
      ) : (
        <>
          {running.length > 0 && (
            <div className="t-panel" style={{ padding: '18px 20px', marginBottom: 24 }}>
              <div className="t-panel-header" style={{ marginBottom: 14 }}>
                <h3 className="t-panel-title" style={{ fontSize: 18 }}>Execution Dashboard</h3>
                <span className="t-badge t-badge-green" style={{ fontSize: 11 }}>{running.length} running</span>
              </div>
              <div style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
                <button className="t-btn t-btn-sm t-btn-danger" onClick={handleEmergencyStop} disabled={!!killBusy} style={{ fontSize: 12 }}>
                  {killBusy === 'halting' ? 'Halting…' : '🛑 Emergency Stop (all)'}
                </button>
                <button className="t-btn t-btn-sm" onClick={handleRelease} disabled={!!killBusy} style={{ fontSize: 12 }}>
                  {killBusy === 'releasing' ? 'Releasing…' : '◆ Release Emergency Stop'}
                </button>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {running.map((r) => {
                  const meta = traderStatusMeta(r.status, r.mode)
                  return (
                    <div key={r.strategy_id} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 10px', borderRadius: 8, background: 'var(--bg-secondary)', border: '1px solid var(--border)', flexWrap: 'wrap' }}>
                      <span className={`t-badge ${meta.variant === 'red' ? 't-badge-red' : meta.variant === 'amber' ? 't-badge-amber' : meta.variant === 'cyan' ? 't-badge-cyan' : 't-badge-green'}`} style={{ fontSize: 11, flexShrink: 0 }}>
                        {meta.label}
                      </span>
                      <span className={`t-badge ${r.health === 'ok' ? 't-badge-green' : 't-badge-red'}`} style={{ fontSize: 11, flexShrink: 0 }}>
                        {r.health === 'ok' ? '● Healthy' : '● Degraded'}
                      </span>
                      <span style={{ fontSize: 14, fontWeight: 700 }}>{r.symbol || '—'}</span>
                      <span className="t-faint" style={{ fontSize: 12 }}>{r.interval || '—'}</span>
                      <span style={{ flex: 1 }} />
                      <Stat label="Candles" value={r.candles} />
                      <Stat label="Signals" value={r.signals} />
                      <Stat label="Orders" value={r.orders_placed} />
                      <Stat label="Filled" value={r.orders_filled} />
                      <Stat label="Rejected" value={r.orders_rejected} />
                      <Stat label="Errors" value={r.errors} danger={!!r.errors && r.errors > 0} />
                      <span style={{ fontSize: 13, fontWeight: 700, color: (r.pnl || 0) >= 0 ? 'var(--green)' : 'var(--red)' }}>
                        {(r.pnl || 0) >= 0 ? '+' : ''}{r.pnl?.toFixed(2)}
                      </span>
                      <button className="t-btn t-btn-sm t-btn-danger" onClick={() => handleRowEmergency(r.strategy_id)} style={{ fontSize: 12 }}>
                        Emergency
                      </button>
                      <Link href={`/strategies/builder?id=${r.strategy_id}`} className="t-btn t-btn-sm" style={{ fontSize: 12 }}>Open</Link>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          <h2 style={{ fontFamily: 'var(--font-sans)', fontSize: 18, margin: '0 0 14px', color: 'var(--text)' }}>
            Saved Strategies ({builderStrategies.length + strategies.length})
          </h2>

          {builderStrategies.length > 0 && (
            <div className="t-grid-auto" style={{ marginBottom: 28 }}>
              {builderStrategies.map((s) => {
                const meta = statusOf(s)
                const isRunning = running.some(r => r.strategy_id === s.id && r.status === 'running')
                const st = (s.status || '').toUpperCase()
                const busy = busyId === s.id
                return (
                  <div key={s.id} className="t-panel" style={{ padding: 0, display: 'flex', flexDirection: 'column' }}>
                    <div style={{ padding: '18px', flex: 1 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 14 }}>
                        <div>
                          <h3 style={{ fontFamily: 'var(--font-sans)', fontSize: 17, margin: 0 }}>{s.name || s.id}</h3>
                          <p style={{ margin: '2px 0 0', fontSize: 13, color: 'var(--text-faint)' }}>
                            {s.type || s.template || 'visual'}{s.updated_at ? ` · v${new Date(s.updated_at).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata' })}` : ''}
                          </p>
                        </div>
                        <span
                          className={`t-badge ${meta.variant === 'red' ? 't-badge-red' : meta.variant === 'amber' ? 't-badge-amber' : meta.variant === 'cyan' ? 't-badge-cyan' : meta.variant === 'yellow' ? 't-badge-amber' : 't-badge-green'}`}
                          style={{ fontSize: 11, padding: '2px 8px' }}
                          title={meta.hint}
                        >
                          {meta.label}
                        </span>
                      </div>
                      {s.deployment && s.deployment.symbol && (
                        <p style={{ margin: 0, fontSize: 13, color: 'var(--text-faint)' }}>
                          {s.deployment.symbol} · {s.deployment.mode || 'paper'}
                          {s.deployment.broker ? ` · ${s.deployment.broker}` : ''}
                        </p>
                      )}
                    </div>
                    <div style={{ borderTop: '1px solid color-mix(in srgb, var(--violet) 6%, transparent)', padding: '10px 18px', display: 'flex', gap: 6, justifyContent: 'flex-end', flexWrap: 'wrap' }}>
                      {st === 'DRAFT' && (
                        <button className="t-btn t-btn-sm" disabled={busy} style={{ fontSize: 13 }} onClick={() => runAction(s.id, () => api.builder.validate(s.id), 'Validate')}>
                          Validate
                        </button>
                      )}
                      {st === 'VALIDATED' && (
                        <button className="t-btn t-btn-sm" disabled={busy} style={{ fontSize: 13 }} onClick={() => runAction(s.id, () => api.builder.ready(s.id), 'Mark ready')}>
                          Mark Ready
                        </button>
                      )}
                      {!['LIVE', 'PAPER', 'ARCHIVED', 'STOPPED'].includes(st) && (
                        <button className="t-btn t-btn-sm" disabled={busy} style={{ fontSize: 13 }} onClick={() => setDeployTarget(s)}>
                          Deploy
                        </button>
                      )}
                      {isRunning ? (
                        <button className="t-btn t-btn-sm t-btn-danger" disabled={busy} style={{ fontSize: 13 }} onClick={() => runAction(s.id, () => api.builder.stop(s.id), 'Stop')}>
                          Stop
                        </button>
                      ) : (
                        ['READY', 'PAPER', 'LIVE', 'STOPPED', 'VALIDATED'].includes(st) && (
                          <button className="t-btn t-btn-sm" disabled={busy} style={{ fontSize: 13 }} onClick={() => runAction(s.id, () => api.builder.start(s.id, s.deployment?.symbol || 'NIFTY', '15m', 'paper'), 'Start paper')}>
                            Start Paper
                          </button>
                        )
                      )}
                      {st !== 'ARCHIVED' && (
                        <button className="t-btn t-btn-sm" disabled={busy} style={{ fontSize: 13 }} onClick={() => runAction(s.id, () => api.builder.archive(s.id), 'Archive')}>
                          Archive
                        </button>
                      )}
                      <Link href={`/strategies/builder?id=${s.id}`} className="t-btn t-btn-sm" style={{ fontSize: 13 }}>Open</Link>
                    </div>
                  </div>
                )
              })}
            </div>
          )}

          {strategies.length > 0 && (
            <>
              <h2 style={{ fontFamily: 'var(--font-sans)', fontSize: 16, margin: '0 0 10px', color: 'var(--text-faint)' }}>
                Legacy Strategies ({strategies.length})
              </h2>
              <div className="t-grid-auto" style={{ marginBottom: 28 }}>
                {strategies.map((s) => {
                  return (
                    <div key={s.id} className="t-panel" style={{ padding: 0, display: 'flex', flexDirection: 'column' }}>
                      <div style={{ padding: '18px', flex: 1 }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 14 }}>
                          <div>
                            <h3 style={{ fontFamily: 'var(--font-sans)', fontSize: 17, margin: 0 }}>{s.name}</h3>
                            <p style={{ margin: '2px 0 0', fontSize: 13, color: 'var(--text-faint)' }}>{s.type}</p>
                          </div>
                          <span className={`t-badge ${s.is_active ? 't-badge-green' : 't-badge-violet'}`} style={{ fontSize: 11, padding: '2px 8px' }}>
                            {s.is_active ? 'Active' : 'Inactive'}
                          </span>
                        </div>
                        <p style={{ margin: 0, fontSize: 13, color: 'var(--text-faint)' }}>
                          Created {new Date(s.created_at).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata' })}
                        </p>
                      </div>
                      <div style={{ borderTop: '1px solid color-mix(in srgb, var(--violet) 6%, transparent)', padding: '10px 18px', display: 'flex', gap: 6, justifyContent: 'flex-end' }}>
                        <button className="t-btn t-btn-sm" onClick={() => handleToggle(s)} style={{ fontSize: 13 }}>
                          {s.is_active ? 'Pause' : 'Start'}
                        </button>
                        <button className="t-btn t-btn-sm t-btn-danger" onClick={() => handleDelete(s.id)} style={{ fontSize: 13 }}>
                          Delete
                        </button>
                        <Link href={`/backtest?strategy=${s.type}`} className="t-btn t-btn-sm" style={{ fontSize: 13 }}>Backtest</Link>
                      </div>
                    </div>
                  )
                })}
              </div>
            </>
          )}

          <div className="t-panel" style={{ padding: '20px' }}>
            <div className="t-panel-header" style={{ marginBottom: 12 }}>
              <h3 className="t-panel-title" style={{ fontSize: 18 }}>Built-in Strategy Types</h3>
            </div>
            <div className="t-grid-2">
              <div>
                <p style={{ margin: '0 0 4px', fontSize: 16, fontWeight: 600 }}>Trend Rider</p>
                <p style={{ margin: 0, fontSize: 13, color: 'var(--text-faint)' }}>EMA crossover (9/21) trend following with momentum confirmation.</p>
              </div>
              <div>
                <p style={{ margin: '0 0 4px', fontSize: 16, fontWeight: 600 }}>ORB Pro</p>
                <p style={{ margin: 0, fontSize: 13, color: 'var(--text-faint)' }}>Opening Range Breakout with volume confirmation for high-volatility openings.</p>
              </div>
              <div>
                <p style={{ margin: '0 0 4px', fontSize: 16, fontWeight: 600 }}>SMC Sniper</p>
                <p style={{ margin: 0, fontSize: 13, color: 'var(--text-faint)' }}>Smart Money Concepts: order blocks, FVG, and liquidity sweep detection.</p>
              </div>
              <div>
                <p style={{ margin: '0 0 4px', fontSize: 16, fontWeight: 600 }}>Expiry Hunter</p>
                <p style={{ margin: 0, fontSize: 13, color: 'var(--text-faint)' }}>Options theta decay capture with IV rank analysis for weekly expiry.</p>
              </div>
              <div>
                <p style={{ margin: '0 0 4px', fontSize: 16, fontWeight: 600 }}>RSI Mean Reversion</p>
                <p style={{ margin: 0, fontSize: 13, color: 'var(--text-faint)' }}>Buys when RSI exits oversold (&lt;30), sells when RSI exits overbought (&gt;70).</p>
              </div>
              <div>
                <p style={{ margin: '0 0 4px', fontSize: 16, fontWeight: 600 }}>Bollinger Bandit</p>
                <p style={{ margin: 0, fontSize: 13, color: 'var(--text-faint)' }}>Mean reversion on Bollinger Band touches. Fades moves to outer bands.</p>
              </div>
              <div>
                <p style={{ margin: '0 0 4px', fontSize: 16, fontWeight: 600 }}>MACD Crossover</p>
                <p style={{ margin: 0, fontSize: 13, color: 'var(--text-faint)' }}>MACD line / signal line crossovers. Standard 12/26/9 parameters.</p>
              </div>
              <div>
                <p style={{ margin: '0 0 4px', fontSize: 16, fontWeight: 600 }}>VWAP Band</p>
                <p style={{ margin: 0, fontSize: 13, color: 'var(--text-faint)' }}>Mean reversion around VWAP with deviation band triggers. Tick-based execution.</p>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  )
}