'use client'

import { useEffect, useRef, useState, useCallback } from 'react'
import { Dialog } from '@/components/ui/dialog'
import { api, credRole, friendlyApiError, type BrokerMeta, type BrokerCred, type BrokerFieldMeta, type CredentialRole } from "@/lib/api";
import { BrokerLogo } from '@/components/broker-logos'

/**
 * Whether the backend has an execution adapter registered for this broker.
 *
 * This used to be a hardcoded list of eighteen broker keys, under the heading "Coming Soon —
 * registered but not yet available for live trading". All eighteen resolve to real adapters through
 * `brokers.get_broker()` — `binance -> BinanceAdapter`, `groww -> GrowwAdapter`, `hdfc ->
 * HDFCSecuritiesAdapter` and so on — and `POST /brokers/credentials` applies no allowlist. The list
 * was added in a "design: redesign full frontend" commit on Sep 22; the adapters and their
 * `register_broker()` calls had landed on Sep 17. The claim was wrong the day it was written.
 *
 * The answer now comes from `execution_adapter_available` on the broker's own metadata, which the
 * SDK registry derives from the adapter class it holds. A hardcoded list in the frontend can only
 * ever be a snapshot of the backend taken at some past moment, and this one was already a snapshot
 * of something untrue.
 *
 * Absent means available: the credentials endpoint accepts any broker, so an older API that omits
 * the field must not be read as a reason to hide working brokers.
 */
function hasExecutionAdapter(meta: BrokerMeta | undefined): boolean {
  return meta?.execution_adapter_available !== false
}

/**
 * Whether this broker's authentication has been verified against its LIVE API.
 *
 * Distinct from `hasExecutionAdapter`, which only says an adapter class exists. Having
 * an adapter does not mean the auth path works: on production, Dhan and Upstox both had
 * working adapters and both failed authentication, because the broker rejected the
 * token (Dhan: `DH-901 "Client ID or user generated access token is invalid or expired"`).
 * Offering a Connect button there costs the user a guaranteed failed round-trip.
 *
 * `undefined` means the backend did not report the field — an older API, or a broker
 * added since. That is treated as verified so a working broker is never hidden by
 * omission; only an explicit `false` withholds the button.
 */
function isAuthVerified(meta: BrokerMeta | undefined): boolean {
  return (meta as { auth_verified?: boolean } | undefined)?.auth_verified !== false
}

/** Brokers outside Indian equities and F&O, listed in their own group. Grouping only:
 *  which brokers are available still comes from the server's metadata. */
const GLOBAL_BROKERS: readonly string[] = ['alpaca', 'binance', 'bybit', 'delta', 'interactive_brokers', 'mt5', 'oanda', 'okx']

/** Brokers whose login token lasts one trading day and needs a morning re-auth. */
const DAILY_LOGIN_BROKERS: readonly string[] = ['fyers', 'zerodha', 'upstox', 'angelone']

export default function BrokersPage() {
  const [credentials, setCredentials] = useState<BrokerCred[]>([])
  const [metadataMap, setMetadataMap] = useState<Record<string, BrokerMeta>>({})
  const [loading, setLoading] = useState(true)
  const [showForm, setShowForm] = useState(false)
  const [formBroker, setFormBroker] = useState('')
  const [saving, setSaving] = useState(false)
  const [msg, setMsg] = useState<{ text: string; type: 'success' | 'error' } | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [search, setSearch] = useState('')

  const form = useRef<{
    broker: string
    role: CredentialRole
    api_key: string
    secret_key: string
    client_id: string
    client_code: string
    totp_secret: string
  }>({
    broker: '',
    // Execution by default. That is what every pre-split connect meant, and it is the
    // right default for someone adding their first broker: they want it to trade.
    role: 'execution',
    api_key: '',
    secret_key: '',
    client_id: '',
    client_code: '',
    totp_secret: '',
  }).current

  const msgTimer = useRef<ReturnType<typeof setTimeout>>()

  const showMsg = (text: string, type: 'success' | 'error' = 'success') => {
    setMsg({ text, type })
    if (msgTimer.current) clearTimeout(msgTimer.current)
    msgTimer.current = setTimeout(() => setMsg(null), 10000)
  }

  const displayName = useCallback((broker: string) => {
    return metadataMap[broker]?.display_name || broker.charAt(0).toUpperCase() + broker.slice(1)
  }, [metadataMap])

  const load = useCallback(async () => {
    try {
      const [credData, metaData] = await Promise.all([
        api.brokers.credentials(),
        api.brokers.metadata(),
      ])
      setCredentials((credData as { credentials: BrokerCred[] }).credentials || [])
      const metaArr = (metaData as { brokers: BrokerMeta[] }).brokers || []
      const mm: Record<string, BrokerMeta> = {}
      metaArr.forEach(m => { mm[m.broker] = m })
      setMetadataMap(mm)
      setLoadError(null)
    } catch (e) {
      setLoadError(friendlyApiError(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const authCode = params.get('auth_code')
    const authSuccess = params.get('auth_success')
    const authError = params.get('auth_error')
    let cancelled = false

    if (authCode) {
      api.brokers.fyersExchangeCode(authCode).then(() => {
        if (cancelled) return
        showMsg('Fyers authenticated successfully!')
        load()
      }).catch(() => {
        if (cancelled) return
        showMsg('Failed to exchange Fyers auth code.', 'error')
      })
    } else if (authSuccess) {
      showMsg('Broker authenticated successfully!')
      load()
    } else if (authError) {
      showMsg(decodeURIComponent(authError), 'error')
    }

    if (authCode || authSuccess || authError) {
      const url = new URL(window.location.href)
      url.searchParams.delete('auth_code')
      url.searchParams.delete('state')
      url.searchParams.delete('auth_success')
      url.searchParams.delete('auth_error')
      window.history.replaceState({}, '', url.toString())
    }
    return () => { cancelled = true }
  }, [load])

  const openForm = (broker: string) => {
    form.broker = broker
    form.api_key = ''
    form.secret_key = ''
    form.client_id = ''
    form.client_code = ''
    form.totp_secret = ''
    setFormBroker(broker)
    setShowForm(true)
  }

  const closeForm = () => {
    setShowForm(false)
    setFormBroker('')
    form.role = 'execution'
  }

  const handleSave = async () => {
    if (saving) return
    // The form writes the primary identifier into whichever of `api_key`, `client_id` or
    // `client_code` the broker's metadata declares — see the field renderer below, which binds on
    // `field.key`. Validating `api_key` alone therefore rejected every broker that does not declare
    // one: measured against `brokers/registry.py`, that is 19 of 27, and it included all four OAuth
    // brokers (fyers, zerodha, dhan, upstox) plus every `client_code` broker. The dialog opened,
    // the fields filled, and pressing Connect silently returned "API key + secret are required"
    // without ever issuing a request. Only angelone, binance, bybit, okx, delta and alpaca worked.
    //
    // The backend already accepts any of the three (`req.api_key or req.client_id or
    // req.client_code or ""` in routes/v1_brokers.py), so this check was the only thing in the way.
    const primary = (form.api_key || form.client_id || form.client_code).trim()
    const declaresSecret = (metadataMap[form.broker]?.fields ?? [])
      .some((f: BrokerFieldMeta) => f.key === 'secret_key')
    if (!form.broker || !primary || (declaresSecret && !form.secret_key.trim())) {
      showMsg(
        declaresSecret ? 'API key + secret are required' : 'API key is required',
        'error',
      )
      return
    }
    setSaving(true)
    try {
      const additional_params: Record<string, string> = {}
      if (form.totp_secret) additional_params.totp_secret = form.totp_secret

      const payload: Parameters<typeof api.brokers.saveCredentials>[0] = {
        broker: form.broker,
        // Which of the two jobs this credential does. Without it a market-data connect
        // would land on the execution row and quietly replace it.
        role: form.role,
        // `undefined` rather than "": the backend picks the first non-empty of
        // api_key / client_id / client_code, and an empty string is falsy there, so this works
        // either way — but an explicit undefined states the intent and keeps the three cases
        // distinguishable.
        api_key: form.api_key.trim() || undefined,
        secret_key: form.secret_key,
        client_id: form.client_id || undefined,
        client_code: form.client_code || undefined,
        additional_params: Object.keys(additional_params).length ? additional_params : undefined,
      }
      await api.brokers.saveCredentials(payload)

      const meta = metadataMap[form.broker]
      if (meta?.oauth_available) {
        const { auth_url } = await api.brokers.authUrl(form.broker) as { auth_url: string }
        if (auth_url) {
          showMsg(`${displayName(form.broker)} saved! OAuth link opened.`)
          window.open(auth_url, '_blank')
        } else {
          showMsg(`${displayName(form.broker)} connected!`)
        }
      } else {
        showMsg(`${displayName(form.broker)} credentials saved!`)
      }
      load()
      closeForm()
    } catch (e: any) {
      showMsg(friendlyApiError(e), 'error')
    } finally {
      setSaving(false)
    }
  }

  const handleReAuth = async (broker: string) => {
    try {
      const { auth_url } = await api.brokers.reAuth(broker) as { auth_url?: string }
      if (auth_url) {
        window.open(auth_url, '_blank')
        showMsg(`${displayName(broker)} re-auth link opened.`)
      } else {
        showMsg(`Re-auth initiated for ${displayName(broker)}`, 'success')
      }
    } catch (e: any) {
      showMsg(e?.message || 'Re-auth failed', 'error')
    }
  }

  // Role-aware, because the page now lists one row per credential and a tenant can hold
  // the same broker for both jobs. Without the role this deleted the *execution* row
  // whatever card was clicked, so the market-data card survived the delete and reappeared
  // on the next load — which reads to the user as a failed disconnect.
  const handleDelete = async (broker: string, role: CredentialRole = 'execution') => {
    try {
      await api.brokers.deleteCredentials(broker, role)
      showMsg(`${displayName(broker)} ${role === 'market_data' ? 'market data' : ''} disconnected`.replace(/  /g, ' '))
      load()
    } catch {
      showMsg('Failed to disconnect', 'error')
    }
  }

  const connectedBrokers = credentials.filter(c => c.is_active)
  const availableBrokers = Object.keys(metadataMap).filter(
    b => !connectedBrokers.some(c => c.broker === b) && hasExecutionAdapter(metadataMap[b])
      && isAuthVerified(metadataMap[b])
  )

  const stats = {
    connected: connectedBrokers.length,
    available: availableBrokers.length,
    activeTokens: credentials.filter(c => c.token_expires_at && new Date(c.token_expires_at).getTime() > Date.now()).length,
  }

  // A connected login whose daily token has run out: prices fall back and the user
  // needs one tap to fix it, so it leads the page instead of hiding in a card badge.
  const expiredLogins = connectedBrokers.filter(
    c => !c.token_expires_at || new Date(c.token_expires_at).getTime() <= Date.now(),
  )

  const q = search.trim().toLowerCase()
  const matching = availableBrokers.filter(b => !q || displayName(b).toLowerCase().includes(q) || b.includes(q))
  const indianBrokers = matching.filter(b => !GLOBAL_BROKERS.includes(b))
  const globalBrokers = matching.filter(b => GLOBAL_BROKERS.includes(b))

  const tokenBadge = (c: BrokerCred) => {
    if (!c.token_expires_at) return null
    const expiry = new Date(c.token_expires_at)
    const hoursLeft = (expiry.getTime() - Date.now()) / 3600000
    let cls = 't-badge-green'
    let label = `Valid until ${expiry.toLocaleString('en-IN', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' })}`
    if (hoursLeft <= 0) {
      cls = 't-badge-red'
      label = 'Expired — re-auth required'
    } else if (hoursLeft <= 24) {
      cls = 't-badge-amber'
      label = `Expires in ${hoursLeft < 1 ? Math.round(hoursLeft * 60) + 'm' : Math.round(hoursLeft) + 'h'}`
    }
    return (
      <span className={`t-badge ${cls}`} style={{ fontSize: 11, padding: '2px 8px', marginTop: 2 }}>
        {label}
      </span>
    )
  }

  return (
    <div>
      {loadError && (
        <div className="t-panel" style={{ marginBottom: 12, padding: '10px 14px', borderColor: 'var(--red)' }}>
          <span className="t-error">{loadError}</span>{' '}
          <button className="t-btn t-btn-xs" onClick={load}>Retry</button>
        </div>
      )}

      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 16, marginBottom: 16, flexWrap: 'wrap' }}>
        <div>
          <h1 style={{ fontFamily: 'var(--font-display)', fontSize: 26, fontWeight: 700, margin: 0, color: 'var(--text)', letterSpacing: '-0.02em' }}>
            Brokers
          </h1>
          <p className="t-faint" style={{ margin: '4px 0 0', fontSize: 14 }}>
            Connect a broker for live market prices. All orders run in paper mode for now.
          </p>
          {!loading && (
            <p className="t-faint" style={{ margin: '2px 0 0', fontSize: 13 }}>
              <span style={{ color: 'var(--text)', fontWeight: 600 }}>{stats.connected} connected</span>
              {' · '}{stats.available} available
            </p>
          )}
        </div>
        <button
          className="t-btn t-btn-primary"
          onClick={() => availableBrokers.length > 0 ? openForm(availableBrokers[0]) : null}
          disabled={availableBrokers.length === 0}
          style={{ height: 34, padding: '0 16px', fontSize: 14 }}
        >
          + Connect Broker
        </button>
      </div>

      {loading && (
        <div className="t-panel" style={{ padding: 18, marginBottom: 20 }}>
          <span className="t-faint" style={{ fontSize: 14 }}>Loading your brokers…</span>
        </div>
      )}

      {!loading && expiredLogins.map(c => (
        <div key={`exp-${c.id}`} className="t-panel" style={{ padding: '12px 16px', marginBottom: 12, borderColor: 'var(--red)', display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <BrokerLogo broker={c.broker} size={28} />
          <div style={{ flex: 1, minWidth: 180 }}>
            <div style={{ fontWeight: 700, fontSize: 15 }}>{displayName(c.broker)} login has expired</div>
            <div className="t-faint" style={{ fontSize: 13 }}>Live prices are paused until you log in again.</div>
          </div>
          <button className="t-btn t-btn-primary t-btn-sm" onClick={() => handleReAuth(c.broker)}>Re-auth now</button>
        </div>
      ))}

      {/* Stats row */}
      {!loading && <div className="t-grid-3" style={{ marginBottom: 20 }}>
        <div className="t-panel" style={{ padding: '14px 16px', display: 'flex', alignItems: 'center', gap: 12 }}>
          <div style={{ width: 36, height: 36, borderRadius: 8, background: 'var(--green-dim)', border: '1px solid var(--green-dim)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--green)" strokeWidth="1.7"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>
          </div>
          <div>
            <div style={{ fontSize: 12, fontWeight: 700, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--text-faint)' }}>Connected</div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 22, fontWeight: 700, color: 'var(--text)' }}>{stats.connected}</div>
          </div>
          {stats.connected > 0 && <span className="t-dot t-dot-green t-dot-pulse" style={{ marginLeft: 'auto' }} />}
        </div>
        <div className="t-panel" style={{ padding: '14px 16px', display: 'flex', alignItems: 'center', gap: 12 }}>
          <div style={{ width: 36, height: 36, borderRadius: 8, background: 'var(--violet-dim)', border: '1px solid var(--violet-dim)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--violet)" strokeWidth="1.7"><rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a4 4 0 0 1 8 0v2"/></svg>
          </div>
          <div>
            <div style={{ fontSize: 12, fontWeight: 700, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--text-faint)' }}>Available</div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 22, fontWeight: 700, color: 'var(--text)' }}>{stats.available}</div>
          </div>
        </div>
        <div className="t-panel" style={{ padding: '14px 16px', display: 'flex', alignItems: 'center', gap: 12 }}>
          <div style={{ width: 36, height: 36, borderRadius: 8, background: stats.activeTokens ? 'var(--cyan-dim)' : 'var(--red-dim)', border: `1px solid ${stats.activeTokens ? 'var(--cyan-dim)' : 'var(--red-dim)'}`, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke={stats.activeTokens ? 'var(--cyan)' : 'var(--red)'} strokeWidth="1.7"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
          </div>
          <div>
            <div style={{ fontSize: 12, fontWeight: 700, letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--text-faint)' }}>Logged in today</div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 22, fontWeight: 700, color: stats.activeTokens ? 'var(--cyan)' : 'var(--red)' }}>{stats.activeTokens}</div>
          </div>
        </div>
      </div>}

      {msg && (
        <div style={{
          background: msg.type === 'error' ? 'color-mix(in srgb, var(--red) 10%, transparent)' : 'color-mix(in srgb, var(--green) 10%, transparent)',
          border: `1px solid ${msg.type === 'error' ? 'color-mix(in srgb, var(--red) 20%, transparent)' : 'color-mix(in srgb, var(--green) 20%, transparent)'}`,
          borderRadius: 8, padding: '10px 14px', marginBottom: 16,
        }}>
          <p style={{ color: msg.type === 'error' ? 'var(--red)' : 'var(--green)', fontSize: 16, margin: 0 }}>{msg.text}</p>
        </div>
      )}

      {/* Connected brokers */}
      {credentials.length > 0 && (
        <>
          <h2 className="t-panel-title" style={{ fontSize: 18, marginBottom: 12 }}>
            Connected Brokers ({connectedBrokers.length})
          </h2>
          <div className="t-grid-auto" style={{ marginBottom: 28 }}>
            {credentials.map(c => (
              <div key={c.id} className="t-panel" style={{ padding: 0, opacity: c.is_active ? 1 : 0.5 }}>
                <div style={{ padding: 18, display: 'flex', alignItems: 'center', gap: 14 }}>
                  <BrokerLogo broker={c.broker} size={40} />
                  <div style={{ flex: 1 }}>
                    <h3 style={{ fontFamily: 'var(--font-display)', fontSize: 17, margin: 0 }}>
                      {displayName(c.broker)}
                    </h3>
                    <p className="t-faint" style={{ margin: '2px 0 0', fontSize: 13 }}>
                      {/* Without this, a tenant holding one broker for orders and another
                          for prices sees the same name twice with nothing to tell them
                          apart, and cannot tell which card is which. */}
                      {credRole(c) === 'market_data' ? 'Prices only' : 'Prices + orders (paper mode)'} &middot; Added {new Date(c.created_at).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata' })}
                    </p>
                    {c.is_active && DAILY_LOGIN_BROKERS.includes(c.broker) && (
                      <p className="t-faint" style={{ margin: '4px 0 0', fontSize: 12 }}>
                        Login lasts one day. Re-auth each morning before 9:15.
                      </p>
                    )}
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 6 }}>
                    <span className={`t-badge ${c.is_active ? 't-badge-green' : 't-badge-violet'}`} style={{ fontSize: 11, padding: '2px 8px' }}>
                      {c.is_active ? 'Active' : 'Inactive'}
                    </span>
                    {tokenBadge(c)}
                    <div style={{ display: 'flex', gap: 4 }}>
                      {c.is_active && (
                        <>
                          <button className="t-btn t-btn-sm t-btn-ghost" style={{ fontSize: 12, padding: '3px 8px' }} onClick={() => handleReAuth(c.broker)}>
                            Re-auth
                          </button>
                          <button className="t-btn t-btn-sm t-btn-danger" style={{ fontSize: 12, padding: '3px 8px' }} onClick={() => handleDelete(c.broker, credRole(c))}>
                            Disconnect
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </>
      )}

      {/* Available brokers */}
      {!loading && availableBrokers.length > 0 && (
        <>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 12, flexWrap: 'wrap' }}>
            <h2 className="t-panel-title" style={{ fontSize: 18, margin: 0 }}>
              Add a broker
            </h2>
            <input
              className="t-input"
              type="search"
              placeholder="Search brokers"
              value={search}
              onChange={e => setSearch(e.target.value)}
              aria-label="Search brokers"
              style={{ maxWidth: 240, width: '100%' }}
            />
          </div>
          {matching.length === 0 && (
            <p className="t-faint" style={{ fontSize: 14, marginBottom: 20 }}>No broker matches “{search}”.</p>
          )}
          {[
            { title: 'Indian brokers', list: indianBrokers },
            { title: 'Crypto & global', list: globalBrokers },
          ].filter(g => g.list.length > 0).map(group => (
            <div key={group.title} style={{ marginBottom: 20 }}>
              <p className="t-label" style={{ margin: '0 0 8px' }}>{group.title}</p>
              <div className="t-grid-auto">
                {group.list.map(broker => {
                  const meta = metadataMap[broker]
                  const isOAuth = meta?.oauth_available ?? false
                  return (
                    <button
                      key={broker}
                      type="button"
                      className="t-panel"
                      style={{ padding: 14, textAlign: 'left', cursor: 'pointer', display: 'flex', gap: 12, alignItems: 'flex-start', color: 'inherit', font: 'inherit' }}
                      onClick={() => openForm(broker)}
                    >
                      <BrokerLogo broker={broker} size={36} />
                      <span style={{ minWidth: 0 }}>
                        <span style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                          <span style={{ fontSize: 15, fontWeight: 600 }}>{displayName(broker)}</span>
                          <span className={`t-badge ${isOAuth ? 't-badge-cyan' : 't-badge-violet'}`} style={{ fontSize: 10, padding: '1px 6px' }}>
                            {isOAuth ? 'One-tap login' : 'API keys'}
                          </span>
                        </span>
                        {meta?.description && (
                          <span className="t-faint" style={{
                            display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden',
                            fontSize: 12, marginTop: 4,
                          }}>
                            {meta.description}
                          </span>
                        )}
                      </span>
                    </button>
                  )
                })}
              </div>
            </div>
          ))}
        </>
      )}

      {/* TradingView webhook */}
      <details className="t-panel" style={{ marginBottom: 20 }}>
        <summary className="t-panel-header" style={{ cursor: 'pointer' }}>
          <span className="t-panel-title">TradingView alerts (advanced)</span>
        </summary>
        <div className="t-panel-body">
          <p className="t-faint" style={{ fontSize: 14, margin: '0 0 8px' }}>
            Connect TradingView strategies via webhook. Configure alerts to POST to the endpoint below.
          </p>
          <div style={{
            background: 'rgba(0,0,0,0.2)', borderRadius: 6, padding: 10,
            fontFamily: 'var(--font-mono)', fontSize: 13, wordBreak: 'break-all', marginBottom: 8,
          }}>
            <span style={{ color: 'var(--cyan)' }}>POST</span>{' '}
            <span style={{ color: 'var(--text)' }}>
              {process.env.NEXT_PUBLIC_API_URL || 'https://api.trademetrix.co/api/v1'}/tradingview/webhook
            </span>
          </div>
          <div className="t-grid-2" style={{ gap: 8, fontSize: 13, marginBottom: 8 }}>
            <div>
              <p className="t-label" style={{ margin: '0 0 2px' }}>Request Format</p>
              <pre style={{
                margin: 0, fontSize: 12, color: 'var(--text-sub)',
                background: 'rgba(0,0,0,0.15)', padding: 8, borderRadius: 4, lineHeight: 1.5,
              }}>
{`{
  "symbol": "NIFTY",
  "action": "BUY",
  "quantity": 65,
  "price": 0,
  "exchange": "NSE",
  "order_type": "MARKET",
  "product": "INTRADAY",
  "paper": true
}`}
              </pre>
            </div>
            <div>
              <p className="t-label" style={{ margin: '0 0 2px' }}>Pine Script Alert</p>
              <pre style={{
                margin: 0, fontSize: 12, color: 'var(--text-sub)',
                background: 'rgba(0,0,0,0.15)', padding: 8, borderRadius: 4, lineHeight: 1.5,
              }}>
{`// Alert → Webhook URL
// Message:
{"symbol":"{{ticker}}",
 "action":"{{strategy.order.action}}",
 "quantity":{{strategy.order.contracts}},
 "paper":true}`}
              </pre>
            </div>
          </div>
          <p className="t-sub" style={{ fontSize: 12, margin: 0 }}>
            Every alert is filled in paper mode while live orders are switched off.
          </p>
        </div>
      </details>

      {/* Credential form dialog */}
      {showForm && (
        <Dialog onClose={closeForm} title={`Connect ${displayName(form.broker)}`}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, padding: 4 }}>
            <p style={{ margin: 0, fontSize: 16, opacity: 0.85, lineHeight: 1.5 }}>
              Enter your <b>{displayName(form.broker)}</b> API credentials. They are encrypted before they are stored.
              We never ask for — and never store — your trading PIN or password.
            </p>

            {/* Which job this credential does. Stated in plain terms because the wrong
                answer is silent and expensive: a market-data credential saved as
                execution replaces the broker that places your orders, and nothing
                reports an error. And an execution credential cannot price anything, so
                picking execution for a feed leaves every quote blank. */}
            <div>
              <label className="t-label">This credential is for</label>
              <div style={{ display: 'flex', gap: 8 }}>
                {([
                  ['execution', 'Placing orders', 'The broker that executes your trades.'],
                  ['market_data', 'Pricing only', 'Reads quotes and depth; cannot place orders.'],
                ] as const).map(([value, label, hint]) => (
                  <button
                    key={value}
                    type="button"
                    onClick={() => { form.role = value }}
                    className={`t-btn t-btn-sm ${form.role === value ? 't-btn-primary' : 't-btn-ghost'}`}
                    style={{ flex: 1, flexDirection: 'column', alignItems: 'flex-start', padding: '8px 10px', height: 'auto' }}
                  >
                    <span style={{ fontSize: 14, fontWeight: 600 }}>{label}</span>
                    <span style={{ fontSize: 12, opacity: 0.7, textAlign: 'left', whiteSpace: 'normal' }}>{hint}</span>
                  </button>
                ))}
              </div>
              {form.role === 'market_data' && (
                <p style={{ margin: '6px 0 0', fontSize: 13, opacity: 0.75, lineHeight: 1.45 }}>
                  Your existing order broker is untouched. Instruments will be priced by
                  this broker and executed by the other.
                </p>
              )}
            </div>

            {metadataMap[form.broker]?.fields.map((field: BrokerFieldMeta) => {
              if (field.key === 'client_code') {
                return (
                  <div key={field.key} style={{ marginBottom: 12 }}>
                    <label className="t-label">{field.label}</label>
                    <input
                      className="t-input"
                      value={form.client_code}
                      onChange={e => { form.client_code = e.target.value }}
                      placeholder={field.placeholder || `Your ${displayName(form.broker)} ${field.label}`}
                    />
                  </div>
                )
              }
              if (field.key === 'client_id' || field.key === 'api_key') {
                return (
                  <div key={field.key} style={{ marginBottom: 12 }}>
                    <label className="t-label">{field.label}</label>
                    <input
                      className="t-input"
                      value={field.key === 'client_id' ? form.client_id : form.api_key}
                      onChange={e => {
                        if (field.key === 'client_id') form.client_id = e.target.value
                        else form.api_key = e.target.value
                      }}
                      placeholder={field.placeholder || `Your ${displayName(form.broker)} ${field.label}`}
                    />
                  </div>
                )
              }
              if (field.key === 'secret_key') {
                return (
                  <div key={field.key} style={{ marginBottom: 12 }}>
                    <label className="t-label">{field.label}</label>
                    <input
                      className="t-input"
                      type="password"
                      value={form.secret_key}
                      onChange={e => { form.secret_key = e.target.value }}
                      placeholder={field.placeholder || `Your ${displayName(form.broker)} ${field.label}`}
                    />
                  </div>
                )
              }
              return null
            })}

            {(metadataMap[form.broker]?.additional_params_fields || []).map((field: BrokerFieldMeta) => (
              <div key={field.key} style={{ marginBottom: 12 }}>
                <label className="t-label">{field.label}</label>
                <input
                  className="t-input"
                  type={field.type === 'password' ? 'password' : 'text'}
                  value={form.totp_secret}
                  onChange={e => { form.totp_secret = e.target.value }}
                  placeholder={field.placeholder}
                />
              </div>
            ))}

            {form.broker === 'fyers' && (
              <div style={{ marginBottom: 12 }}>
                <label className="t-label">App ID (Client ID)</label>
                <input
                  className="t-input"
                  value={form.client_id}
                  onChange={e => { form.client_id = e.target.value }}
                  placeholder="Your Fyers App ID"
                />
              </div>
            )}

            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 4 }}>
              <button className="t-btn t-btn-ghost" onClick={closeForm} style={{ width: 'auto', marginTop: 0 }}>
                Cancel
              </button>
              <button
                className="t-btn t-btn-primary"
                onClick={handleSave}
                disabled={saving}
                style={{ width: 'auto', marginTop: 0, minWidth: 120 }}
              >
                {saving ? 'Saving…' : 'Connect'}
              </button>
            </div>
          </div>
        </Dialog>
      )}
    </div>
  )
}
