'use client'

import { useEffect, useRef, useState, useCallback } from 'react'
import { api, credRole, friendlyApiError, type BrokerMeta, type BrokerCred, type CredentialRole } from "@/lib/api";
import { BrokerLogo } from '@/components/broker-logos'
import { ConnectWizard, needsBrowserLogin, startBrokerLogin } from '@/components/brokers/ConnectWizard'
import { COMING_SOON_BROKERS, DAILY_LOGIN_BROKERS, POPULAR_BROKERS } from '@/components/brokers/setupGuides'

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


type LoginState = 'live' | 'expired' | 'never'

/** Where a connected login stands today. `never` means keys saved but no login yet. */
function loginState(c: BrokerCred): LoginState {
  const status = String(c.token_status || '').toLowerCase()
  if (!c.token_expires_at) return status === 'valid' ? 'live' : 'never'
  if (new Date(c.token_expires_at).getTime() <= Date.now()) return 'expired'
  if (['expired', 'invalid', 'revoked'].includes(status)) return 'expired'
  return 'live'
}

function istTime(iso: string): string {
  return new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' })
}

export default function BrokersPage() {
  const [credentials, setCredentials] = useState<BrokerCred[]>([])
  const [metadataMap, setMetadataMap] = useState<Record<string, BrokerMeta>>({})
  const [loading, setLoading] = useState(true)
  const [wizardBroker, setWizardBroker] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)
  const [msg, setMsg] = useState<{ text: string; type: 'success' | 'error' } | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [showAll, setShowAll] = useState(false)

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
    // Dhan sends the user back here with a tokenId after its login page.
    const dhanToken = params.get('tokenId')
    let cancelled = false

    if (dhanToken) {
      api.brokers.dhanExchange(dhanToken).then(() => {
        if (cancelled) return
        showMsg('Dhan login done. Live prices are on.')
        load()
      }).catch((e) => {
        if (cancelled) return
        showMsg(friendlyApiError(e) || 'Dhan login did not finish. Please try Log in again.', 'error')
      })
    } else if (authCode) {
      api.brokers.fyersExchangeCode(authCode).then(() => {
        if (cancelled) return
        showMsg('Fyers login done. Live prices are on.')
        load()
      }).catch(() => {
        if (cancelled) return
        showMsg('Fyers login did not finish. Please try Log in again.', 'error')
      })
    } else if (authSuccess) {
      showMsg('Broker login done. Live prices are on.')
      load()
    } else if (authError) {
      showMsg(decodeURIComponent(authError), 'error')
    }

    if (dhanToken || authCode || authSuccess || authError) {
      const url = new URL(window.location.href)
      url.searchParams.delete('tokenId')
      url.searchParams.delete('auth_code')
      url.searchParams.delete('state')
      url.searchParams.delete('auth_success')
      url.searchParams.delete('auth_error')
      window.history.replaceState({}, '', url.toString())
    }
    return () => { cancelled = true }
  }, [load])

  const logIn = async (broker: string) => {
    setBusy(broker)
    try {
      const r = await startBrokerLogin(broker, metadataMap[broker])
      if (r === 'none') {
        showMsg(`${displayName(broker)} logs in by itself with the saved details. Disconnect and connect again if it stops.`)
        setBusy(null)
      }
    } catch (e) {
      showMsg(friendlyApiError(e), 'error')
      setBusy(null)
    }
  }

  // Role-aware, because a tenant can hold the same broker for both jobs. Without the
  // role this deleted the execution row whatever card was clicked.
  const handleDelete = async (broker: string, role: CredentialRole = 'execution') => {
    setConfirmDelete(null)
    try {
      await api.brokers.deleteCredentials(broker, role)
      showMsg(`${displayName(broker)} disconnected`)
      load()
    } catch {
      showMsg('Failed to disconnect', 'error')
    }
  }

  const connected = credentials.filter(c => c.is_active)
  const connectable = Object.keys(metadataMap).filter(
    b => hasExecutionAdapter(metadataMap[b]) && isAuthVerified(metadataMap[b]) && !metadataMap[b].coming_soon,
  )
  // Brokers the API knows but cannot place orders with yet, then the ones it does not know.
  const comingSoon = [
    ...Object.keys(metadataMap)
      .filter(b => metadataMap[b].coming_soon && !GLOBAL_BROKERS.includes(b))
      .map(b => ({ id: b, name: displayName(b) })),
    ...COMING_SOON_BROKERS.filter(b => !metadataMap[b.id]),
  ].sort((a, b) => a.name.localeCompare(b.name))
  const available = connectable.filter(b => !connected.some(c => c.broker === b))
  const popular = POPULAR_BROKERS.filter(b => available.includes(b))

  const q = search.trim().toLowerCase()
  const matching = available.filter(b => !q || displayName(b).toLowerCase().includes(q) || b.includes(q))
  const indianBrokers = matching.filter(b => !GLOBAL_BROKERS.includes(b))
  const globalBrokers = matching.filter(b => GLOBAL_BROKERS.includes(b))

  const needsLogin = connected.filter(c => loginState(c) !== 'live')

  const brokerTile = (broker: string, big = false) => {
    const meta = metadataMap[broker]
    const isLogin = needsBrowserLogin(meta)
    return (
      <button
        key={broker}
        type="button"
        className="t-panel"
        onClick={() => setWizardBroker(broker)}
        style={{
          padding: big ? 16 : 12, textAlign: 'left', cursor: 'pointer', display: 'flex', gap: 12,
          alignItems: 'center', color: 'inherit', font: 'inherit', width: '100%',
        }}
      >
        <BrokerLogo broker={broker} size={big ? 40 : 32} />
        <span style={{ minWidth: 0, flex: 1 }}>
          <span style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            <span style={{ fontSize: big ? 16 : 14, fontWeight: 600 }}>{displayName(broker)}</span>
            {broker === 'fyers' && big && <span className="t-badge t-badge-green" style={{ fontSize: 10, padding: '1px 6px' }}>Recommended</span>}
          </span>
          <span className="t-faint" style={{ display: 'block', fontSize: 12, marginTop: 2 }}>
            {isLogin ? 'Create an API app, then log in' : 'Enter your API details'}
          </span>
        </span>
        <span aria-hidden style={{ color: 'var(--text-faint)', fontSize: 18 }}>›</span>
      </button>
    )
  }

  return (
    <div style={{ maxWidth: 880 }}>
      {loadError && (
        <div className="t-panel" style={{ marginBottom: 12, padding: '10px 14px', borderColor: 'var(--red)' }}>
          <span className="t-error">{loadError}</span>{' '}
          <button className="t-btn t-btn-xs" onClick={load}>Retry</button>
        </div>
      )}

      <div style={{ marginBottom: 16 }}>
        <h1 style={{ fontFamily: 'var(--font-display)', fontSize: 26, fontWeight: 700, margin: 0, color: 'var(--text)', letterSpacing: '-0.02em' }}>
          Brokers
        </h1>
        <p className="t-faint" style={{ margin: '4px 0 0', fontSize: 14 }}>
          Connect your broker once, then log in each morning with one tap. All orders run in paper mode for now.
        </p>
      </div>

      {msg && (
        <div role="status" style={{
          background: msg.type === 'error' ? 'color-mix(in srgb, var(--red) 10%, transparent)' : 'color-mix(in srgb, var(--green) 10%, transparent)',
          border: `1px solid ${msg.type === 'error' ? 'color-mix(in srgb, var(--red) 20%, transparent)' : 'color-mix(in srgb, var(--green) 20%, transparent)'}`,
          borderRadius: 8, padding: '10px 14px', marginBottom: 16,
        }}>
          <p style={{ color: msg.type === 'error' ? 'var(--red)' : 'var(--green)', fontSize: 15, margin: 0 }}>{msg.text}</p>
        </div>
      )}

      {loading && (
        <div className="t-panel" style={{ padding: 18, marginBottom: 20 }}>
          <span className="t-faint" style={{ fontSize: 14 }}>Loading your brokers…</span>
        </div>
      )}

      {/* Your brokers: status first, with the one action that matters today. */}
      {!loading && connected.length > 0 && (
        <section style={{ marginBottom: 24 }}>
          <h2 className="t-panel-title" style={{ fontSize: 17, margin: '0 0 10px' }}>
            {needsLogin.length ? `${needsLogin.length === 1 ? 'Your broker needs' : 'Your brokers need'} a login` : 'Your brokers'}
          </h2>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {connected.map(c => {
              const state = loginState(c)
              const tone = state === 'live' ? 'var(--green)' : 'var(--red)'
              const key = `${c.broker}:${credRole(c)}`
              const daily = DAILY_LOGIN_BROKERS.includes(c.broker)
              return (
                <div key={c.id} className="t-panel" style={{ padding: 16, borderColor: state === 'live' ? undefined : 'var(--red)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                    <BrokerLogo broker={c.broker} size={40} />
                    <div style={{ flex: 1, minWidth: 180 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <span style={{ fontFamily: 'var(--font-display)', fontSize: 17, fontWeight: 700 }}>{displayName(c.broker)}</span>
                        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12, fontWeight: 600, color: tone }}>
                          <span className={`t-dot ${state === 'live' ? 't-dot-green t-dot-pulse' : 't-dot-red'}`} />
                          {state === 'live' ? 'Live' : state === 'expired' ? 'Login expired' : 'Login needed'}
                        </span>
                      </div>
                      <div className="t-faint" style={{ fontSize: 13, marginTop: 2 }}>
                        {credRole(c) === 'market_data' ? 'Prices only' : 'Prices and orders (paper mode)'}
                        {state === 'live' && c.token_expires_at ? ` · logged in until ${istTime(c.token_expires_at)}` : ''}
                        {state === 'expired' ? ' · live prices are paused' : ''}
                        {state === 'never' ? ' · keys saved, finish the login' : ''}
                      </div>
                    </div>
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      <button
                        type="button"
                        className={`t-btn t-btn-sm ${state === 'live' ? 't-btn-ghost' : 't-btn-primary'}`}
                        onClick={() => logIn(c.broker)}
                        disabled={busy === c.broker}
                        style={state === 'live' ? undefined : { minWidth: 110 }}
                      >
                        {busy === c.broker ? 'Opening…' : state === 'live' ? 'Log in again' : `Log in to ${displayName(c.broker)}`}
                      </button>
                      {confirmDelete === key ? (
                        <>
                          <button type="button" className="t-btn t-btn-sm t-btn-danger" onClick={() => handleDelete(c.broker, credRole(c))}>Yes, disconnect</button>
                          <button type="button" className="t-btn t-btn-sm t-btn-ghost" onClick={() => setConfirmDelete(null)}>Keep</button>
                        </>
                      ) : (
                        <button type="button" className="t-btn t-btn-sm t-btn-ghost" onClick={() => setConfirmDelete(key)}>Disconnect</button>
                      )}
                    </div>
                  </div>
                  {daily && (
                    <p className="t-faint" style={{ margin: '10px 0 0', fontSize: 12 }}>
                      {displayName(c.broker)} logins last one trading day. Log in each morning before 9:15 so strategies get live prices.
                    </p>
                  )}
                </div>
              )
            })}
          </div>
        </section>
      )}

      {/* First connect: three plain steps and the popular brokers. */}
      {!loading && connected.length === 0 && (
        <section className="t-panel" style={{ padding: 18, marginBottom: 24 }}>
          <h2 className="t-panel-title" style={{ fontSize: 18, margin: '0 0 4px' }}>Connect your broker in 3 steps</h2>
          <p className="t-faint" style={{ margin: '0 0 14px', fontSize: 13 }}>
            It takes about 2 minutes. Your broker is used for live prices; orders stay in paper mode.
          </p>
          <ol style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 10, listStyle: 'none', padding: 0, margin: '0 0 16px' }}>
            {[
              ['Pick your broker', 'Choose from the list below.'],
              ['Create an API app', 'We show you exactly what to paste.'],
              ['Log in once', 'Then one tap each morning.'],
            ].map(([t, d], i) => (
              <li key={t} style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
                <span style={{
                  width: 26, height: 26, borderRadius: 13, flexShrink: 0, display: 'flex', alignItems: 'center', justifyContent: 'center',
                  background: 'var(--cyan-dim)', color: 'var(--cyan)', fontWeight: 700, fontSize: 13,
                }}>{i + 1}</span>
                <span>
                  <span style={{ display: 'block', fontWeight: 600, fontSize: 14 }}>{t}</span>
                  <span className="t-faint" style={{ fontSize: 12 }}>{d}</span>
                </span>
              </li>
            ))}
          </ol>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(240px, 1fr))', gap: 10 }}>
            {popular.map(b => brokerTile(b, true))}
          </div>
        </section>
      )}

      {/* Every other broker, behind a search. */}
      {!loading && available.length > 0 && (
        <section style={{ marginBottom: 24 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 10, flexWrap: 'wrap' }}>
            <h2 className="t-panel-title" style={{ fontSize: 17, margin: 0 }}>
              {connected.length ? 'Add another broker' : 'All brokers'}
            </h2>
            <input
              className="t-input"
              type="search"
              placeholder="Search brokers"
              value={search}
              onChange={e => { setSearch(e.target.value); if (e.target.value) setShowAll(true) }}
              aria-label="Search brokers"
              style={{ maxWidth: 240, width: '100%' }}
            />
          </div>
          {connected.length > 0 && !q && popular.length > 0 && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: 8, marginBottom: 10 }}>
              {popular.map(b => brokerTile(b))}
            </div>
          )}
          {!showAll && !q ? (
            <button type="button" className="t-btn t-btn-ghost t-btn-sm" onClick={() => setShowAll(true)}>
              Show all {available.length} brokers
            </button>
          ) : (
            <>
              {matching.length === 0 && (
                <p className="t-faint" style={{ fontSize: 14 }}>No broker matches “{search}”.</p>
              )}
              {[
                { title: 'Indian brokers', list: indianBrokers },
                { title: 'Crypto & global', list: globalBrokers },
              ].filter(g => g.list.length > 0).map(group => (
                <div key={group.title} style={{ marginBottom: 14 }}>
                  <p className="t-label" style={{ margin: '0 0 6px' }}>{group.title}</p>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: 8 }}>
                    {group.list.map(b => brokerTile(b))}
                  </div>
                </div>
              ))}
            </>
          )}
        </section>
      )}

      {/* Brokers people ask for that have no connection yet. Shown, not clickable. */}
      {!loading && comingSoon.length > 0 && (
        <section style={{ marginBottom: 24 }}>
          <h2 className="t-panel-title" style={{ fontSize: 17, margin: '0 0 4px' }}>Coming soon</h2>
          <p className="t-faint" style={{ margin: '0 0 10px', fontSize: 13 }}>
            These brokers are being added. They cannot be connected yet.
          </p>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: 8 }}>
            {comingSoon.map(b => (
              <div
                key={b.id}
                className="t-panel"
                aria-disabled="true"
                style={{ padding: 12, display: 'flex', gap: 12, alignItems: 'center', opacity: 0.75 }}
              >
                <BrokerLogo broker={b.id} size={32} />
                <span style={{ minWidth: 0, flex: 1 }}>
                  <span style={{ display: 'block', fontSize: 14, fontWeight: 600 }}>{b.name}</span>
                  <span className="t-faint" style={{ display: 'block', fontSize: 12, marginTop: 2 }}>Coming soon</span>
                </span>
              </div>
            ))}
          </div>
        </section>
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

      {wizardBroker && (
        <ConnectWizard
          broker={wizardBroker}
          meta={metadataMap[wizardBroker]}
          displayName={displayName(wizardBroker)}
          onClose={() => setWizardBroker(null)}
          onSaved={(text) => { showMsg(text); load() }}
        />
      )}
    </div>
  )
}
