'use client'

import { useEffect, useState, useRef } from 'react'
import { useAuth } from '@/lib/auth-context'
import { useTheme } from '@/lib/use-theme'
import { api } from '@/lib/api'
import { Dialog } from '@/components/ui/dialog'

interface BrokerCred {
  broker: string
  is_active: boolean
  created_at: string
}

interface AssignedStrategy {
  strategy_key: string
  name: string
  description: string
  required_tier: string
}

interface TelegramStatus {
  configured: boolean
  linked: boolean
  chat_id_masked?: string
  username?: string
  linked_at?: string
}

const TIER_COLORS: Record<string, string> = {
  free: 't-badge-sub',
  starter: 't-badge-cyan',
  pro: 't-badge-violet',
  enterprise: 't-badge-amber',
}

const TIER_LIMITS: Record<string, string> = {
  free: '1 active strategy, basic market data',
  starter: '3 active strategies, delayed data',
  pro: '10 active strategies, real-time data, backtesting',
  enterprise: 'Unlimited strategies, real-time data, priority support',
}

export default function SettingsPage() {
  const { user, tier } = useAuth()
  const { theme, toggleTheme } = useTheme()
  const [creds, setCreds] = useState<BrokerCred[]>([])
  const [strategies, setStrategies] = useState<AssignedStrategy[]>([])
  // Strategies running right now, paper or live. The assigned list above is what the plan
  // includes, so its length is not how many are active.
  const [runningCount, setRunningCount] = useState(0)
  const [loading, setLoading] = useState(true)
  const [showPwModal, setShowPwModal] = useState(false)
  const [tgStatus, setTgStatus] = useState<TelegramStatus | null>(null)
  const [tgBusy, setTgBusy] = useState(false)
  const [tgMsg, setTgMsg] = useState('')
  const [currentPw, setCurrentPw] = useState('')
  const [newPw, setNewPw] = useState('')
  const [confirmPw, setConfirmPw] = useState('')
  const [pwMsg, setPwMsg] = useState('')
  const [pwMsgType, setPwMsgType] = useState<'success' | 'error'>('success')
  const [pwSaving, setPwSaving] = useState(false)
  const [loadError, setLoadError] = useState('')
  const mountedRef = useRef(true)

  useEffect(() => {
    mountedRef.current = true
    const errs: string[] = []
    Promise.all([
      api.brokers.credentials().catch(() => { errs.push('brokers'); return { credentials: [] } }),
      api.strategies.assigned().catch(() => { errs.push('strategies'); return { strategies: [] } }),
    ]).then(([c, s]) => {
      if (!mountedRef.current) return
      setCreds((c as { credentials: BrokerCred[] }).credentials || [])
      setStrategies((s as { strategies: AssignedStrategy[] }).strategies || [])
      if (errs.length > 0) setLoadError(`Could not load: ${errs.join(', ')}`)
    }).finally(() => { if (mountedRef.current) setLoading(false) })
    api.builder.dashboard().then((d) => {
      const entries = (d as { running?: { status?: string }[] }).running || []
      if (mountedRef.current) setRunningCount(entries.filter((r) => r.status === 'running').length)
    }).catch(() => {})
    api.notifications.telegramStatus().then((s) => {
      if (mountedRef.current) setTgStatus(s)
    }).catch(() => {})
    return () => { mountedRef.current = false }
  }, [])

  const connectedCount = creds.filter(c => c.is_active).length
  const totalBrokers = creds.length

  const handleTelegramConnect = async () => {
    setTgMsg('')
    setTgBusy(true)
    try {
      const { url } = await api.notifications.telegramLink()
      window.open(url, '_blank', 'noopener')
      // poll until the user completes /start in Telegram (up to ~100s)
      for (let i = 0; i < 33; i++) {
        await new Promise(r => setTimeout(r, 3000))
        const s = await api.notifications.telegramStatus().catch(() => null)
        if (!s) continue
        setTgStatus(s)
        if (s.linked) {
          setTgMsg('Telegram connected! Order and risk alerts will arrive in your chat.')
          break
        }
      }
      if (tgStatus && !tgStatus.linked) setTgMsg('Not linked yet — click Connect again to get a fresh link.')
    } catch (e: any) {
      setTgMsg(e?.message || 'Could not start Telegram linking')
    } finally {
      setTgBusy(false)
    }
  }

  const handleTelegramUnlink = async () => {
    setTgBusy(true)
    try {
      await api.notifications.telegramUnlink()
      setTgStatus((s) => (s ? { ...s, linked: false, chat_id_masked: undefined, username: undefined } : s))
      setTgMsg('Telegram disconnected.')
    } catch (e: any) {
      setTgMsg(e?.message || 'Failed to disconnect')
    } finally {
      setTgBusy(false)
    }
  }

  const handleChangePassword = async () => {
    setPwMsg('')
    if (!currentPw) { setPwMsg('Current password is required'); setPwMsgType('error'); return }
    // 8, not 6: this matches the signup policy the server enforces (length, upper, lower,
// digit, symbol). At 6 this form advertised a password the API rejects, and worse, one that
// let a compliant account be downgraded to something weaker than signup would ever allow.
    if (newPw.length < 8) { setPwMsg('New password must be at least 8 characters'); setPwMsgType('error'); return }
    if (newPw !== confirmPw) { setPwMsg('Passwords do not match'); setPwMsgType('error'); return }
    setPwSaving(true)
    try {
      const res = await api.auth.changePassword({ current_password: currentPw, new_password: newPw })
      setPwMsg((res as { message: string }).message || 'Password changed successfully')
      setPwMsgType('success')
      setCurrentPw('')
      setNewPw('')
      setConfirmPw('')
      setTimeout(() => setShowPwModal(false), 1500)
    } catch (e: any) {
      setPwMsg(e?.message || 'Failed to change password')
      setPwMsgType('error')
    } finally {
      setPwSaving(false)
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, maxWidth: 640 }}>
      <div className="t-page-header">
        <div>
          <h1 className="t-page-title">Settings</h1>
          <p className="t-page-subtitle">Account &amp; profile management</p>
        </div>
      </div>

      {loadError && (
        <div style={{
          padding: '10px 14px', borderRadius: 8, fontSize: 14,
          background: 'var(--red-dim)', border: '1px solid var(--red-dim)',
          color: 'var(--text-red)',
        }}>
          {loadError}
        </div>
      )}

      {/* Profile */}
      <div className="t-panel" style={{ padding: 0 }}>
        <div className="t-panel-header">
          <h3 className="t-panel-title">Profile</h3>
        </div>
        <div className="t-panel-body">
          <div style={{ display: 'flex', gap: 16, alignItems: 'center', marginBottom: 16 }}>
            <div style={{
              width: 48, height: 48, borderRadius: '50%',
              background: 'var(--gradient-primary)',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              fontSize: 22, fontWeight: 700, color: 'var(--text-inverse)',
              flexShrink: 0,
            }}>
              {user?.full_name?.[0] || user?.email?.[0] || 'U'}
            </div>
            <div>
              <div style={{ fontSize: 19, fontWeight: 700 }}>{user?.full_name || 'User'}</div>
              <div className="t-faint" style={{ fontSize: 14 }}>{user?.email}</div>
              {user?.id && <div className="t-faint" style={{ fontSize: 12, fontFamily: 'var(--font-mono)', marginTop: 2 }}>ID: {user.id}</div>}
            </div>
          </div>

          <div className="t-row" style={{ gap: 12 }}>
            <div style={{ flex: 1 }}>
              <span className="t-faint" style={{ fontSize: 12 }}>Full Name</span>
              <div style={{ fontSize: 16, fontWeight: 600 }}>{user?.full_name || 'Not set'}</div>
            </div>
            <div style={{ flex: 1 }}>
              <span className="t-faint" style={{ fontSize: 12 }}>Email</span>
              <div style={{ fontSize: 16, fontWeight: 600 }}>{user?.email}</div>
            </div>
          </div>
        </div>
      </div>

      {/* Subscription */}
      <div className="t-panel" style={{ padding: 0 }}>
        <div className="t-panel-header">
          <h3 className="t-panel-title">Subscription</h3>
          <span className={`t-badge ${TIER_COLORS[tier] || 't-badge-sub'}`} style={{ textTransform: 'capitalize' }}>
            {tier}
          </span>
        </div>
        <div className="t-panel-body">
          <p className="t-faint" style={{ margin: '0 0 12px', fontSize: 14 }}>{TIER_LIMITS[tier] || 'Custom plan'}</p>
          <div className="t-row" style={{ gap: 16 }}>
            <div style={{ flex: 1, textAlign: 'center', padding: '8px', background: 'var(--panel-2)', borderRadius: 6 }}>
              <div style={{ fontSize: 24, fontWeight: 700 }}>{runningCount}</div>
              <div className="t-faint" style={{ fontSize: 12 }}>Running Strategies</div>
            </div>
            <div style={{ flex: 1, textAlign: 'center', padding: '8px', background: 'var(--panel-2)', borderRadius: 6 }}>
              <div style={{ fontSize: 24, fontWeight: 700 }}>{connectedCount}/{totalBrokers}</div>
              <div className="t-faint" style={{ fontSize: 12 }}>Brokers Connected</div>
            </div>
            <div style={{ flex: 1, textAlign: 'center', padding: '8px', background: 'var(--panel-2)', borderRadius: 6 }}>
              <div style={{ fontSize: 24, fontWeight: 700 }}>{user?.is_admin ? 'Yes' : 'No'}</div>
              <div className="t-faint" style={{ fontSize: 12 }}>Admin Access</div>
            </div>
          </div>
          {tier !== 'enterprise' && (
            <div style={{ marginTop: 12 }}>
              <a href="/pricing" className="t-btn t-btn-sm t-btn-primary" style={{ textDecoration: 'none' }}>
                Upgrade Plan
              </a>
            </div>
          )}
        </div>
      </div>

      {/* Connected Brokers */}
      <div className="t-panel" style={{ padding: 0 }}>
        <div className="t-panel-header">
          <h3 className="t-panel-title">Connected Brokers</h3>
          <a href="/brokers" className="t-btn t-btn-xs t-btn-ghost">Manage</a>
        </div>
        <div className="t-panel-body">
          {loading ? (
            <span className="t-faint">Loading...</span>
          ) : creds.length === 0 ? (
            <p className="t-faint" style={{ margin: 0, fontSize: 14 }}>No brokers connected. <a href="/brokers">Connect one now</a>.</p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {creds.map(c => (
                <div key={c.broker} style={{
                  display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                  padding: '6px 10px', background: 'var(--panel-2)', borderRadius: 6,
                }}>
                  <span style={{ fontWeight: 600, fontSize: 14, textTransform: 'capitalize' }}>{c.broker}</span>
                  <span className={`t-badge ${c.is_active ? 't-badge-green' : 't-badge-sub'}`}>
                    {c.is_active ? 'Active' : 'Inactive'}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Strategies included in the plan */}
      {strategies.length > 0 && (
        <div className="t-panel" style={{ padding: 0 }}>
          <div className="t-panel-header">
            <h3 className="t-panel-title">Strategies in Your Plan</h3>
            <a href="/strategies" className="t-btn t-btn-xs t-btn-ghost">View All</a>
          </div>
          <div className="t-panel-body">
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {strategies.map(s => (
                <div key={s.strategy_key} style={{
                  display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                  padding: '8px 10px', background: 'var(--panel-2)', borderRadius: 6,
                }}>
                  <div>
                    <span style={{ fontWeight: 600, fontSize: 14 }}>{s.name}</span>
                    <p className="t-faint" style={{ margin: '2px 0 0', fontSize: 12 }}>{s.description}</p>
                  </div>
                  <span className={`t-badge ${TIER_COLORS[s.required_tier] || 't-badge-sub'}`} style={{ textTransform: 'capitalize' }}>
                    {s.required_tier}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Preferences */}
      <div className="t-panel" style={{ padding: 0 }}>
        <div className="t-panel-header">
          <h3 className="t-panel-title">Preferences</h3>
        </div>
        <div className="t-panel-body">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <span style={{ fontSize: 14, fontWeight: 600 }}>Theme</span>
              <p className="t-faint" style={{ margin: '2px 0 0', fontSize: 13 }}>Current: {theme === 'dark' ? 'Dark' : 'Light'} mode</p>
            </div>
            <button className="t-btn t-btn-sm" onClick={toggleTheme}>
              Switch to {theme === 'dark' ? 'Light' : 'Dark'}
            </button>
          </div>
        </div>
      </div>

      {/* Account Security */}
      <div className="t-panel" style={{ padding: 0 }}>
        <div className="t-panel-header">
          <h3 className="t-panel-title">Account Security</h3>
        </div>
        <div className="t-panel-body">
          <p className="t-faint" style={{ margin: '0 0 12px', fontSize: 14 }}>
            Manage your account security settings.
          </p>
          <div className="t-row" style={{ gap: 8 }}>
            <button className="t-btn t-btn-sm t-btn-primary" onClick={() => setShowPwModal(true)}>
              Change Password
            </button>
          </div>
        </div>
      </div>

      {/* Telegram Alerts */}
      <div className="t-panel" style={{ padding: 0 }}>
        <div className="t-panel-header">
          <h3 className="t-panel-title">Telegram Alerts</h3>
          {tgStatus?.linked && (
            <span style={{
              fontSize: 12, fontWeight: 700, padding: '2px 8px', borderRadius: 999,
              background: 'color-mix(in srgb, var(--green) 12%, transparent)', color: 'var(--green)',
            }}>CONNECTED</span>
          )}
        </div>
        <div className="t-panel-body">
          <p className="t-faint" style={{ margin: '0 0 12px', fontSize: 14 }}>
            Get instant order fills, rejections, strategy events and risk alerts in your Telegram.
          </p>
          {tgStatus && !tgStatus.configured ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span style={{ fontSize: 13, color: 'var(--text-faint)' }}>Telegram alerts are being set up — check back soon.</span>
            </div>
          ) : (
            <div className="t-row" style={{ gap: 8, alignItems: 'center' }}>
              {tgStatus?.linked ? (
                <>
                  <span style={{ fontSize: 14 }}>Chat {tgStatus.chat_id_masked}{tgStatus.username ? ` (@${tgStatus.username})` : ''}</span>
                  <button className="t-btn t-btn-sm" onClick={handleTelegramUnlink} disabled={tgBusy}>
                    Disconnect
                  </button>
                </>
              ) : (
                <button className="t-btn t-btn-sm t-btn-primary" onClick={handleTelegramConnect} disabled={tgBusy}>
                  {tgBusy ? 'Waiting for /start…' : 'Connect Telegram'}
                </button>
              )}
            </div>
          )}
          {!tgStatus?.linked && tgBusy && (
            <p className="t-faint" style={{ margin: '8px 0 0', fontSize: 13 }}>
              A Telegram window opened — press <b>START</b> in the bot to finish linking. This page updates automatically.
            </p>
          )}
          {tgMsg && (
            <p style={{ margin: '8px 0 0', fontSize: 13, color: tgStatus?.linked ? 'var(--green)' : 'var(--text-sub)' }}>{tgMsg}</p>
          )}
        </div>
      </div>

      {/* Password Change Modal */}
      {showPwModal && (
        <Dialog onClose={() => setShowPwModal(false)} maxWidth={400} title={<div className="t-modal-title">Change Password</div>}>
            <div style={{ marginBottom: 12 }}>
              <label className="t-label">Current Password</label>
              <input className="t-input" type="password" value={currentPw} onChange={e => setCurrentPw(e.target.value)} />
            </div>
            <div style={{ marginBottom: 12 }}>
              <label className="t-label">New Password</label>
              <input className="t-input" type="password" value={newPw} onChange={e => setNewPw(e.target.value)} placeholder="Min. 8 characters" />
            </div>
            <div style={{ marginBottom: 16 }}>
              <label className="t-label">Confirm New Password</label>
              <input className="t-input" type="password" value={confirmPw} onChange={e => setConfirmPw(e.target.value)} />
            </div>
            {pwMsg && (
              <div style={{
                padding: '8px 12px', borderRadius: 6, marginBottom: 12, fontSize: 14,
                background: pwMsgType === 'error' ? 'color-mix(in srgb, var(--red) 10%, transparent)' : 'color-mix(in srgb, var(--green) 10%, transparent)',
                border: `1px solid ${pwMsgType === 'error' ? 'color-mix(in srgb, var(--red) 20%, transparent)' : 'color-mix(in srgb, var(--green) 20%, transparent)'}`,
                color: pwMsgType === 'error' ? 'var(--red)' : 'var(--green)',
              }}>
                {pwMsg}
              </div>
            )}
            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
              <button className="t-btn t-btn-ghost" onClick={() => { setShowPwModal(false); setPwMsg(''); setCurrentPw(''); setNewPw(''); setConfirmPw('') }}>Cancel</button>
              <button className="t-btn t-btn-primary" onClick={handleChangePassword} disabled={pwSaving}>
                {pwSaving ? 'Saving...' : 'Change Password'}
              </button>
            </div>
        </Dialog>
      )}
    </div>
  )
}
