import { friendlyStatusMessage } from './http-status'

export const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1'

export function getAuthToken(): string | null {
  if (typeof window === 'undefined') return null
  // Prefer localStorage token (always available after signin/signup)
  const localToken = window.localStorage.getItem('tm_auth_token')
  if (localToken) return localToken
  // Fallback: session cookie (for cookie-based sessions)
  const sessionMatch = document.cookie.match(/(?:^|;\s*)tm_session=([^;]*)/)
  if (sessionMatch) return sessionMatch[1]
  return null
}

export interface BrokerFieldMeta {
  key: string
  label: string
  type?: string
  placeholder?: string
  required: boolean
}

export interface ForwardTestItem {
  id: string
  backtest_run_id: string
  strategy_id: string
  symbol: string
  interval: string
  mode: string
  status: string
  initial_capital: number
  max_duration_hours: number
  deviation_threshold_pct: number
  current_equity: number
  peak_equity: number
  drawdown_pct: number
  trades_count: number
  signals_count: number
  started_at: string | null
  stopped_at: string | null
  estimated_trend: string
  backtest_stats: Record<string, unknown> | null
}

export interface ForwardTestStatus {
  id: string
  status: string
  current_equity: number
  peak_equity: number
  drawdown_pct: number
  trades_count: number
  signals_count: number
  deviation_pct: number | null
  estimated_trend: string
  last_signal_at: string | null
  runtime_stats: Record<string, unknown> | null
  // `started_at` and `stopped_at` were declared here and **are not returned by this endpoint**.
  // `GET /forward-tests/` (the list) does return both; the single-item detail does not — measured:
  //
  //   LIST   : 19 keys, including started_at, stopped_at
  //   DETAIL : 11 keys — no started_at, no stopped_at, but last_signal_at and runtime_stats
  //
  // So the two fields were declared against the wrong response. Reading them off the detail is what
  // the page did, and because both were used behind a `&&` guard, the "Started:" and "Stopped:"
  // lines silently never rendered for anyone. The values are not missing — they are on the list row
  // the card already holds, so the page reads them from there.
}

export interface MarginEstimateResponse {
  supported: boolean
  broker: string
  total_margin: number
  span_margin: number
  exposure_margin: number
  currency: string
  error: string | null
}

export interface BrokerMeta {
  broker: string
  display_name: string
  auth_type: string
  description: string
  fields: BrokerFieldMeta[]
  has_additional_params: boolean
  additional_params_fields?: BrokerFieldMeta[]
  instructions: string
  oauth_available: boolean
  /** Whether the backend has an execution adapter registered for this broker. Absent on an older
   *  API, in which case the UI treats the broker as connectable — the credentials endpoint accepts
   *  any broker, so assuming otherwise would reproduce the bug this replaced. */
  execution_adapter_available?: boolean
  /** False when the broker's login has not been verified against its live API. */
  auth_verified?: boolean
  /** How the login works when it is not the generic OAuth one (Zerodha: `kite_request_token`). */
  connect_flow?: string
  /** True for a broker with no working order connection yet; listed as coming soon. */
  coming_soon?: boolean
  /** The address to paste into the broker's API app as its redirect URL. */
  redirect_uri?: string
}

export interface BrokerCred {
  id: string
  broker: string
  is_active: boolean
  created_at: string
  token_status?: string
  token_expires_at?: string
  /**
   * What this credential is for: `execution` places orders, `market_data` prices them.
   *
   * Optional, and its absence is meaningful rather than unlikely. `list_credentials`
   * returns every credential, and a deployment whose
   * `20261002_01000_broker_credentials_market_data_role.sql` has not been applied returns
   * rows with no `role` at all — the column does not exist yet. Defaulting to `execution`
   * is the correct reading, and it means this page renders correctly against a database
   * that has not been migrated.
   */
  role?: CredentialRole
}

/** `execution` places orders; `market_data` prices them. */
export type CredentialRole = 'execution' | 'market_data'

/** The role a credential row belongs to, defaulting exactly as the field above does. */
export function credRole(c: BrokerCred): CredentialRole {
  return c.role === 'market_data' ? 'market_data' : 'execution'
}

export interface AdminUser {
  id: string
  email: string
  full_name: string
  is_admin: boolean
  role: string
  subscription_tier: string
  active_assignments: number
  max_active_strategies: number
}

export interface AdminRiskSetting {
  user_id: string
  email: string
  full_name: string
  max_capital: number
  max_position_size: number
  max_open_positions: number
  max_daily_loss: number
  max_drawdown_pct: number
  kill_switch_enabled: boolean
  is_live: boolean
  strategy_id: string
}

export interface AdminBroker {
  id: string
  user_id: string
  email: string
  full_name: string
  broker: string
  is_active: boolean
  has_access_token: boolean
  created_at: string
  updated_at: string
}

export interface BuyerStrategyStatus {
  strategy_id: string
  strategy_key: string
  index: string
  running: boolean
  config: Record<string, unknown>
}

export interface BuyerBacktestTrade {
  symbol: string
  side: string
  qty: number
  premium: number
  tag: string
  ts: string
  pnl?: number
  exit_tag?: string
  exit_ts?: string
}

export interface StrategyResearchStatus {
  running: boolean
  run_id: string | null
  done: number
  total: number
  error: string | null
}

export interface StrategyResearchRow {
  strategy_id: string
  strategy_key: string
  index: string
  passed: boolean
  is_trades: number
  is_win_rate: number
  is_return_pct: number
  is_profit_factor: number
  oos_trades: number
  oos_win_rate: number
  oos_return_pct: number
  oos_profit_factor: number
  oos_max_dd_pct: number
}

export interface StrategyResearchResponse {
  status: StrategyResearchStatus
  run_id: string | null
  results: StrategyResearchRow[]
}

export interface BuyerBacktestResult {
  symbol: string
  strategy: string
  days: number
  total_pnl: number
  return_pct: number
  total_trades: number
  winning_trades: number
  losing_trades: number
  win_rate: number
  candles_analyzed: number
  pricing?: string
  iv_source?: string
  trades: BuyerBacktestTrade[]
}

export interface FyersHealthResult {
  id: string
  user_id: string
  email: string
  full_name: string
  has_token: boolean
  valid: boolean
  error: string
}

export interface AdminOrder {
  id: string
  user_id: string
  email: string
  full_name: string
  broker: string
  broker_order_id: string
  symbol: string
  exchange: string
  side: string
  order_type: string
  product: string
  quantity: number
  price: number
  trigger_price?: number
  status: string
  is_paper: boolean
  message: string
  filled_quantity: number
  average_price: number
  instrument_type: string
  strike_price?: number
  expiry_date?: string
  option_type?: string
  filled_at: string
  created_at: string
}

export interface AdminAuditEntry {
  id: string
  user_id: string
  action: string
  resource: string
  resource_id: string
  details: Record<string, unknown> | null
  created_at: string
}

export interface AdminStats {
  total_users: number
  total_admins: number
  active_assignments: number
  total_strategies: number
  tier_distribution: Record<string, number>
}

export interface Alert {
  id: string
  symbol: string
  condition: string
  target_price: number
  is_active: boolean
  triggered_at: string | null
  note: string
  created_at: string
}

export interface JournalNote {
  id: string
  user_id: string
  entry_type: string
  content: string
  tags: string[]
  trade_ids: string[]
  created_at: string
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function isServerExplanation(message: string): boolean {
  const m = (message || '').trim()
  return m.length > 0 && m.length <= 240 && !/^Request failed:/.test(m) && !/<[a-z!]/i.test(m)
}

export function friendlyApiError(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 401) return 'Session expired — please sign in again'
    if (e.status === 403) return 'Action not allowed — please refresh and try again'
    if (e.status === 404) return 'Not found — it may have been removed'
    if (e.status === 422) return e.message || 'Invalid input — please check the form'
    if (e.status === 429) return 'Too many requests — slowing down, please retry shortly'
    // A 503 with a short server explanation (e.g. "connect Fyers for the SENSEX
    // chain") tells the user what to do; a bare 5xx stays generic.
    if (e.status === 503 && isServerExplanation(e.message)) return e.message
    if (e.status >= 500) return 'Server temporarily unavailable — please retry'
    return e.message || 'Something went wrong — please retry'
  }
  if (e instanceof DOMException && e.name === 'AbortError') return 'Request timed out — please retry'
  if (e instanceof TypeError) return "You're offline — check your connection"
  if (e instanceof Error) return e.message || 'Something went wrong — please retry'
  return 'Something went wrong — please retry'
}

interface ApiOptions {
  method?: string
  body?: unknown
  headers?: Record<string, string>
  signal?: AbortSignal
}

let _csrfFetching = false
let _csrfPromise: Promise<void> | null = null

function getCSRFToken(): string {
  if (typeof document === 'undefined') return ''
  const m = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]*)/)
  return m ? m[1] : ''
}

async function _ensureCSRF(): Promise<void> {
  if (document.cookie.includes('csrf_token=') || _csrfFetching) return
  if (_csrfPromise) return _csrfPromise
  _csrfFetching = true
  _csrfPromise = (async () => {
    try {
      const ctrl = new AbortController()
      const t = setTimeout(() => ctrl.abort(), 5000)
      await fetch(`${API_BASE}/auth/csrf`, {
        credentials: 'include',
        signal: ctrl.signal,
      })
      clearTimeout(t)
    } catch (e) {
      console.warn('[csrf] bootstrap failed', e)
    } finally {
      _csrfFetching = false
      _csrfPromise = null
    }
  })()
  return _csrfPromise
}

// Eager CSRF bootstrap — start fetching the token immediately on module load
if (typeof window !== 'undefined') {
  _ensureCSRF()
}

const REQUEST_TIMEOUT = 30_000

// Identical GETs that are already on the way share one network call. Several
// panels poll the same endpoint (positions, orders, quotes), and on the free
// API each extra call costs a database round trip.
const _inflightGets = new Map<string, Promise<unknown>>()

async function request<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const { method = 'GET', signal } = options
  if (method !== 'GET' || signal || options.body) return _request<T>(path, options)
  const key = `${path}|${JSON.stringify(options.headers ?? {})}`
  const pending = _inflightGets.get(key)
  if (pending) return pending as Promise<T>
  const p = _request<T>(path, options).finally(() => { _inflightGets.delete(key) })
  _inflightGets.set(key, p)
  return p
}

async function _request<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const { method = 'GET', body, headers = {}, signal } = options

  const finalHeaders: Record<string, string> = {
    'Content-Type': 'application/json',
    ...headers,
  }

  if (method !== 'GET') {
    await _ensureCSRF()
    const csrf = getCSRFToken()
    if (csrf) finalHeaders['X-CSRF-Token'] = csrf
  }

  // Attach auth token as fallback when cookie session is not available
  const authToken = getAuthToken()
  if (authToken) {
    finalHeaders['Authorization'] = `Bearer ${authToken}`
  }

  const _doFetch = async (): Promise<T> => {
    const ctrl = new AbortController()
    const t = setTimeout(() => ctrl.abort(), REQUEST_TIMEOUT)
    const onAbort = () => { clearTimeout(t); ctrl.abort() }
    if (signal) signal.addEventListener('abort', onAbort, { once: true })

    try {
      const res = await fetch(`${API_BASE}${path}`, {
        method,
        headers: finalHeaders,
        credentials: 'include',
        body: body ? JSON.stringify(body) : undefined,
        signal: ctrl.signal,
      })

      clearTimeout(t)
      if (signal) signal.removeEventListener('abort', onAbort)

      if (res.status === 204) return undefined as T

      let data: any
      const text = await res.text()
      // A non-JSON body is the hosting layer's own page (an HTML 502 while the API wakes
      // up, for example). Showing it raw put a whole HTML document on the sign-in form.
      try { data = JSON.parse(text) } catch { data = { detail: friendlyStatusMessage(res.status) } }

      const newCsrf = res.headers.get('X-CSRF-Token')

      if (!res.ok) {
        throw new ApiError(res.status, data.detail || `Request failed: ${res.status}`)
      }

      return data as T
    } catch (e) {
      clearTimeout(t)
      if (signal) signal.removeEventListener('abort', onAbort)
      if (e instanceof DOMException && e.name === 'AbortError') {
        throw new ApiError(0, 'Request timed out — please retry')
      }
      if (e instanceof TypeError) {
        throw new ApiError(0, "You're offline — check your connection")
      }
      throw e
    }
  }

  try {
    return await _doFetch()
  } catch (e) {
    if (e instanceof ApiError && e.status === 403 && method !== 'GET') {
      // CSRF token may be stale — force refresh
      _csrfFetching = false
      _csrfPromise = null
      await _ensureCSRF()
      const csrf = getCSRFToken()
      if (csrf) {
        finalHeaders['X-CSRF-Token'] = csrf
        return await _doFetch()
      }
    }
    throw e
  }
}

export const backtestExportUrl = (runId: string, format: string) =>
  `${API_BASE}/backtests/${runId}/export?format=${format}`

export interface TrackRecordStrategy {
  strategy_id: string
  name: string
  index: string
  stop_loss_pct: number | null
  reward_risk: number | null
  trailing_stop: boolean
  backtest: null | {
    passed: boolean
    in_sample: { trades: number | null; win_rate: number | null; return_pct: number | null }
    unseen: { trades: number | null; win_rate: number | null; return_pct: number | null; profit_factor: number | null; max_drawdown_pct: number | null }
  }
  paper: { trades: number; win_rate: number | null; net_pnl: number | null; best: number | null; worst: number | null }
  /** How the strategy decides to buy, in plain words. */
  rule?: string
  /** Its latest closed paper trades, newest first. */
  recent_trades?: TrackRecordTrade[]
}

export interface TrackRecordTrade {
  symbol: string
  quantity: number
  opened_at: string | null
  closed_at: string | null
  entry_price: number
  exit_price: number
  pnl: number
  exit_reason: string
}

export interface TrackRecordResponse {
  research_run: string | null
  strategies: TrackRecordStrategy[]
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => request<T>(path, { signal }),
  post: <T>(path: string, body?: unknown, signal?: AbortSignal) => request<T>(path, { method: 'POST', body, signal }),
  put: <T>(path: string, body?: unknown, signal?: AbortSignal) => request<T>(path, { method: 'PUT', body, signal }),
  patch: <T>(path: string, body?: unknown, signal?: AbortSignal) => request<T>(path, { method: 'PATCH', body, signal }),
  delete: <T>(path: string, signal?: AbortSignal) => request<T>(path, { method: 'DELETE', signal }),

  auth: {
    /**
     * The signed-in user's subscription tier and what it permits.
     *
     * `GET /auth/me/capabilities` returns these **flat**, not nested under a `capabilities` key —
     * `tier` sits alongside `max_active_strategies`, `backtest_years` and the rest. That is the real
     * shape and it is what `resolve_capabilities` produces; a nested shape here would type-check and
     * return `undefined` for every field at runtime.
     *
     * This replaced `api.portal.me()`, which is gone: the backend has **no** `/portal/*` route at
     * all, so it answered 404 and `/portal` silently rendered its Plan tab, strategy list and broker
     * connections permanently empty behind a `if (portal)` guard.
     */
    myCapabilities: () =>
      request<{
        tier: string
        max_active_strategies: number
        live_trading_allowed: boolean
        backtest_allowed: boolean
        backtest_years: number
        builder_allowed: boolean
        custom_strategy_dev_allowed: boolean
        daily_loss_floor: number
        paper_crypto_forex_allowed: boolean
        reentry_squareoff_allowed: boolean
        trailing_sl_allowed: boolean
      }>('/auth/me/capabilities'),
    signup: (data: { email: string; password: string; full_name?: string }) =>
      request<{ access_token: string; user?: { email: string; full_name?: string } }>('/auth/signup', { method: 'POST', body: data }),
    signin: (data: { email: string; password: string }) =>
      request<{ access_token: string; user?: { email: string; full_name?: string } }>('/auth/signin', { method: 'POST', body: data }),
    exchangeOAuth: (data: { access_token: string }) =>
      request<{ access_token: string; user?: { id?: string; email: string; full_name?: string; subscription_tier?: string; is_admin?: boolean } }>('/auth/google', { method: 'POST', body: data }),
    signout: () => request('/auth/signout', { method: 'POST' }),
    me: () => request<{ id: string; email: string; full_name?: string; phone?: string; subscription_tier?: string; is_admin?: boolean; onboarding_completed?: boolean; created_at?: string }>('/auth/me'),
    sendOTP: (data: { email: string; phone?: string }) =>
      request<{ message: string; exists: boolean }>('/auth/send-otp', { method: 'POST', body: data }),
    registerWithOTP: (data: { email: string; password: string; full_name?: string; phone?: string }) =>
      request<{ message: string; user_id: string }>('/auth/register-with-otp', { method: 'POST', body: data }),
    verifyOTP: (data: { email: string; otp: string }) =>
      request<{ access_token: string; user: { id: string; email: string; full_name?: string; phone?: string; subscription_tier?: string }; is_new: boolean }>('/auth/verify-otp', { method: 'POST', body: data }),
    changePassword: (data: { current_password: string; new_password: string }) =>
      request<{ message: string }>('/auth/change-password', { method: 'POST', body: data }),
    forgotPassword: (data: { email: string }) =>
      request<{ message: string }>('/auth/forgot-password', { method: 'POST', body: data }),
  },

  notifications: {
    telegramStatus: () =>
      request<{ configured: boolean; linked: boolean; chat_id_masked?: string; username?: string; linked_at?: string }>('/notifications/telegram/status'),
    telegramLink: () =>
      request<{ url: string; expires_in_seconds: number }>('/notifications/telegram/link', { method: 'POST' }),
    telegramUnlink: () =>
      request<{ unlinked: boolean }>('/notifications/telegram/link', { method: 'DELETE' }),
  },

  subscriptions: {
    plans: () => request<{ plans: { id: string; name: string; tier: string; price: number; features: string[]; most_popular: boolean }[] }>('/subscriptions/plans/'),
    create: (plan: string) => request<{ subscription_id: string; short_url: string; tier: string; key_id: string }>('/subscriptions/create/', { method: 'POST', body: { plan } }),
    mySubscription: () => request<{ subscription: { id: string; tier: string; status: string; razorpay_subscription_id: string; current_period_start: string | null; current_period_end: string | null; trial_end: string | null; created_at: string } | null }>('/subscriptions/me/'),
    cancel: (cancel_at_cycle_end = true) => request<{ status: string; razorpay_subscription_id: string }>('/subscriptions/cancel/', { method: 'POST', body: { cancel_at_cycle_end } }),
  },

  brokers: {
    list: () => request('/brokers/list'),
    metadata: () => request<{ brokers: BrokerMeta[] }>('/brokers/metadata'),
    // Returns both roles. The `/brokers` page renders one card per row and labels the
    // role, so a tenant holding a broker for orders and another for prices sees both,
    // distinguished.
    credentials: () => request<{ credentials: BrokerCred[] }>('/brokers/credentials'),
    saveCredentials: (data: {
      broker: string;
      /** `execution` places orders, `market_data` prices them. Defaults to execution. */
      role?: CredentialRole;
      api_key?: string;
      secret_key?: string;
      client_id?: string;
      client_code?: string;
      access_token?: string;
      additional_params?: Record<string, string>;
    }) => request('/brokers/credentials', { method: 'POST', body: data }),
    // `role` is a query parameter so the path stays compatible with anything written
    // before the execution/market-data split. Defaulted to execution: a caller that does
    // not pass it means the execution credential, which is what it always meant.
    deleteCredentials: (broker: string, role: string = 'execution') =>
      request(`/brokers/credentials/${broker}?role=${encodeURIComponent(role)}`, { method: 'DELETE' }),
    authUrl: (broker: string) => request(`/brokers/${broker}/auth-url`),
    zerodhaLoginUrl: () => request('/brokers/zerodha/login-url'),
    /** Dhan: starts the login and returns the Dhan page to open. */
    dhanLoginUrl: () => request<{ auth_url?: string }>('/brokers/dhan/login-url'),
    /** Dhan: finishes the login with the tokenId Dhan returns to the Brokers page. */
    dhanExchange: (tokenId: string) => request('/brokers/dhan/exchange', { method: 'POST', body: { token_id: tokenId } }),
    zerodhaExchangeRequestToken: (requestToken: string) => request('/brokers/zerodha/exchange-request-token', { method: 'POST', body: { request_token: requestToken } }),
    fyersExchangeCode: (authCode: string) => request('/brokers/fyers/exchange-code', { method: 'POST', body: { auth_code: authCode } }),
    fyersReAuth: () => request('/brokers/fyers/re-auth', { method: 'POST' }),
    reAuth: (broker: string) => request(`/brokers/${broker}/re-auth`, { method: 'POST' }),
    activate: (broker: string, role: string = 'execution') =>
      request('/brokers/activate', { method: 'POST', body: { broker, role } }),
    connections: () => request<{ credentials: BrokerCred[] }>('/brokers/credentials'),
  },

  risk: {
    settings: () => request('/risk/settings'),
    update: (data: Record<string, unknown>) => request('/risk/settings', { method: 'POST', body: data }),
    enableKillSwitch: () => request('/risk/kill-switch/enable', { method: 'POST' }),
    disableKillSwitch: () => request('/risk/kill-switch/disable', { method: 'POST' }),
    killSwitchStatus: () => request('/risk/kill-switch'),
    enableLive: () => request('/risk/live/enable', { method: 'POST', body: { confirm: true } }),
    disableLive: () => request('/risk/live/disable', { method: 'POST' }),
    liveStatus: () => request('/risk/live/status'),
  },

  strategies: {
    list: () => request('/strategies/'),
    // Typed against the real response: 19 built-in strategies, each carrying the four fields the
    // portal's strategy cards render. Declared, because an untyped `request(...)` is `unknown` and
    // every read of it is then an unchecked assumption.
    listBuiltin: () =>
      request<{ strategies: { key: string; name: string; description: string; required_tier: string }[] }>(
        '/strategies/list-builtin',
      ),
    assigned: () => request('/strategies/assigned'),
    create: (data: { name: string; type: string; config: Record<string, unknown> }) =>
      request('/strategies/', { method: 'POST', body: data }),
    update: (id: string, data: Record<string, unknown>) => request(`/strategies/${id}`, { method: 'PUT', body: data }),
    delete: (id: string) => request(`/strategies/${id}`, { method: 'DELETE' }),
  },

  admin: {
    users: {
      list: () => request<{ users: AdminUser[] }>('/admin/users'),
      updateTier: (userId: string, data: { subscription_tier: string }) =>
        request<{ subscription_tier: string; message: string; deactivated_assignments: number }>(
          `/admin/users/${userId}`, { method: 'PATCH', body: data },
        ),
      withBrokers: () => request<{ users: { id: string; email: string; full_name: string; brokers: { broker: string; active: boolean }[]; has_broker: boolean }[] }>('/admin/users/with-brokers'),
    },
    ipWhitelist: {
      list: () => request<{ ips: { id: string; ip_address: string; label: string; created_at: string }[] }>('/admin/ip-whitelist'),
      add: (data: { ip_address: string; label: string }) =>
        request<{ ip: { id: string; ip_address: string; label: string; created_at: string } }>('/admin/ip-whitelist', { method: 'POST', body: data }),
      remove: (id: string) => request<{ deleted: string }>(`/admin/ip-whitelist/${id}`, { method: 'DELETE' }),
    },
    assignments: {
      list: (userId?: string) => request(userId ? `/admin/assignments?user_id=${userId}` : '/admin/assignments'),
      create: (data: { user_id: string; strategy_key: string }) =>
        request('/admin/assignments', { method: 'POST', body: data }),
      remove: (id: string) => request(`/admin/assignments/${id}`, { method: 'DELETE' }),
      batch: (data: { user_ids: string[]; strategy_key: string }) =>
        request<{ created: number; skipped: number; strategy_key: string }>('/admin/assignments/batch', { method: 'POST', body: data }),
      export: () => request<{ assignments: any[]; count: number }>('/admin/assignments/export'),
      import: (entries: { user_id: string; strategy_key: string }[]) =>
        request<{ created: number; skipped: number; errors: any[] }>('/admin/assignments/import', { method: 'POST', body: { entries } }),
    },
    fetch: <T>(path: string) => request<T>('/admin' + path),
    brokers: () => request<{ brokers: AdminBroker[] }>('/admin/brokers'),
    orders: (params?: { user_id?: string; is_paper?: string; symbol?: string; from_date?: string; to_date?: string; limit?: number; offset?: number }) =>
      request<{ orders: AdminOrder[]; count: number }>('/admin/orders' + (params ? '?' + new URLSearchParams(
        Object.fromEntries(Object.entries(params).filter(([_, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]))
      ).toString() : '')),
    broadcastNotify: (data: { title: string; message: string; type?: string; user_ids?: string[] }) =>
      request<{ results: any[]; total: number; success: number; failed: number }>('/admin/broadcast/notify', { method: 'POST', body: data }),
    positions: (user_id?: string) =>
      request<{ positions: any[]; count: number }>(user_id ? `/admin/positions?user_id=${user_id}` : '/admin/positions'),
    auditLog: (params?: { user_id?: string; action?: string; limit?: number; offset?: number }) =>
      request<{ entries: AdminAuditEntry[]; count: number }>('/admin/audit-log' + (params ? '?' + new URLSearchParams(
        Object.fromEntries(Object.entries(params).filter(([_, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]))
      ).toString() : '')),
    stats: () => request<AdminStats>('/admin/stats'),
    risk: () => request<{ settings: AdminRiskSetting[]; count: number }>('/admin/risk'),
    activeBrokers: () => request<{ active_broker_count: number; oauthed_count: number }>('/admin/active-brokers'),
    fyersValidate: () => request<{ results: FyersHealthResult[] }>('/admin/brokers/fyers/validate', { method: 'POST' }),
    fyersReAuth: (credentialId: string) =>
      request<{ auth_url: string; user_id: string }>(`/admin/brokers/fyers/re-auth/${credentialId}`, { method: 'POST' }),
    buyerStrategies: {
      status: () => request<{ strategies: BuyerStrategyStatus[] }>('/buyer-strategies/status'),
      activate: (data: { strategy_id: string; strategy_key: string; index?: string; config?: Record<string, unknown> }) =>
        request<{ message: string; strategy_id: string }>('/buyer-strategies/activate', { method: 'POST', body: data }),
      deactivate: (id: string) =>
        request<{ message: string }>(`/buyer-strategies/deactivate/${id}`, { method: 'POST' }),
      backtest: (data: { strategy_key: string; symbol: string; exchange: string; days: number; initial_capital: number; config?: Record<string, unknown> }) =>
        request<BuyerBacktestResult>('/buyer-strategies/backtest', { method: 'POST', body: { interval: '5m', ...data } }),
      startResearch: () =>
        request<StrategyResearchStatus & { started: boolean }>('/buyer-strategies/research', { method: 'POST' }),
      research: () => request<StrategyResearchResponse>('/buyer-strategies/research'),
      promote: (strategy_ids: string[]) =>
        request<{ promoted: string[]; skipped: string[] }>('/buyer-strategies/research/promote', { method: 'POST', body: { strategy_ids } }),
    },
    admins: {
      list: () => request<{ admins: { id: string; email: string; full_name: string; is_admin: boolean; role: string }[] }>('/admin/admins'),
      create: (data: { email: string; role: string }) =>
        request<{ message: string }>('/admin/admins', { method: 'POST', body: data }),
      updateRole: (userId: string, data: { role: string }) =>
        request<{ message: string }>(`/admin/admins/${userId}`, { method: 'PATCH', body: data }),
      remove: (userId: string) =>
        request<{ message: string }>(`/admin/admins/${userId}`, { method: 'DELETE' }),
    },
    broadcast: {
      recipients: (strategyKey: string) =>
        request<{ recipients: { user_id: string; email: string; full_name: string }[] }>(
          `/admin/broadcast/recipients?strategy_key=${strategyKey}`,
        ),
      send: (data: {
        strategy_key: string; symbol: string; action: string; quantity: number;
        price?: number; exchange?: string; order_type?: string; product?: string;
        reason?: string; paper?: boolean;
      }) => request<{ results: { user_id: string; email: string; success: boolean; broker_order_id: string; message: string; status: string }[]; count: number; paper: boolean }>(
        '/admin/broadcast', { method: 'POST', body: data },
      ),
    },
    strategies: {
      list: () => request<{ strategies: any[] }>('/admin/strategies'),
      create: (data: { key: string; name: string; description?: string; required_tier?: string; category?: string }) =>
        request<{ id: string; key: string; name: string; message: string }>('/admin/strategies', { method: 'POST', body: data }),
      update: (key: string, data: { name?: string; description?: string; required_tier?: string; category?: string }) =>
        request<{ key: string; message: string }>(`/admin/strategies/${key}`, { method: 'PUT', body: data }),
      delete: (key: string) =>
        request<{ message: string }>(`/admin/strategies/${key}`, { method: 'DELETE' }),
    },
    executeTrade: (data: {
      user_id: string; symbol: string; side: string; quantity: number;
      price?: number; exchange?: string; order_type?: string; product?: string;
      trigger_price?: number; instrument_type?: string;
      expiry_date?: string; strike_price?: number; option_type?: string;
    }) => request<{ result: { success?: boolean; message?: string; [k: string]: unknown } }>(
      '/admin/execute-trade', { method: 'POST', body: data },
    ),
  },

  engine: {
    start: (data: { strategy_id: string; broker: string; mode?: string; symbols?: string[] }) =>
      request('/engine/start', { method: 'POST', body: data }),
    stop: (runId: string) => request(`/engine/stop/${runId}`, { method: 'POST' }),
    trade: (data: {
      symbol: string; side: string; quantity: number; price?: number;
      exchange?: string; order_type?: string; product?: string;
      trigger_price?: number; strategy_id?: string;
      instrument_type?: string; strike_price?: number; expiry_date?: string; option_type?: string;
      is_paper?: boolean; source?: string;
    }) => request('/engine/trade', { method: 'POST', body: data }),
    runs: () => request('/engine/runs'),
    orders: (limit?: number) => request(limit ? `/engine/orders?limit=${limit}` : '/engine/orders'),
    cancelOrder: (orderId: string) => request(`/engine/orders/${orderId}/cancel`, { method: 'POST' }),
    modifyOrder: (orderId: string, changes: { quantity?: number; price?: number; trigger_price?: number }) =>
      request(`/engine/orders/${orderId}/modify`, { method: 'POST', body: changes }),
    positions: () => request('/engine/positions'),
    funds: () => request('/engine/funds'),
  },

  paper: {
    status: () => request<{
      engine: { wired: boolean; engine_bridge: boolean; bus_running: boolean; subscribers: number; legacy_star_subscribers: number };
      user_id: string;
    }>('/paper/status'),
    account: () => request<{
      broker: string; initial_capital: number; realised_pnl: number; unrealised_pnl: number;
      daily_pnl: number; current_equity: number; day_start_equity: number; peak_equity: number;
      drawdown_pct: number; day_date: string; updated_at: string;
    }>('/paper/account'),
    positions: () => request<{ positions: any[]; count: number }>('/paper/positions'),
    trades: (limit = 50) => request<{ trades: any[]; count: number }>(`/paper/trades?limit=${limit}`),
    portfolio: () => request<{
      brokers: string[]; open_positions: number; total_positions: number; realised_pnl: number;
      unrealised_pnl: number; daily_pnl: number; current_equity: number; peak_equity: number; drawdown_pct: number;
    }>('/paper/portfolio'),
  },

  ai: {
    desk: (command: string) => request('/ai/desk', { method: 'POST', body: { command } }),
    journal: (lookbackDays = 7) => request(`/ai/journal?lookback_days=${lookbackDays}`),
    journalEntries: () => request('/ai/journal/entries'),
    copilot: (messages: { role: string; content: string }[]) =>
      request<{ response: string }>('/ai/copilot', { method: 'POST', body: { messages } }),
    chat: (messages: { role: string; content: string }[]) =>
      request<{ intent: string; response: string; data: any }>('/ai/chat', { method: 'POST', body: { messages } }),
    buildStrategy: (prompt: string) =>
      request<{ strategy: any; error?: string }>('/ai/build-strategy', { method: 'POST', body: { prompt } }),
  },

  feedback: {
    submit: (data: { category: string; title: string; description: string; metadata?: Record<string, unknown> }) =>
      request<{ ok: boolean; id?: number }>('/feedback', { method: 'POST', body: data }),
    myHistory: () => request<{ feedback: Array<{
      id: number; category: string; title: string; description: string;
      status: string; notes?: string | null; created_at?: string;
    }>; count: number }>('/feedback'),
  },

  analytics: {
    pnl: (period = '1d') => request<{ pnl: any; period: string; broker: string | null }>(`/analytics/pnl?period=${period}`),
    mtm: () => request<{ mtm: number }>('/analytics/mtm'),
  },

  market: {
    optionChain: (symbol: string, expiry = '') =>
      request(`/marketdata/option-chain?symbol=${symbol}${expiry ? `&expiry=${expiry}` : ''}`),
    status: () => request('/market/status'),
  },

  marketdata: {
    startSimulator: () => request('/marketdata/simulator/start', { method: 'POST' }),
    stopSimulator: () => request('/marketdata/simulator/stop', { method: 'POST' }),
    startFeed: () => request('/marketdata/feed/start', { method: 'POST' }),
    stopFeed: () => request('/marketdata/feed/stop', { method: 'POST' }),
    symbols: () => request('/marketdata/symbols'),
    watchlist: () => request('/marketdata/watchlist'),
    quote: (symbols: string[]) => request(`/marketdata/quote?symbols=${encodeURIComponent(symbols.join(','))}`),
    optionChain: (symbol: string) => request(`/marketdata/option-chain?symbol=${symbol}`),
    historical: (symbol: string, interval = '15m', days = 7) =>
      request(`/marketdata/historical?symbol=${symbol}&interval=${interval}&days=${days}`),
  },

  alerts: {
    list: () => request<{ alerts: Alert[] }>('/alerts/'),
    create: (data: { symbol: string; condition: string; target_price: number; note?: string }) =>
      request<Alert>('/alerts/', { method: 'POST', body: data }),
    remove: (id: string) => request(`/alerts/${id}`, { method: 'DELETE' }),
    toggle: (id: string) => request<{ is_active: boolean }>(`/alerts/${id}/toggle`, { method: 'POST' }),
    getNotificationPrefs: () => request<{ channels: string[] }>('/alerts/notification-prefs'),
    updateNotificationPrefs: (channels: string[]) =>
      request('/alerts/notification-prefs', { method: 'PUT', body: { channels } }),
  },

  journal: {
    addOrderNote: (orderId: string, data: { note: string; tags?: string[] }) =>
      request(`/engine/orders/${orderId}/note`, { method: 'POST', body: data }),
    getOrderNotes: () => request<{ notes: JournalNote[] }>('/engine/orders/notes'),
  },

  tradingview: {
    webhook: (data: Record<string, unknown>) => request('/tradingview/webhook', { method: 'POST', body: data }),
  },

  backtest: {
    list: () => request('/backtests/'),
    get: (runId: string) => request(`/backtests/${runId}`),
    run: <T,>(data: Record<string, unknown>) => request<T>('/backtests/run', { method: 'POST', body: data }),
    runV3: <T,>(data: {
      strategy_id: string; symbol?: string; exchange?: string; interval?: string; days?: number;
      initial_capital?: number; speed?: string; risk_enabled?: boolean; close_positions_on_end?: boolean;
      slippage_pct?: number; latency_candles?: number; partial_fill_probability?: number; seed?: number;
      cost?: Record<string, unknown>;
    }) => request<T>('/backtests/run-v3', { method: 'POST', body: data }),
    strategies: () => request('/backtests/strategies'),
    optimize: <T,>(data: {
      strategy_type: string; params?: Record<string, unknown>; method?: string;
      param_ranges?: Record<string, (string | number)[]>; metric?: string;
      windows?: number; monte_carlo_paths?: number; max_combos?: number;
      symbol?: string; exchange?: string; interval?: string; days?: number; initial_capital?: number;
    }) => request<T>('/backtests/optimize', { method: 'POST', body: data }),
    getOptimize: (runId: string) => request(`/backtests/optimize/${runId}`),
    compare: <T,>(runIds: string[]) => request<T>('/backtests/compare', { method: 'POST', body: { run_ids: runIds } }),
    exportJson: (runId: string) => request<string>(`/backtests/${runId}/export?format=json`),
    exportCsv: (runId: string) => request<string>(`/backtests/${runId}/export?format=csv`),
    exportPdf: (runId: string) => request<string>(`/backtests/${runId}/export?format=pdf`),
    deployToPaper: (runId: string) =>
      request<{ status: string; mode: string; strategy_id: string }>(`/backtests/${runId}/deploy-to-paper`, { method: 'POST' }),
    shareToken: (runId: string) =>
      request<{ token: string; url: string }>(`/backtests/${runId}/share-token`),
    candles: (symbol: string, interval: string, days = 60) =>
      request(`/backtests/candles/${encodeURIComponent(symbol)}/${encodeURIComponent(interval)}?days=${days}`),
    corporateActions: (symbol = '') =>
      request(symbol ? `/backtests/corporate-actions?symbol=${encodeURIComponent(symbol)}` : '/backtests/corporate-actions'),
    addCorporateAction: (data: {
      symbol: string; ex_date: string; action: string; ratio?: string; dividend_amount?: number; record_date?: string;
    }) => request('/backtests/corporate-actions', { method: 'POST', body: data }),
  },

  builder: {
    blocks: (category?: string) => request(category ? `/builder/blocks?category=${category}` : '/builder/blocks'),
    categories: () => request('/builder/blocks/categories'),
    getBlock: (blockType: string) => request(`/builder/blocks/${blockType}`),
    create: (data: { name?: string; description?: string; template?: string }) =>
      request('/builder/strategies', { method: 'POST', body: data }),
    list: (status?: string) => request(status ? `/builder/strategies?status=${status}` : '/builder/strategies'),
    get: (id: string) => request(`/builder/strategies/${id}`),
    update: (id: string, data: Record<string, unknown>) => request(`/builder/strategies/${id}`, { method: 'PUT', body: data }),
    delete: (id: string) => request(`/builder/strategies/${id}`, { method: 'DELETE' }),
    compile: (id: string) => request(`/builder/strategies/${id}/compile`, { method: 'POST' }),
    validate: (id: string) => request(`/builder/strategies/${id}/validate`, { method: 'POST' }),
    preview: (id: string) => request(`/builder/strategies/${id}/preview`),
    publish: (id: string) => request(`/builder/strategies/${id}/publish`, { method: 'POST' }),
    archive: (id: string) => request(`/builder/strategies/${id}/archive`, { method: 'POST' }),
    clone: (id: string) => request(`/builder/strategies/${id}/clone`, { method: 'POST' }),
    rollback: (id: string, version: number) => request(`/builder/strategies/${id}/rollback/${version}`, { method: 'POST' }),
    versions: (id: string) => request(`/builder/strategies/${id}/versions`),
    ready: (id: string) => request(`/builder/strategies/${id}/ready`, { method: 'POST' }),
    deploy: (id: string, data: {
      symbol?: string; interval?: string; mode?: string; broker?: string; account?: string;
      confirm_live?: boolean;
      capital?: number;
      risk?: { max_position_size?: number; max_daily_loss?: number; risk_per_trade?: number; stop_loss_pct?: number; target_pct?: number };
      schedule?: { trading_days?: string[]; start_time?: string; end_time?: string; timezone?: string };
    }) => request(`/builder/strategies/${id}/deploy`, { method: 'POST', body: data }),
    score: (id: string) => request(`/builder/strategies/${id}/score`),
    logs: (id: string, limit?: number) => request(`/builder/strategies/${id}/logs${limit ? `?limit=${limit}` : ''}`),
    compare: (id: string, from_version: number, to_version: number) =>
      request(`/builder/strategies/${id}/compare?from_version=${from_version}&to_version=${to_version}`),
    dashboard: () => request(`/builder/dashboard`),
    start: (id: string, symbol = 'NIFTY', interval = '15m', mode = 'paper') =>
      request(`/builder/strategies/${id}/start`, { method: 'POST', body: { symbol, interval, mode } }),
    stop: (id: string) => request(`/builder/strategies/${id}/stop`, { method: 'POST' }),
    templates: () => request('/builder/templates'),
    getTemplate: (key: string) => request(`/builder/templates/${key}`),
    import: (data: Record<string, unknown>) => request('/builder/import', { method: 'POST', body: data }),
    export: (id: string, format?: string) => request(`/builder/strategies/${id}/export${format ? `?format=${format}` : ''}`),
  },

  // ── Auto Trading runtime v1.0 ─────────────────────────────────────────
  runtime: {
    deploy: (id: string, data: {
      symbol?: string; exchange?: string; interval?: string; timeframes?: string[];
      mode?: string; is_paper?: boolean; broker?: string; account?: string; confirm_live?: boolean;
      trigger?: string; warmup?: boolean; quantity?: number;
      max_positions?: number; max_risk_per_trade?: number; max_daily_trades?: number;
      variables?: Record<string, unknown>;
    }) => request(`/runtime/deploy`, { method: 'POST', body: { strategy_id: id, ...data } }),
    status: (id: string) => request(`/runtime/${id}/status`),
    strategies: () => request(`/runtime/strategies`),
    accounts: () => request(`/runtime/accounts`),
    health: () => request(`/runtime/health`),
    stop: (id: string) => request(`/runtime/${id}/stop`, { method: 'POST' }),
    pause: (id: string) => request(`/runtime/${id}/pause`, { method: 'POST' }),
    resume: (id: string) => request(`/runtime/${id}/resume`, { method: 'POST' }),
    restart: (id: string) => request(`/runtime/${id}/restart`, { method: 'POST' }),
    evaluate: (id: string) => request(`/runtime/${id}/evaluate`, { method: 'POST' }),
    reconcile: (id: string) => request(`/runtime/${id}/reconcile`, { method: 'POST' }),
    emergencyStop: (id?: string, reason = 'Kill switch from dashboard') =>
      id
        ? request(`/runtime/${id}/emergency-stop`, { method: 'POST', body: { reason } })
        : request(`/runtime/emergency`, { method: 'POST', body: { reason } }),
    release: () => request(`/runtime/emergency/release`, { method: 'POST' }),
    pauseAll: () => request(`/runtime/pause-all`, { method: 'POST' }),
  },

  userStrategies: {
    list: (statusFilter?: string) =>
      request(statusFilter ? `/user-strategies/?status_filter=${statusFilter}` : '/user-strategies/'),
    create: (data: Record<string, unknown>) => request('/user-strategies/', { method: 'POST', body: data }),
    get: (id: string) => request(`/user-strategies/${id}`),
    update: (id: string, data: Record<string, unknown>) => request(`/user-strategies/${id}`, { method: 'PATCH', body: data }),
    delete: (id: string) => request(`/user-strategies/${id}`, { method: 'DELETE' }),
    deploy: (id: string, mode: string) => request(`/user-strategies/${id}/deploy`, { method: 'POST', body: { mode } }),
    activity: (id: string) => request(`/user-strategies/${id}/activity`),
  },

  squareoff: {
    config: () => request<{ config: { enabled: boolean; time: string; days: number[] } }>('/engine/squareoff/config'),
    setConfig: (data: { enabled: boolean; time: string; days: number[] }) =>
      request('/engine/squareoff/config', { method: 'POST', body: data }),
    run: () => request('/engine/squareoff/run', { method: 'POST' }),
  },

  multiLeg: {
    list: () => request('/strategies/multi-leg/strategies'),
    get: (id: string) => request(`/strategies/multi-leg/strategies/${id}`),
    create: (data: { name: string; description?: string; underlying?: string; expiry?: string; legs: { action: string; symbol: string; quantity: number; exchange?: string; order_type?: string; product?: string; price?: number; instrument_type?: string; strike_price?: number; expiry_date?: string; option_type?: string }[] }) =>
      request('/strategies/multi-leg/strategies', { method: 'POST', body: data }),
    delete: (id: string) => request(`/strategies/multi-leg/strategies/${id}`, { method: 'DELETE' }),
    place: (strategyId: string, broker?: string) =>
      request(`/strategies/multi-leg/strategies/${strategyId}/place`, { method: 'POST', body: { strategy_id: strategyId, broker: broker || 'fyers' } }),
  },

  marginEstimate: (data: { index_symbol: string; legs: Record<string, unknown>[]; broker?: string }) =>
    request<MarginEstimateResponse>('/margin-estimate/', { method: 'POST', body: data }),

  trackRecord: () => request<TrackRecordResponse>('/track-record'),
  forwardTests: {
    // `GET /forward-tests/` answers `{ items: ForwardTestItem[] }` — `ForwardTestListResponse`
    // in `routes/v1_forward.py`. It was typed as a bare array, which is what let
    // `/forward-test` hand the envelope to a `useState<ForwardTestItem[]>` and then call
    // `.map` on an object. The type is the fix; the page's unwrap is belt and braces.
    list: () => request<{ items: ForwardTestItem[] }>('/forward-tests/'),
    get: (ftId: string) => request<ForwardTestStatus>(`/forward-tests/${ftId}`),
    create: (data: { backtest_run_id: string; strategy_id: string; symbol?: string; interval?: string; initial_capital?: number; max_duration_hours?: number; deviation_threshold_pct?: number }) =>
      request<ForwardTestItem>('/forward-tests/', { method: 'POST', body: data }),
    start: (ftId: string) => request<ForwardTestStatus>(`/forward-tests/${ftId}/start`, { method: 'POST' }),
    stop: (ftId: string) => request<ForwardTestStatus>(`/forward-tests/${ftId}/stop`, { method: 'POST' }),
    compare: (ftId: string) => request<Record<string, unknown>>(`/forward-tests/${ftId}/compare`),
  },

  events: {
    stream: () => `${API_BASE}/events/stream`,
  },
}

// ── Helpers ──────────────────────────────────────────────────────────────────

/** Map credentials from /brokers/credentials to BrokerConnection-style shape. */
export function connectionsFromCredentials(creds: BrokerCred[]): Array<{
  broker: string
  status: string
  is_live: boolean
  broker_user_id?: string | null
  token_expires_at?: string | null
}> {
  return creds.map(c => ({
    broker: c.broker,
    status: c.is_active ? 'active' : 'revoked',
    is_live: !!c.token_expires_at,
    token_expires_at: c.token_expires_at ?? null,
  }))
}
