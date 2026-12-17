'use client'

import { useMemo, useState } from 'react'
import { Dialog } from '@/components/ui/dialog'
import { BrokerLogo } from '@/components/broker-logos'
import { api, friendlyApiError, type BrokerFieldMeta, type BrokerMeta, type CredentialRole } from '@/lib/api'
import { DAILY_LOGIN_BROKERS, guideFor } from './setupGuides'

type Step = 'guide' | 'keys' | 'done'

/** Field keys the form knows how to send. Anything else in the metadata is ignored. */
type FieldKey = 'api_key' | 'secret_key' | 'client_id' | 'client_code' | 'totp_secret' | 'app_id'

const FIELD_KEYS: readonly string[] = ['api_key', 'secret_key', 'client_id', 'client_code', 'totp_secret', 'app_id']

/** True when the broker needs a browser login after the keys are saved. */
export function needsBrowserLogin(meta: BrokerMeta | undefined): boolean {
  return Boolean(
    meta?.oauth_available
    || meta?.connect_flow === 'kite_request_token'
    || meta?.connect_flow === 'dhan_consent',
  )
}

/**
 * Where the broker sends the user back after logging in, for the user to paste into the
 * broker's app. Dhan returns to this page, which finishes the login with the session the
 * user already has, so its address is this site's own Brokers page.
 */
export function redirectUrlFor(meta: BrokerMeta | undefined): string | undefined {
  if (meta?.connect_flow === 'dhan_consent' && typeof window !== 'undefined') {
    return `${window.location.origin}/brokers`
  }
  return meta?.redirect_uri
}

/**
 * Sends the browser to the broker's login page in this same tab.
 *
 * The old page called `window.open` after awaiting the API, which phone browsers block as
 * a pop-up, so on a phone the login page often never opened. The broker sends the user
 * back to /brokers when the login is done, and the page shows the result there.
 */
export async function startBrokerLogin(broker: string, meta: BrokerMeta | undefined): Promise<'redirected' | 'none'> {
  let url = ''
  if (meta?.connect_flow === 'dhan_consent') {
    const r = await api.brokers.dhanLoginUrl()
    url = r.auth_url || ''
  } else if (meta?.connect_flow === 'kite_request_token' || broker === 'zerodha') {
    const r = await api.brokers.zerodhaLoginUrl() as { login_url?: string }
    url = r.login_url || ''
  } else if (meta?.oauth_available) {
    // auth-url, not re-auth: re-auth clears today's token first, so an abandoned
    // login would cut the live prices.
    const r = await api.brokers.authUrl(broker) as { auth_url?: string }
    url = r.auth_url || ''
  }
  if (!url) return 'none'
  window.location.href = url
  return 'redirected'
}

/** The extra details some brokers need, sent apart from the main keys. */
function extraParams(values: Record<FieldKey, string>): Record<string, string> | undefined {
  const out: Record<string, string> = {}
  if (values.totp_secret.trim()) out.totp_secret = values.totp_secret.trim()
  if (values.app_id.trim()) out.app_id = values.app_id.trim()
  return Object.keys(out).length ? out : undefined
}

function StepDots({ step, hasGuide }: { step: Step; hasGuide: boolean }) {
  const steps: { id: Step; label: string }[] = [
    ...(hasGuide ? [{ id: 'guide' as Step, label: 'Create app' }] : []),
    { id: 'keys', label: 'Enter keys' },
    { id: 'done', label: 'Log in' },
  ]
  const at = steps.findIndex(s => s.id === step)
  return (
    <ol style={{ display: 'flex', gap: 6, listStyle: 'none', padding: 0, margin: '0 0 16px' }} aria-label="Setup steps">
      {steps.map((s, i) => (
        <li key={s.id} style={{ flex: 1 }} aria-current={i === at ? 'step' : undefined}>
          <div style={{ height: 4, borderRadius: 2, background: i <= at ? 'var(--accent, var(--cyan))' : 'var(--border-hi)' }} />
          <div className="t-faint" style={{ fontSize: 11, marginTop: 4, fontWeight: i === at ? 700 : 400, color: i === at ? 'var(--text)' : undefined }}>
            {i + 1}. {s.label}
          </div>
        </li>
      ))}
    </ol>
  )
}

function CopyRow({ value }: { value: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <div style={{ display: 'flex', gap: 6, alignItems: 'stretch' }}>
      <code style={{
        flex: 1, minWidth: 0, fontFamily: 'var(--font-mono)', fontSize: 12, padding: '8px 10px',
        background: 'rgba(0,0,0,0.2)', borderRadius: 6, wordBreak: 'break-all', color: 'var(--text)',
      }}>
        {value}
      </code>
      <button
        type="button"
        className="t-btn t-btn-sm"
        onClick={() => {
          navigator.clipboard?.writeText(value).then(() => {
            setCopied(true)
            setTimeout(() => setCopied(false), 2000)
          }).catch(() => setCopied(false))
        }}
        style={{ flexShrink: 0 }}
      >
        {copied ? 'Copied' : 'Copy'}
      </button>
    </div>
  )
}

export function ConnectWizard({
  broker, meta, displayName, onClose, onSaved,
}: {
  broker: string
  meta: BrokerMeta | undefined
  displayName: string
  onClose: () => void
  /** Called after the keys are saved, with a message for the page. */
  onSaved: (message: string) => void
}) {
  const guide = useMemo(() => guideFor(broker, meta?.instructions), [broker, meta?.instructions])
  const hasGuide = guide.steps.length > 0
  const [step, setStep] = useState<Step>(hasGuide ? 'guide' : 'keys')
  const [values, setValues] = useState<Record<FieldKey, string>>({
    api_key: '', secret_key: '', client_id: '', client_code: '', totp_secret: '', app_id: '',
  })
  const [shown, setShown] = useState<Record<string, boolean>>({})
  const [role, setRole] = useState<CredentialRole>('execution')
  const [saving, setSaving] = useState(false)
  const [loggingIn, setLoggingIn] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const fields: BrokerFieldMeta[] = useMemo(() => {
    const seen: string[] = []
    return [...(meta?.fields || []), ...(meta?.additional_params_fields || [])].filter(f => {
      if (seen.includes(f.key)) return false
      seen.push(f.key)
      return FIELD_KEYS.includes(f.key)
    })
  }, [meta])

  const needsLogin = needsBrowserLogin(meta)
  const redirectUrl = redirectUrlFor(meta)
  const asksPassword = fields.some(f => f.key === 'secret_key' && /password|pin/i.test(f.label))

  const setValue = (key: FieldKey, v: string) => setValues(prev => ({ ...prev, [key]: v }))

  const missing = fields.filter(f => f.required !== false && !values[f.key as FieldKey]?.trim())

  const save = async () => {
    if (saving) return
    if (missing.length) {
      setError(`Please fill in ${missing.map(f => f.label).join(', ')}.`)
      return
    }
    setError(null)
    setSaving(true)
    try {
      await api.brokers.saveCredentials({
        broker,
        role,
        api_key: values.api_key.trim() || undefined,
        secret_key: values.secret_key,
        client_id: values.client_id.trim() || undefined,
        client_code: values.client_code.trim() || undefined,
        additional_params: extraParams(values),
      })
      onSaved(needsLogin ? `${displayName} keys saved. Log in to finish.` : `${displayName} connected.`)
      setStep('done')
    } catch (e) {
      setError(friendlyApiError(e))
    } finally {
      setSaving(false)
    }
  }

  const login = async () => {
    setLoggingIn(true)
    setError(null)
    try {
      const r = await startBrokerLogin(broker, meta)
      if (r === 'none') {
        setError(`${displayName} did not return a login link. Check the keys and try again.`)
        setLoggingIn(false)
      }
    } catch (e) {
      setError(friendlyApiError(e))
      setLoggingIn(false)
    }
  }

  const title = (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 12 }}>
      <BrokerLogo broker={broker} size={32} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <div className="t-modal-title" style={{ margin: 0 }}>Connect {displayName}</div>
        <div className="t-faint" style={{ fontSize: 12 }}>{guide.needs}</div>
      </div>
      <button type="button" className="t-btn t-btn-ghost t-btn-sm" onClick={onClose} aria-label="Close">✕</button>
    </div>
  )

  return (
    <Dialog onClose={onClose} title={title} maxWidth={480} style={{ maxHeight: '90vh', overflowY: 'auto', width: '94%' }}>
      <StepDots step={step} hasGuide={hasGuide} />

      {step === 'guide' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <ol style={{ margin: 0, paddingLeft: 20, display: 'flex', flexDirection: 'column', gap: 8, fontSize: 14, lineHeight: 1.45 }}>
            {guide.steps.map(s => <li key={s}>{s}</li>)}
          </ol>
          {guide.needsRedirect && redirectUrl && (
            <div>
              <p className="t-label" style={{ margin: '0 0 4px' }}>Redirect URL</p>
              <CopyRow value={redirectUrl} />
            </div>
          )}
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 4 }}>
            {guide.portal && (
              <a className="t-btn" href={guide.portal.url} target="_blank" rel="noopener noreferrer" style={{ flex: 1, justifyContent: 'center', textDecoration: 'none' }}>
                Open {guide.portal.label} ↗
              </a>
            )}
            <button type="button" className="t-btn t-btn-primary" onClick={() => setStep('keys')} style={{ flex: 1 }}>
              I have my keys
            </button>
          </div>
        </div>
      )}

      {step === 'keys' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {fields.map(f => {
            const key = f.key as FieldKey
            const secret = f.type === 'password' || key === 'secret_key' || key === 'totp_secret'
            return (
              <div key={f.key}>
                <label className="t-label" htmlFor={`bk-${f.key}`}>
                  {f.label}{f.required === false ? ' (optional)' : ''}
                </label>
                <div style={{ display: 'flex', gap: 6 }}>
                  <input
                    id={`bk-${f.key}`}
                    className="t-input"
                    type={secret && !shown[f.key] ? 'password' : 'text'}
                    autoComplete="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    value={values[key]}
                    onChange={e => setValue(key, e.target.value)}
                    placeholder={f.placeholder || `Your ${displayName} ${f.label}`}
                    style={{ flex: 1, minWidth: 0 }}
                  />
                  {secret && (
                    <button type="button" className="t-btn t-btn-ghost t-btn-sm" onClick={() => setShown(s => ({ ...s, [f.key]: !s[f.key] }))}>
                      {shown[f.key] ? 'Hide' : 'Show'}
                    </button>
                  )}
                </div>
              </div>
            )
          })}

          <p className="t-faint" style={{ margin: 0, fontSize: 12, lineHeight: 1.45 }}>
            {asksPassword
              ? `Everything you enter is encrypted before it is stored, and is used only to log in to ${displayName}.`
              : `Your keys are encrypted before they are stored. Trade Metrix never asks for your ${displayName} login password.`}
          </p>

          <details>
            <summary className="t-faint" style={{ fontSize: 12, cursor: 'pointer' }}>Advanced: use this broker for prices only</summary>
            <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', fontSize: 13, marginTop: 8 }}>
              <input type="checkbox" checked={role === 'market_data'} onChange={e => setRole(e.target.checked ? 'market_data' : 'execution')} />
              <span>Prices only. Your other broker keeps placing orders. Leave this off if this is your only broker.</span>
            </label>
          </details>

          {error && <p className="t-error" style={{ margin: 0, fontSize: 13 }}>{error}</p>}

          <div style={{ display: 'flex', gap: 8 }}>
            {hasGuide && (
              <button type="button" className="t-btn t-btn-ghost" onClick={() => setStep('guide')} style={{ flex: 1 }}>Back</button>
            )}
            <button type="button" className="t-btn t-btn-primary" onClick={save} disabled={saving} style={{ flex: 2 }}>
              {saving ? 'Saving…' : needsLogin ? 'Save and continue' : 'Connect'}
            </button>
          </div>
        </div>
      )}

      {step === 'done' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12, textAlign: 'center' }}>
          {needsLogin ? (
            <>
              <p style={{ margin: 0, fontSize: 15 }}>
                Keys saved. Last step: log in to {displayName} and allow Trade Metrix. You will come back here when it is done.
              </p>
              {error && <p className="t-error" style={{ margin: 0, fontSize: 13 }}>{error}</p>}
              <button type="button" className="t-btn t-btn-primary" onClick={login} disabled={loggingIn} style={{ height: 42, fontSize: 15 }}>
                {loggingIn ? 'Opening…' : `Log in to ${displayName}`}
              </button>
            </>
          ) : (
            <>
              <div style={{ fontSize: 34 }} aria-hidden>✓</div>
              <p style={{ margin: 0, fontSize: 15 }}>{displayName} is connected.</p>
              <button type="button" className="t-btn t-btn-primary" onClick={onClose}>Done</button>
            </>
          )}
          {DAILY_LOGIN_BROKERS.includes(broker) && (
            <p className="t-faint" style={{ margin: 0, fontSize: 12 }}>
              {displayName} logins last one trading day. Log in again each morning before 9:15.
            </p>
          )}
        </div>
      )}
    </Dialog>
  )
}
