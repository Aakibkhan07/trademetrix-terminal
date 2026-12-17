'use client'

import { useState, useEffect } from 'react'
import { useRouter } from 'next/navigation'
import { useAuth } from '@/lib/auth-context'
import { api } from '@/lib/api'
import { track } from '@/lib/analytics'
import Logo from '@/components/logo'

export default function AuthPage() {
  const router = useRouter()
  const { signin, signup, user, isAdmin, loading: authLoading } = useAuth()
  const [authMode, setAuthMode] = useState<'password' | 'otp'>('password')
  const [mode, setMode] = useState<'login' | 'signup' | 'forgot'>('login')
  const [email, setEmail] = useState('')
  const [otpEmail, setOtpEmail] = useState('')
  const [password, setPassword] = useState('')
  const [fullName, setFullName] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [success, setSuccess] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [validEmail, setValidEmail] = useState(true)
  const [validPassword, setValidPassword] = useState(true)
  const [focusedField, setFocusedField] = useState<string | null>(null)

  const [otpStep, setOtpStep] = useState<'email' | 'register' | 'verify'>('email')
  const [otp, setOtp] = useState(['', '', '', '', '', ''])
  const [otpPassword, setOtpPassword] = useState('')
  const [otpName, setOtpName] = useState('')
  const [otpPhone, setOtpPhone] = useState('')
  const [otpUserExists, setOtpUserExists] = useState<boolean | null>(null)
  const [resendTimer, setResendTimer] = useState(0)

  useEffect(() => {
    if (resendTimer <= 0) return
    const t = setInterval(() => setResendTimer(p => p - 1), 1000)
    return () => clearInterval(t)
  }, [resendTimer])


  const isValidEmail = (v: string) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v)
  // Two different questions that shared one function.
  //
  // `isValidPassword` gates the **login** form, and a length floor belongs nowhere near it:
  // accounts created before the policy tightened must still be able to sign in, so raising it here
  // is a lockout rather than a fix.
  //
  // `passwordPolicyError` is the **signup** policy, mirroring the server's `_validate_password` and
  // `_validate_otp_signup_password` exactly. The form previously said "min 6 chars" and enforced 6,
  // so a user could satisfy it and still be rejected by the API for lacking an uppercase letter they
  // had never been asked for.
  const isValidPassword = (v: string) => v.length >= 6

  const passwordPolicyError = (v: string): string | null => {
    if (v.length < 8) return 'Password must be at least 8 characters long'
    if (!/[A-Z]/.test(v)) return 'Password must contain at least one uppercase letter'
    if (!/[a-z]/.test(v)) return 'Password must contain at least one lowercase letter'
    if (!/[0-9]/.test(v)) return 'Password must contain at least one digit'
    if (!/[^A-Za-z0-9]/.test(v)) return 'Password must contain at least one special character'
    return null
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setSuccess('')
    // Whether this attempt succeeded. The token cleanup in `finally` must only run on the
    // failure path — see the long comment there before changing anything about it.
    let signedIn = false

    if (mode === 'forgot') {
      if (!isValidEmail(email)) { setValidEmail(false); return }
      setLoading(true)
      try {
        const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/auth/forgot-password`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email }),
        })
        const body = await res.json()
        setSuccess(body.message || 'Password reset link sent to your email')
      } catch {
        setSuccess('If that email is registered, a password reset link has been sent')
      } finally {
        setLoading(false)
      }
      return
    }

    if (!isValidEmail(email)) { setValidEmail(false); return }
    if (mode === 'signup') {
      // The server owns this policy; saying so before the round trip beats after it.
      const pwErr = passwordPolicyError(password)
      if (pwErr) { setError(pwErr); return }
    } else if (!isValidPassword(password)) { setValidPassword(false); return }

    setLoading(true)
    try {
      if (mode === 'signup') {
        if (!fullName.trim()) { setError('Full name is required'); setLoading(false); return }
        await signup(email, password, fullName)
        track('signup')
        router.push('/onboarding')
      } else {
        await signin(email, password)
        signedIn = true
        track('login')
        const me = await api.auth.me().catch(() => null) as { is_admin?: boolean } | null
        if (me?.is_admin) {
          router.push('/dashboard')
        } else {
          router.push('/live')
        }
      }
     } catch (err: unknown) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        setError('Request timed out — server slow or unreachable. Please try again.')
      } else {
        setError(err instanceof Error ? err.message : 'Authentication failed')
      }
    } finally {
      setLoading(false)
      // Clear the stored token only when the attempt FAILED.
      //
      // This used to run unconditionally, so it also ran after a *successful* sign-in —
      // deleting the `tm_auth_token` that `signin()` had written a moment earlier. The session
      // still looked correct, because `signin` had also set `user` in React state and the
      // httponly `tm_session` cookie was valid. But `lib/auth-context.tsx` decides whether to
      // restore a session on load purely by looking for that localStorage key:
      //
      //     const saved = localStorage.getItem('tm_auth_token')
      //     if (saved) fetchUser(); else setLoading(false)
      //
      // With the key always absent, `fetchUser` never ran, `user` stayed null, and
      // `AppLayout` redirected to /auth — on **every full page load**: a refresh, a new tab, a
      // shared link, or a pasted URL. Every API call returned 200 throughout, because the
      // cookie was fine; only the client's own restore path was broken.
      //
      // Hence the symptom was "logged out again" with no failed request anywhere to explain it,
      // and the API logs looked healthy. Found by driving a real browser: log in, watch it land
      // correctly, then load a fresh URL and watch it bounce back to /auth.
      if (!signedIn && typeof window !== 'undefined') {
        window.localStorage.removeItem('tm_auth_expiry')
        window.localStorage.removeItem('tm_auth_token')
      }
    }
  }

  const handleGoogleSignIn = () => {
    setError('')
    const base = process.env.NEXT_PUBLIC_SUPABASE_URL
    if (!base) { setError('Google sign-in is not configured'); return }
    const redirectTo = encodeURIComponent(`${window.location.origin}/auth/callback`)
    window.location.href = `${base}/auth/v1/authorize?provider=google&redirect_to=${redirectTo}`
  }

  const handleSendOTP = async () => {
    if (!isValidEmail(otpEmail)) { setError('Enter a valid email'); return }
    setError(''); setLoading(true)
    try {
      const res = await api.auth.sendOTP({ email: otpEmail })
      setOtpUserExists(res.exists)
      if (res.exists) {
        setOtpStep('verify')
        setResendTimer(30)
      } else {
        setOtpStep('register')
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to send OTP')
    } finally {
      setLoading(false)
    }
  }

  const handleOtpRegister = async () => {
    if (!otpEmail) { setError('Email is required'); return }
    // Registration, so the full policy applies. This posts to /auth/register-with-otp,
    // which has enforced 8 characters plus four character classes all along.
    const otpPwErr = passwordPolicyError(otpPassword)
    if (otpPwErr) { setError(otpPwErr); return }
    setError(''); setLoading(true)
    try {
      await api.auth.registerWithOTP({ email: otpEmail, password: otpPassword, full_name: otpName || undefined, phone: otpPhone || undefined })
      setOtpStep('verify')
      setResendTimer(30)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Registration failed')
    } finally {
      setLoading(false)
    }
  }

  const handleVerifyOTP = async () => {
    const entered = otp.join('')
    if (entered.length !== 6) { setError('Enter the full 6-digit code'); return }
    setError(''); setLoading(true)
    try {
      const res = await api.auth.verifyOTP({ email: otpEmail, otp: entered })
      if (res.is_new) {
        track('signup')
        router.push('/onboarding')
      } else {
        track('login')
        router.push('/dashboard')
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Invalid OTP')
    } finally {
      setLoading(false)
    }
  }

  const handleResend = async () => {
    if (resendTimer > 0) return
    setError(''); setLoading(true)
    try {
      await api.auth.sendOTP({ email: otpEmail })
      setResendTimer(30)
      setOtp(['', '', '', '', '', ''])
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to resend')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (email && !isValidEmail(email)) setValidEmail(false)
    else setValidEmail(true)
  }, [email])

  useEffect(() => {
    if (password && !isValidPassword(password)) setValidPassword(false)
    else setValidPassword(true)
  }, [password])

  const switchPwdMode = (m: 'login' | 'signup' | 'forgot') => {
    setMode(m); setError(''); setSuccess('')
  }

  return (
    <div className="auth-root" style={{
      display: 'flex', minHeight: '100vh',
      background: 'var(--bg)',
      position: 'relative', overflow: 'hidden',
    }}>
      {/* Animated background */}
      <div style={{
        position: 'fixed', inset: 0, pointerEvents: 'none', zIndex: 0,
        background: `
          radial-gradient(700px 520px at 12% 0%, rgba(255, 122, 0, 0.10), transparent 70%),
          radial-gradient(600px 480px at 100% 100%, rgba(230, 180, 60, 0.08), transparent 70%)
        `,
      }} />

      {/* Left: Hero */}
      <div className="auth-hero" style={{
        flex: 1, display: 'flex', flexDirection: 'column',
        justifyContent: 'center', padding: '0 80px',
        position: 'relative', zIndex: 1,
        minWidth: 0,
      }}>
        <div>
          <h1 className="auth-hero-title" style={{
            fontWeight: 700,
            fontSize: 50, lineHeight: 1.15, margin: '0 0 16px',
            color: 'var(--text)',
          }}>
            Trade options
            <br />
            <span style={{
              background: 'var(--gradient-primary)',
              WebkitBackgroundClip: 'text',
              WebkitTextFillColor: 'transparent',
            }}>by rules, not emotions</span>
          </h1>
          <p className="auth-hero-copy" style={{
            color: 'var(--text-sub)', fontSize: 18, lineHeight: 1.6,
            margin: '0 0 32px', maxWidth: 440,
          }}>
            Ready strategies for Nifty and Sensex options, each with its entry,
            stop loss and target written down. Test them on past data, then run them
            in paper mode on live prices before a single real rupee is at stake.
          </p>
          <div className="auth-hero-features" style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
            {['14 ready strategies', 'Backtests in seconds', 'Paper trading on live prices', '11 Indian brokers'].map((feature) => (
              <div key={feature} style={{
                display: 'flex', alignItems: 'center', gap: 6,
                padding: '4px 12px', borderRadius: 999,
                border: '1px solid var(--border)',
                background: 'var(--panel)',
                fontSize: 14, color: 'var(--text-sub)',
              }}>
                <span style={{ color: 'var(--gold)', fontSize: 15 }}>◆</span>
                {feature}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Right: Auth Card */}
      <div className="auth-card-col" style={{
        width: 440, display: 'flex', alignItems: 'center',
        padding: '0 40px', position: 'relative', zIndex: 1,
      }}>
        <div className="auth-card" style={{
          width: '100%',
          background: '#0a0a0a',
          border: '1px solid var(--border-2)',
          boxShadow: '0 24px 80px rgba(0, 0, 0, 0.9), inset 0 1px 0 rgba(246, 210, 122, 0.08)',
          borderRadius: 18,
          padding: 40,
        }}>
          {/* Auth method tabs */}
          <div style={{
            display: 'flex', gap: 0, marginBottom: 28,
            background: 'var(--bg-tertiary)', borderRadius: 8, padding: 3,
          }}>
            {(['password', 'otp'] as const).map(tab => (
              <button
                key={tab}
                onClick={() => { setAuthMode(tab); setError(''); setSuccess(''); setOtpStep('email'); setOtp(['', '', '', '', '', '']) }}
                style={{
                  flex: 1, padding: '8px 0', border: 'none', borderRadius: 6,
                  background: authMode === tab ? 'var(--gold-dim)' : 'transparent',
                  color: authMode === tab ? 'var(--gold-light)' : 'var(--text-sub)',
                  fontSize: 14, fontWeight: 600, cursor: 'pointer',
                  transition: 'all 0.15s',
                }}
              >
                {tab === 'password' ? 'Password' : 'OTP'}
              </button>
            ))}
          </div>

          {/* Logo + Title */}
          <div style={{ textAlign: 'center', marginBottom: 28 }}>
            <div style={{ margin: '0 auto 16px', width: 48, height: 48 }}>
              <Logo size={48} />
            </div>

            {authMode === 'password' ? (
              <>
                <h2 style={{ fontWeight: 700, fontSize: 24, margin: '0 0 4px', color: 'var(--text)' }}>
                  {mode === 'login' ? 'Welcome back' : mode === 'signup' ? 'Create account' : 'Reset password'}
                </h2>
                <p style={{ color: 'var(--text-sub)', fontSize: 16, margin: 0 }}>
                  {mode === 'login' ? 'Sign in to your TradeMetrix terminal' :
                   mode === 'signup' ? 'Set up your account in a minute' :
                   'Enter your email to receive a reset link'}
                </p>
              </>
            ) : (
              <>
                <h2 style={{ fontWeight: 700, fontSize: 24, margin: '0 0 4px', color: 'var(--text)' }}>
                  {otpStep === 'email' ? 'Sign in with OTP' :
                   otpStep === 'register' ? 'Create account' :
                   'Check your email'}
                </h2>
                <p style={{ color: 'var(--text-sub)', fontSize: 16, margin: 0 }}>
                  {otpStep === 'email' ? 'Enter your email to receive a one-time code' :
                   otpStep === 'register' ? 'Set up your account to continue' :
                   `We sent a 6-digit code to ${otpEmail}`}
                </p>
              </>
            )}
          </div>

          {authMode === 'password' ? (
            <form onSubmit={handleSubmit}>
              {mode === 'signup' && (
                <div style={{ marginBottom: 16 }}>
                  <label style={{
                    fontSize: 13, fontWeight: 600, color: focusedField === 'name' ? 'var(--violet)' : 'var(--text-sub)',
                    marginBottom: 6, display: 'block', transition: 'color 150ms ease',
                  }}>Full Name</label>
                  <input type="text" placeholder="Your full name" value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    onFocus={() => setFocusedField('name')}
                    onBlur={() => setFocusedField(null)}
                    style={{
                      width: '100%', height: 44, padding: '0 14px',
                      background: 'var(--bg-tertiary)',
                      border: `1px solid ${error && !fullName.trim() ? 'var(--red-dim)' : focusedField === 'name' ? 'var(--violet-dim)' : 'var(--border)'}`,
                      borderRadius: 8, color: 'var(--text)', fontSize: 16,
                      outline: 'none', transition: 'border-color 150ms ease, box-shadow 150ms ease',
                      boxShadow: focusedField === 'name' ? '0 0 0 3px var(--violet-dim)' : 'none',
                    }} />
                </div>
              )}
              <div style={{ marginBottom: mode === 'login' ? 12 : 16 }}>
                <label style={{
                  fontSize: 13, fontWeight: 600, color: focusedField === 'email' ? 'var(--violet)' : 'var(--text-sub)',
                  marginBottom: 6, display: 'block', transition: 'color 150ms ease',
                }}>Email Address</label>
                <input type="email" placeholder="you@example.com" value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  onFocus={() => setFocusedField('email')}
                  onBlur={() => setFocusedField(null)}
                  style={{
                    width: '100%', height: 44, padding: '0 14px',
                    background: 'var(--bg-tertiary)',
                    border: `1px solid ${!validEmail && email ? 'var(--red-dim)' : focusedField === 'email' ? 'var(--violet-dim)' : 'var(--border)'}`,
                    borderRadius: 8, color: 'var(--text)', fontSize: 16,
                    outline: 'none', transition: 'border-color 150ms ease, box-shadow 150ms ease',
                    boxShadow: focusedField === 'email' ? '0 0 0 3px var(--violet-dim)' : 'none',
                  }} />
                {!validEmail && email && (
                  <p style={{ color: 'var(--text-red)', fontSize: 13, margin: '4px 0 0' }}>Invalid email format</p>
                )}
              </div>

              {mode !== 'forgot' && (
                <div style={{ marginBottom: mode === 'login' ? 4 : 16 }}>
                  <label style={{
                    fontSize: 13, fontWeight: 600, color: focusedField === 'password' ? 'var(--violet)' : 'var(--text-sub)',
                    marginBottom: 6, display: 'block', transition: 'color 150ms ease',
                  }}>Password</label>
                  <div style={{ position: 'relative' }}>
                    <input type={showPassword ? 'text' : 'password'} placeholder={mode === 'signup'
                      ? 'Min. 8 characters, with upper, lower, digit and symbol'
                      : 'Your password'} value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      onFocus={() => setFocusedField('password')}
                      onBlur={() => setFocusedField(null)}
                      style={{
                        width: '100%', height: 44, padding: '0 40px 0 14px',
                        background: 'var(--bg-tertiary)',
                        border: `1px solid ${!validPassword && password ? 'var(--red-dim)' : focusedField === 'password' ? 'var(--violet-dim)' : 'var(--border)'}`,
                        borderRadius: 8, color: 'var(--text)', fontSize: 16,
                        outline: 'none', transition: 'border-color 150ms ease, box-shadow 150ms ease',
                        boxShadow: focusedField === 'password' ? '0 0 0 3px var(--violet-dim)' : 'none',
                      }} />
                    <button type="button" onClick={() => setShowPassword(!showPassword)}
                      style={{
                        position: 'absolute', right: 10, top: '50%', transform: 'translateY(-50%)',
                        background: 'none', border: 'none', color: 'var(--text-faint)', cursor: 'pointer',
                        fontSize: 16, padding: 4,
                      }}>
                      {showPassword ? 'Hide' : 'Show'}
                    </button>
                  </div>
                  {!validPassword && password && (
                    <p style={{ color: 'var(--text-red)', fontSize: 13, margin: '4px 0 0' }}>Minimum 6 characters</p>
                  )}
                </div>
              )}

              {mode === 'login' && (
                <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 20 }}>
                  <button type="button" onClick={() => { switchPwdMode('forgot'); setError(''); setSuccess('') }}
                    style={{
                      background: 'none', border: 'none', color: 'var(--text-sub)', fontSize: 14,
                      cursor: 'pointer', padding: 0, transition: 'color 150ms ease',
                    }}
                    onMouseEnter={e => { e.currentTarget.style.color = 'var(--violet)' }}
                    onMouseLeave={e => { e.currentTarget.style.color = 'var(--text-sub)' }}>
                    Forgot password?
                  </button>
                </div>
              )}

              {error && (
                <div style={{
                  background: 'var(--red-dim)', border: '1px solid var(--red-dim)',
                  borderRadius: 8, padding: '10px 14px', marginBottom: 16,
                }}>
                  <p style={{ color: 'var(--text-red)', fontSize: 14, margin: 0 }}>{error}</p>
                </div>
              )}
              {success && (
                <div style={{
                  background: 'var(--green-dim)', border: '1px solid var(--green-dim)',
                  borderRadius: 8, padding: '10px 14px', marginBottom: 16,
                }}>
                  <p style={{ color: 'var(--text-green)', fontSize: 14, margin: 0 }}>{success}</p>
                </div>
              )}

              <button type="submit" disabled={loading}
                style={{
                  width: '100%', height: 44,
                  background: loading ? 'var(--violet-dim)' : 'var(--gradient-primary)',
                  border: 'none', borderRadius: 8, color: 'var(--text-inverse)', fontSize: 'var(--text-xs)', fontWeight: 600,
                  cursor: loading ? 'default' : 'pointer', transition: 'all var(--transition-fast)',
                }}
                onMouseEnter={e => { if (!loading) e.currentTarget.style.boxShadow = '0 0 24px var(--violet-dim)' }}
                onMouseLeave={e => { e.currentTarget.style.boxShadow = 'none' }}>
                {loading ? (
                  <span style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8 }}>
                    <span style={{
                      width: 14, height: 14, borderRadius: '50%', border: '2px solid rgba(255,255,255,0.3)',
                      borderTopColor: 'var(--text-inverse)', display: 'inline-block', animation: 'spin var(--spinner-speed) linear infinite',
                    }} />
                    Processing...
                  </span>
                ) : (
                  mode === 'login' ? 'Sign In' : mode === 'signup' ? 'Create Account' : 'Send Reset Link'
                )}
              </button>
              {mode !== 'forgot' && (
                <>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 12, margin: '16px 0' }}>
                    <div style={{ flex: 1, height: 1, background: 'var(--border)' }} />
                    <span style={{ fontSize: 13, color: 'var(--text-faint)', letterSpacing: 1 }}>OR</span>
                    <div style={{ flex: 1, height: 1, background: 'var(--border)' }} />
                  </div>
                  <button
                    type="button"
                    onClick={handleGoogleSignIn}
                    disabled={loading}
                    style={{
                      width: '100%', padding: '12px 16px', borderRadius: 8, cursor: loading ? 'not-allowed' : 'pointer',
                      display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 10,
                      background: '#ffffff', color: '#1f1f1f', border: '1px solid #dadce0',
                      fontSize: 16, fontWeight: 600, fontFamily: 'inherit',
                    }}>
                    <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
                      <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"/>
                      <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"/>
                      <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"/>
                      <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"/>
                    </svg>
                    {mode === 'login' ? 'Continue with Google' : 'Sign up with Google'}
                  </button>
                </>
              )}
            </form>
          ) : (
            /* OTP Auth Flow */
            <div>
              {otpStep === 'email' && (
                <div>
                  <div style={{ marginBottom: 20 }}>
                    <label style={{
                      fontSize: 13, fontWeight: 600,
                      color: focusedField === 'otp-email' ? 'var(--violet)' : 'var(--text-sub)',
                      marginBottom: 6, display: 'block', transition: 'color 150ms ease',
                    }}>Email Address</label>
                    <input type="email" placeholder="you@example.com" value={otpEmail}
                      onChange={(e) => setOtpEmail(e.target.value)}
                      onFocus={() => setFocusedField('otp-email')}
                      onBlur={() => setFocusedField(null)}
                      style={{
                        width: '100%', height: 44, padding: '0 14px',
                        background: 'var(--bg-tertiary)',
                        border: `1px solid ${focusedField === 'otp-email' ? 'var(--violet-dim)' : 'var(--border)'}`,
                        borderRadius: 8, color: 'var(--text)', fontSize: 16,
                        outline: 'none', transition: 'border-color 150ms ease, box-shadow 150ms ease',
                        boxShadow: focusedField === 'otp-email' ? '0 0 0 3px var(--violet-dim)' : 'none',
                      }} />
                  </div>
                  <button onClick={handleSendOTP} disabled={loading || !otpEmail}
                    style={{
                      width: '100%', height: 44,
                      background: loading ? 'var(--violet-dim)' : 'var(--gradient-primary)',
                      border: 'none', borderRadius: 8, color: 'var(--text-inverse)', fontSize: 'var(--text-xs)', fontWeight: 600,
                      cursor: loading || !otpEmail ? 'default' : 'pointer', transition: 'all var(--transition-fast)',
                    }}
                    onMouseEnter={e => { if (!loading) e.currentTarget.style.boxShadow = '0 0 24px var(--violet-dim)' }}
                    onMouseLeave={e => { e.currentTarget.style.boxShadow = 'none' }}>
                    {loading ? 'Sending...' : 'Send OTP'}
                  </button>
                </div>
              )}

              {otpStep === 'register' && (
                <div>
                  <div style={{ marginBottom: 12 }}>
                    <label style={{
                      fontSize: 13, fontWeight: 600, color: focusedField === 'otp-name' ? 'var(--violet)' : 'var(--text-sub)',
                      marginBottom: 6, display: 'block', transition: 'color 150ms ease',
                    }}>Full Name (optional)</label>
                    <input type="text" placeholder="Your name" value={otpName}
                      onChange={(e) => setOtpName(e.target.value)}
                      onFocus={() => setFocusedField('otp-name')}
                      onBlur={() => setFocusedField(null)}
                      style={{
                        width: '100%', height: 44, padding: '0 14px',
                        background: 'var(--bg-tertiary)', border: `1px solid ${focusedField === 'otp-name' ? 'var(--violet-dim)' : 'var(--border)'}`,
                        borderRadius: 8, color: 'var(--text)', fontSize: 16, outline: 'none',
                        transition: 'border-color var(--transition-fast)', boxShadow: focusedField === 'otp-name' ? '0 0 0 3px var(--violet-dim)' : 'none',
                      }} />
                  </div>
                  <div style={{ marginBottom: 12 }}>
                    <label style={{
                      fontSize: 13, fontWeight: 600, color: focusedField === 'otp-pw' ? 'var(--violet)' : 'var(--text-sub)',
                      marginBottom: 6, display: 'block', transition: 'color 150ms ease',
                    }}>Password</label>
                    <input type="password" placeholder="Min. 8 characters, with upper, lower, digit and symbol" value={otpPassword}
                      onChange={(e) => setOtpPassword(e.target.value)}
                      onFocus={() => setFocusedField('otp-pw')}
                      onBlur={() => setFocusedField(null)}
                      style={{
                        width: '100%', height: 44, padding: '0 14px',
                        background: 'var(--bg-tertiary)', border: `1px solid ${focusedField === 'otp-pw' ? 'var(--violet-dim)' : 'var(--border)'}`,
                        borderRadius: 8, color: 'var(--text)', fontSize: 16, outline: 'none',
                        transition: 'border-color var(--transition-fast)', boxShadow: focusedField === 'otp-pw' ? '0 0 0 3px var(--violet-dim)' : 'none',
                      }} />
                  </div>
                  <div style={{ marginBottom: 20 }}>
                    <label style={{
                      fontSize: 13, fontWeight: 600, color: focusedField === 'otp-phone' ? 'var(--violet)' : 'var(--text-sub)',
                      marginBottom: 6, display: 'block', transition: 'color 150ms ease',
                    }}>Phone (optional)</label>
                    <input type="tel" placeholder="+91..." value={otpPhone}
                      onChange={(e) => setOtpPhone(e.target.value)}
                      onFocus={() => setFocusedField('otp-phone')}
                      onBlur={() => setFocusedField(null)}
                      style={{
                        width: '100%', height: 44, padding: '0 14px',
                        background: 'var(--bg-tertiary)', border: `1px solid ${focusedField === 'otp-phone' ? 'var(--violet-dim)' : 'var(--border)'}`,
                        borderRadius: 8, color: 'var(--text)', fontSize: 16, outline: 'none',
                        transition: 'border-color var(--transition-fast)', boxShadow: focusedField === 'otp-phone' ? '0 0 0 3px var(--violet-dim)' : 'none',
                      }} />
                  </div>
                  <button onClick={handleOtpRegister} disabled={loading || !otpPassword}
                    style={{
                      width: '100%', height: 44,
                      background: loading ? 'var(--violet-dim)' : 'var(--gradient-primary)',
                      border: 'none', borderRadius: 8, color: 'var(--text-inverse)', fontSize: 'var(--text-xs)', fontWeight: 600,
                      cursor: loading || !otpPassword ? 'default' : 'pointer', transition: 'all var(--transition-fast)',
                    }}
                    onMouseEnter={e => { if (!loading) e.currentTarget.style.boxShadow = '0 0 24px var(--violet-dim)' }}
                    onMouseLeave={e => { e.currentTarget.style.boxShadow = 'none' }}>
                    {loading ? 'Creating account...' : 'Create Account & Send OTP'}
                  </button>
                </div>
              )}

              {otpStep === 'verify' && (
                <div>
                  <div style={{ display: 'flex', gap: 8, justifyContent: 'center', marginBottom: 20 }}>
                    {otp.map((d, i) => (
                      <input key={i} id={`otp-${i}`} type="text" inputMode="numeric" maxLength={1}
                        value={d}
                        onChange={e => {
                          const val = e.target.value
                          if (!/^\d?$/.test(val)) return
                          const newOtp = [...otp]; newOtp[i] = val; setOtp(newOtp)
                          if (val && i < 5) document.getElementById(`otp-${i + 1}`)?.focus()
                        }}
                        onKeyDown={e => {
                          if (e.key === 'Backspace' && !otp[i] && i > 0)
                            document.getElementById(`otp-${i - 1}`)?.focus()
                          if (e.key === 'Enter') handleVerifyOTP()
                        }}
                        style={{
                          width: 44, height: 48, textAlign: 'center', fontSize: 24, fontWeight: 700,
                          fontFamily: 'var(--font-mono)',
                          border: `2px solid ${d ? 'var(--cyan)' : 'var(--border)'}`,
                          borderRadius: 8,
                          background: d ? 'color-mix(in srgb, var(--cyan) 6%, transparent)' : 'var(--bg-tertiary)',
                          color: 'var(--text)', outline: 'none', caretColor: 'var(--cyan)',
                          transition: 'border-color 0.15s, background 0.15s',
                        }} />
                    ))}
                  </div>

                  <button onClick={handleVerifyOTP} disabled={loading || otp.join('').length !== 6}
                    style={{
                      width: '100%', height: 44,
                      background: loading ? 'var(--violet-dim)' : 'var(--gradient-primary)',
                      border: 'none', borderRadius: 8, color: 'var(--text-inverse)', fontSize: 'var(--text-xs)', fontWeight: 600,
                      cursor: loading || otp.join('').length !== 6 ? 'default' : 'pointer',
                      transition: 'all var(--transition-fast)', marginBottom: 12,
                    }}
                    onMouseEnter={e => { if (!loading) e.currentTarget.style.boxShadow = '0 0 24px var(--violet-dim)' }}
                    onMouseLeave={e => { e.currentTarget.style.boxShadow = 'none' }}>
                    {loading ? 'Verifying...' : 'Verify & Sign In'}
                  </button>

                  <div style={{ textAlign: 'center' }}>
                    <button onClick={handleResend} disabled={loading || resendTimer > 0}
                      style={{
                        background: 'none', border: 'none', color: 'var(--violet)', cursor: loading ? 'default' : 'pointer',
                        fontSize: 14, fontWeight: 600, fontFamily: 'inherit',
                      }}>
                      {resendTimer > 0 ? `Resend in ${resendTimer}s` : 'Resend code'}
                    </button>
                  </div>
                </div>
              )}

              {error && (
                <div style={{
                  background: 'var(--red-dim)', border: '1px solid var(--red-dim)',
                  borderRadius: 8, padding: '10px 14px', marginTop: 16,
                }}>
                  <p style={{ color: 'var(--text-red)', fontSize: 14, margin: 0 }}>{error}</p>
                </div>
              )}
            </div>
          )}

          {/* Switch mode (password only) */}
          {authMode === 'password' && (
            <div style={{
              textAlign: 'center', marginTop: 24, paddingTop: 20,
              borderTop: '1px solid var(--border)',
            }}>
              <p style={{ color: 'var(--text-sub)', margin: 0, fontSize: 14 }}>
                {mode === 'login' ? "Don't have an account?" :
                 mode === 'signup' ? 'Already have an account?' :
                 'Remember your password?'}{' '}
                <button
                  onClick={() => { switchPwdMode(mode === 'login' ? 'signup' : mode === 'signup' ? 'login' : 'login') }}
                  style={{
                    background: 'none', border: 'none', color: 'var(--violet)', cursor: 'pointer',
                    fontSize: 14, fontWeight: 600, padding: 0, transition: 'color 150ms ease',
                  }}
                  onMouseEnter={e => { e.currentTarget.style.color = 'var(--cyan)' }}
                  onMouseLeave={e => { e.currentTarget.style.color = 'var(--violet)' }}>
                  {mode === 'login' ? 'Sign up' : mode === 'signup' ? 'Sign in' : 'Sign in'}
                </button>
              </p>
            </div>
          )}
        </div>
      </div>

      <style>{`
        /* Phones and small tablets: one column, form first, a short heading above it. */
        @media (max-width: 860px) {
          .auth-root { flex-direction: column !important; justify-content: flex-start; }
          .auth-hero { flex: 0 0 auto !important; padding: 28px 20px 8px !important; justify-content: flex-start !important; text-align: center; }
          .auth-hero-title { font-size: 28px !important; margin: 0 0 6px !important; }
          .auth-hero-title br { display: none; }
          .auth-hero-title span { margin-left: 6px; }
          .auth-hero-copy { font-size: 15px !important; margin: 0 auto !important; max-width: 420px !important; }
          .auth-hero-features { display: none !important; }
          .auth-card-col { width: 100% !important; padding: 16px 16px 32px !important; justify-content: center; }
          .auth-card { max-width: 440px; margin: 0 auto; padding: 24px 20px !important; }
        }
        @media (max-width: 380px) {
          .auth-hero-copy { display: none; }
          .auth-card { padding: 20px 14px !important; }
        }
        @keyframes shake {
          0%, 100% { transform: translateX(0); }
          25% { transform: translateX(-4px); }
          75% { transform: translateX(4px); }
        }
        @keyframes spin {
          to { transform: rotate(360deg); }
        }
      `}</style>
    </div>
  )
}
