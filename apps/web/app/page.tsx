import Link from 'next/link'
import Logo from '@/components/logo'

const footerColumnTitle: React.CSSProperties = {
  fontSize: 12, fontWeight: 700, letterSpacing: '0.05em', textTransform: 'uppercase',
  color: 'var(--text-sub)', marginBottom: 10,
}
const footerLink: React.CSSProperties = { color: 'var(--text-sub)', textDecoration: 'none' }
const footerColumn: React.CSSProperties = { display: 'flex', flexDirection: 'column', gap: 6 }

const BROKERS: { id: string; name: string }[] = [
  { id: 'zerodha', name: 'Zerodha' }, { id: 'angelone', name: 'Angel One' }, { id: 'upstox', name: 'Upstox' },
  { id: 'dhan', name: 'Dhan' }, { id: 'fyers', name: 'Fyers' }, { id: 'kotakneo', name: 'Kotak Neo' },
  { id: 'fivepaisa', name: '5paisa' }, { id: 'finvasia', name: 'Shoonya' }, { id: 'flattrade', name: 'Flattrade' },
  { id: 'aliceblue', name: 'Alice Blue' }, { id: 'groww', name: 'Groww' },
]

const STEPS = [
  { n: '01', title: 'Pick a strategy', desc: '14 ready strategies for Nifty and Sensex options. Each one says exactly when it buys, where its stop loss sits and where it books profit.' },
  { n: '02', title: 'Test it on past data', desc: 'Run a backtest over years of prices in a few seconds and see the win rate, the drawdown and every trade it would have taken.' },
  { n: '03', title: 'Run it in paper mode', desc: 'Let it trade on live market prices with paper money. Every entry and exit shows up with its reason, so you can judge it before any real rupee is used.' },
]

const FEATURES = [
  { title: 'Strategies with written rules', desc: 'Trend Rider, ORB, VWAP, straddles and more, each with its paper track record.', icon: <path d="M3 17l6-6 4 4 8-8M14 7h7v7" /> },
  { title: 'Backtests in seconds', desc: 'Option prices estimated for every past day, so results come back in about a second.', icon: <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" /> },
  { title: 'Paper trading on live prices', desc: 'Real market prices from your own broker, orders filled in paper mode.', icon: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></> },
  { title: 'Risk controls', desc: 'Automatic stop loss and target, daily loss limit, 3:20 PM square-off and a kill switch.', icon: <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /> },
]

const btnPrimary: React.CSSProperties = {
  padding: '12px 26px', borderRadius: 'var(--radius-md)', fontSize: 15, fontWeight: 750,
  textDecoration: 'none', background: 'var(--gradient-primary)', color: '#000',
  boxShadow: '0 8px 30px rgba(255, 122, 0, 0.25)',
}
const btnGhost: React.CSSProperties = {
  padding: '12px 26px', borderRadius: 'var(--radius-md)', fontSize: 15, fontWeight: 650,
  textDecoration: 'none', border: '1px solid rgba(230, 180, 60, 0.45)', color: 'var(--gold-light)',
}

export default function LandingPage() {
  return (
    <div style={{
      minHeight: '100vh', background: '#000', color: 'var(--text)',
      fontFamily: 'var(--font-sans)',
      display: 'flex', flexDirection: 'column',
    }}>
      <header style={{
        minHeight: 64, display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        padding: '10px clamp(16px, 4vw, 48px)', borderBottom: '1px solid var(--border)', flexWrap: 'wrap', gap: 10,
      }}>
        <Link href="/" style={{
          display: 'flex', alignItems: 'center', gap: 10, textDecoration: 'none',
          fontFamily: 'var(--font-display)', fontSize: 20, fontWeight: 750, letterSpacing: '-0.02em',
          color: 'var(--text)',
        }}>
          <Logo size={30} />
          <span>Trade<span style={{ color: 'var(--gold)' }}>Metrix</span></span>
        </Link>
        <nav style={{ display: 'flex', gap: 18, alignItems: 'center', flexWrap: 'wrap' }}>
          <Link href="/pricing" style={{ fontSize: 14, fontWeight: 600, color: 'var(--text-sub)', textDecoration: 'none' }}>Pricing</Link>
          <Link href="/help" style={{ fontSize: 14, fontWeight: 600, color: 'var(--text-sub)', textDecoration: 'none' }}>Help</Link>
          <Link href="/auth" style={{ ...btnPrimary, padding: '8px 18px', fontSize: 14, boxShadow: 'none' }}>Sign in</Link>
        </nav>
      </header>

      <main style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', padding: '0 16px' }}>
        {/* Hero */}
        <section style={{
          width: '100%', maxWidth: 1080, textAlign: 'center', padding: 'clamp(48px, 9vw, 110px) 0 40px',
          background: 'radial-gradient(600px 300px at 50% 0%, rgba(255, 122, 0, 0.14), transparent 70%)',
        }}>
          <div style={{
            display: 'inline-flex', alignItems: 'center', gap: 8, padding: '6px 14px', borderRadius: 'var(--radius-pill)',
            fontSize: 12, fontWeight: 700, letterSpacing: '0.1em', textTransform: 'uppercase',
            color: 'var(--gold-light)', border: '1px solid rgba(230, 180, 60, 0.35)', background: 'rgba(230, 180, 60, 0.06)',
            marginBottom: 26,
          }}>
            <span style={{ width: 6, height: 6, borderRadius: 3, background: 'var(--green)' }} />
            Nifty and Sensex options · paper trading on live prices
          </div>

          <h1 style={{
            fontSize: 'clamp(34px, 7vw, 68px)', fontWeight: 750, lineHeight: 1.04, margin: '0 auto 20px',
            fontFamily: 'var(--font-display)', color: 'var(--text)', letterSpacing: '-0.035em', maxWidth: 860,
          }}>
            Trade options by rules,{' '}
            <span style={{
              background: 'var(--gradient-primary)', WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent', backgroundClip: 'text',
            }}>not by emotions</span>
          </h1>

          <p style={{ fontSize: 'clamp(16px, 2.2vw, 19px)', lineHeight: 1.6, color: 'var(--text-sub)', maxWidth: 620, margin: '0 auto 34px' }}>
            TradeMetrix runs ready-made option strategies with a fixed entry, stop loss and target.
            Test any strategy on past data, then watch it trade on live prices in paper mode.
          </p>

          <div style={{ display: 'flex', gap: 12, justifyContent: 'center', flexWrap: 'wrap' }}>
            <Link href="/auth" style={btnPrimary}>Open the terminal</Link>
            <Link href="/pricing" style={btnGhost}>See plans</Link>
          </div>
        </section>

        {/* Brokers */}
        <section style={{ width: '100%', maxWidth: 1080, padding: '18px 0 8px', textAlign: 'center' }}>
          <p style={{ fontSize: 12, fontWeight: 700, letterSpacing: '0.14em', textTransform: 'uppercase', color: 'var(--text-faint)', margin: '0 0 16px' }}>
            Works with your broker
          </p>
          <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', justifyContent: 'center' }}>
            {BROKERS.map(b => (
              <span key={b.id} style={{ display: 'inline-flex', alignItems: 'center', gap: 8, padding: '6px 12px 6px 6px', borderRadius: 'var(--radius-pill)', border: '1px solid var(--border)', background: '#070707', fontSize: 13, color: 'var(--text-2)', fontWeight: 600 }}>
                {/* eslint-disable-next-line @next/next/no-img-element -- small static broker icon */}
                <img src={`/brokers/${b.id}.png`} alt="" width={22} height={22} style={{ borderRadius: 6 }} />
                {b.name}
              </span>
            ))}
          </div>
        </section>

        {/* How it works */}
        <section style={{ width: '100%', maxWidth: 1080, padding: '72px 0 24px' }}>
          <h2 style={{ fontSize: 'clamp(24px, 4vw, 36px)', fontWeight: 700, textAlign: 'center', margin: '0 0 36px', letterSpacing: '-0.02em' }}>
            From idea to proof in three steps
          </h2>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 16 }}>
            {STEPS.map(st => (
              <div key={st.n} style={{ padding: 26, borderRadius: 'var(--radius-lg)', border: '1px solid var(--border)', background: '#070707', textAlign: 'left' }}>
                <div style={{ fontFamily: 'var(--font-display)', fontSize: 34, fontWeight: 750, letterSpacing: '-0.03em', background: 'var(--gradient-primary)', WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent', backgroundClip: 'text', marginBottom: 12 }}>{st.n}</div>
                <h3 style={{ fontSize: 19, fontWeight: 700, margin: '0 0 8px' }}>{st.title}</h3>
                <p style={{ fontSize: 14.5, lineHeight: 1.6, color: 'var(--text-sub)', margin: 0 }}>{st.desc}</p>
              </div>
            ))}
          </div>
        </section>

        {/* Features */}
        <section style={{ width: '100%', maxWidth: 1080, padding: '48px 0 24px' }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(230px, 1fr))', gap: 16 }}>
            {FEATURES.map(f => (
              <div key={f.title} style={{ padding: 22, borderRadius: 'var(--radius-lg)', border: '1px solid var(--border)', background: '#070707', textAlign: 'left' }}>
                <div style={{ width: 40, height: 40, borderRadius: 10, display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: 14, background: 'rgba(255, 140, 26, 0.12)', color: 'var(--cyan)', border: '1px solid rgba(255, 140, 26, 0.25)' }}>
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{f.icon}</svg>
                </div>
                <h3 style={{ fontSize: 16.5, fontWeight: 700, margin: '0 0 6px' }}>{f.title}</h3>
                <p style={{ fontSize: 14, lineHeight: 1.55, color: 'var(--text-sub)', margin: 0 }}>{f.desc}</p>
              </div>
            ))}
          </div>
        </section>

        {/* Closing call */}
        <section style={{
          width: '100%', maxWidth: 1080, margin: '56px 0 72px', padding: 'clamp(28px, 5vw, 48px)', borderRadius: 'var(--radius-xl)',
          border: '1px solid rgba(230, 180, 60, 0.3)', textAlign: 'center',
          background: 'linear-gradient(135deg, rgba(255, 122, 0, 0.12), rgba(230, 180, 60, 0.06) 60%, #050505)',
        }}>
          <h2 style={{ fontSize: 'clamp(24px, 4vw, 34px)', fontWeight: 750, margin: '0 0 10px', letterSpacing: '-0.02em' }}>
            See how a strategy trades before you trust it
          </h2>
          <p style={{ fontSize: 16, lineHeight: 1.6, color: 'var(--text-sub)', margin: '0 auto 24px', maxWidth: 560 }}>
            Sign in, connect your broker for live prices, and every strategy trades in paper mode first.
          </p>
          <Link href="/auth" style={btnPrimary}>Sign in to TradeMetrix</Link>
        </section>
      </main>

      <footer style={{
        padding: '24px 24px 16px', borderTop: '1px solid var(--border)',
        fontSize: 12, color: 'var(--text-faint)', fontFamily: 'var(--font-sans)',
        display: 'flex', flexDirection: 'column', gap: 18,
      }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: 18, maxWidth: 800, width: '100%', margin: '0 auto' }}>
          <div>
            <div style={footerColumnTitle}>Product</div>
            <div style={footerColumn}>
              <Link href="/pricing" style={footerLink}>Pricing</Link>
              <Link href="/auth" style={footerLink}>Sign in</Link>
            </div>
          </div>
          <div>
            <div style={footerColumnTitle}>Resources</div>
            <div style={footerColumn}>
              <Link href="/status" style={footerLink}>System Status</Link>
              <Link href="/help" style={footerLink}>Documentation</Link>
              <Link href="/feedback" style={footerLink}>Contact / Feedback</Link>
            </div>
          </div>
          <div>
            <div style={footerColumnTitle}>Legal</div>
            <div style={footerColumn}>
              <Link href="/legal/privacy" style={footerLink}>Privacy Policy</Link>
              <Link href="/legal/terms" style={footerLink}>Terms of Service</Link>
              <Link href="/legal/risk-disclosure" style={footerLink}>Risk Disclosure</Link>
              <Link href="/legal/disclaimer" style={footerLink}>Disclaimer</Link>
            </div>
          </div>
        </div>
        <div style={{ textAlign: 'center', fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--text-faint)' }}>
          TradeMetrix © 2026 · Trading in options carries real risk of loss. Past and paper results do not promise future returns.
        </div>
      </footer>
    </div>
  )
}
