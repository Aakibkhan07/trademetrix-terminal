'use client'

import { useState } from 'react'
import { EmptyState } from '@/components/empty-state'
import { LIVE_TRADING_ENABLED } from '@/components/trade/order-card'

const FAQS = [
  { q: 'How do I connect my broker?', a: 'Navigate to the Brokers page, select your broker, and follow the OAuth or API key setup flow. Your credentials are encrypted at rest.' },
  { q: 'What is paper trading?', a: 'Paper trading lets you simulate trades with virtual funds in real market conditions. It is available on all plans and is a great way to test strategies risk-free.' },
  { q: 'How many strategies can I run?', a: 'The number of concurrent strategies depends on your plan: Free (1), Starter (3), Pro (10), and Enterprise (unlimited).' },
  { q: 'How do I cancel an order?', a: 'Open the Trade page, find the open order in the orders table, and click the Cancel button next to it. You can also cancel all open orders at once using the kill switch.' },
  { q: 'What is the kill switch?', a: 'The kill switch instantly cancels all open orders and closes all positions across all connected brokers. It is available on the Risk page for emergency use.' },
  { q: 'How do I upgrade my plan?', a: 'Go to Settings > Subscription to view available plans and upgrade. Changes take effect immediately and are prorated.' },
  { q: 'What data is available?', a: 'We provide real-time and historical data for stocks, indices, ETFs, crypto, and forex. Data availability depends on your subscription tier.' },
  { q: 'Is my API key secure?', a: 'Yes. API keys are encrypted at rest using AES-256 and are never logged or exposed to other users. We follow industry-standard security practices.' },
]

export default function HelpPage() {
  const [search, setSearch] = useState('')
  const [openFaq, setOpenFaq] = useState<number | null>(null)

  const filteredFaqs = FAQS.filter(
    f =>
      f.q.toLowerCase().includes(search.toLowerCase()) ||
      f.a.toLowerCase().includes(search.toLowerCase())
  )

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 24, maxWidth: 860 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
        <div>
          <h1 className="t-page-title" style={{ fontFamily: 'var(--font-display)', fontSize: 26, fontWeight: 700, letterSpacing: '-0.02em' }}>Help Center — Platform Kaise Use Karein</h1>
          <p className="t-page-subtitle" style={{ marginTop: 4 }}>7 steps me start — broker se live tak, Hinglish me</p>
        </div>
        <button className="t-btn" onClick={() => window.print()}>Print Guide</button>
      </div>

      {/* QUICK START GUIDE — in-app, no GitHub */}
      <div className="t-panel" style={{ borderLeft: '3px solid var(--cyan)' }}>
        <div className="t-panel-header" style={{ padding: '12px 16px' }}>
          <h3 className="t-panel-title" style={{ fontSize: 16, letterSpacing: '0.08em' }}>QUICK START — 7 STEPS</h3>
          <span className="t-badge t-badge-cyan" style={{ fontSize: 11 }}>2 MIN ME START</span>
        </div>
        <div className="t-panel-body" style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 14, fontSize: 14, lineHeight: 1.65, color: 'var(--text-sub)' }}>
          {[
            { n: '1', t: 'Account Banao (30 sec)', d: 'ai.trademetrix.co/auth → Sign Up → email/password → verify → auto /live pe pahunch jaoge. Problem ho toh isi page pe Feedback bhejo.' },
            { n: '2', t: 'Broker Connect (2 min) — sabse zaroori', d: '/brokers → apna broker chuno → 3 steps: (1) setup guide follow karke broker ki site pe API app banao, Redirect URL wahin Copy button se lo, (2) App ID/Key aur Secret dalo, (3) Log in dabao. Status “Live” dikhega. Angel One: Client Code + Password + API Key + TOTP Secret. Fyers/Zerodha ka login roz khatam hota hai — subah 9:15 se pehle Brokers page pe “Log in” dabao (Telegram connect kiya ho to yaad bhi dilayega). Aapki keys encrypted save hoti hain.' },
            { n: '3', t: 'Paper Trading se Start (Risk 0)', d: '/live ya /paper pe NIFTY/BANKNIFTY → Quick Trade → Buy 1 lot → Paper mode me FILLED dikhega, real paisa nahi katega. /positions pe Paper P&L live dekho.' },
            { n: '4', t: 'Strategy Banao', d: '/strategies/builder → + New Strategy → NIFTY + Weekly + 09:15-15:20 → Legs jodo (Buy CE + Sell PE) → right me Payoff Lab me MAX PROFIT/Breakeven dekho → Save → Activity me Paper deploy.' },
            { n: '5', t: 'Backtest — Kaunsi Profitable Hai?', d: '/backtest → NIFTY 365d 1d → Leaderboard → Rank All 10 Now → net P&L se sort, #1 👑 sabse profitable. Builder wali bhi same engine se chalti hai, Deploy to Paper 1 click.' },
            LIVE_TRADING_ENABLED
              ? { n: '6', t: 'Live Pe Jao (Ready Ho Toh)', d: 'Paper pe 1 week test ke baad /go-live → LIVE toggle → Confirm + daily loss limit → /live cockpit pe Market OPEN + Stream live. Risk pe Kill Switch hamesha ready.' }
              : { n: '6', t: 'Live Trading — Jald Aa Raha Hai', d: 'Abhi saare orders Paper mode me chalte hain, real paisa nahi lagta. Live orders broker approval ke baad khulenge; tab tak strategy ko paper pe test karte raho. Risk pe Kill Switch hamesha ready.' },
            { n: '7', t: 'Daily Report + Mobile', d: '/reports/daily → aaj ka P&L/Win/Trades → Print/PDF. Settings me Telegram connect karo to order fills, strategy events aur risk alerts phone pe aayenge. Phone pe Add to Home Screen karo — PWA app ban jayega.' },
          ].map(s => (
            <div key={s.n} style={{ display: 'flex', gap: 12, padding: '10px 12px', border: '1px solid var(--border)', borderRadius: 10, background: 'color-mix(in srgb, var(--panel) 96%, transparent)' }}>
              <div style={{ width: 28, height: 28, borderRadius: '50%', background: 'var(--gradient-primary)', color: 'var(--text-inverse)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800, fontSize: 14, flexShrink: 0 }}>{s.n}</div>
              <div>
                <div style={{ fontWeight: 700, color: 'var(--text)', fontSize: 14 }}>{s.t}</div>
                <div style={{ marginTop: 2 }}>{s.d}</div>
              </div>
            </div>
          ))}
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 4 }}>
            <a href="/brokers" className="t-btn t-btn-primary" style={{ textDecoration: 'none', fontSize: 13 }}>Go to Brokers →</a>
            <a href="/strategies/builder" className="t-btn" style={{ textDecoration: 'none', fontSize: 13 }}>Build Strategy →</a>
            <a href="/reports/daily" className="t-btn" style={{ textDecoration: 'none', fontSize: 13 }}>Daily Report →</a>
          </div>
        </div>
      </div>

      {/* Search */}
      <div className="t-panel" style={{ padding: 0 }}>
        <div className="t-panel-body" style={{ padding: '16px 20px' }}>
          <input
            className="t-input"
            placeholder="Search for help..."
            value={search}
            onChange={e => setSearch(e.target.value)}
            style={{ width: '100%' }}
          />
        </div>
      </div>

      {/* FAQ */}
      <div className="t-panel" style={{ padding: 0 }}>
        <div className="t-panel-header">
          <h3 className="t-panel-title">Frequently Asked Questions</h3>
        </div>
        <div className="t-panel-body" style={{ padding: 0 }}>
          {filteredFaqs.length === 0 && (
            <div style={{ padding: 20 }}>
              <EmptyState title="No results found" description="Try a different search term." />
            </div>
          )}
          {filteredFaqs.map((faq, i) => (
            <div key={i} style={{ borderBottom: i < filteredFaqs.length - 1 ? '1px solid var(--border)' : 'none' }}>
              <button
                onClick={() => setOpenFaq(openFaq === i ? null : i)}
                style={{
                  width: '100%', display: 'flex', justifyContent: 'space-between',
                  alignItems: 'center', padding: '14px 20px', background: 'none',
                  border: 'none', cursor: 'pointer', color: 'inherit',
                  fontFamily: 'inherit', fontSize: 16, fontWeight: 600, textAlign: 'left',
                }}
              >
                <span>{faq.q}</span>
                <span style={{
                  transform: openFaq === i ? 'rotate(180deg)' : 'rotate(0deg)',
                  transition: 'transform .2s', fontSize: 14, color: 'var(--faint)',
                }}>
                  ▼
                </span>
              </button>
              {openFaq === i && (
                <div style={{ padding: '0 20px 14px', fontSize: 14, color: 'var(--faint)', lineHeight: 1.6 }}>
                  {faq.a}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* Contact Support */}
      <div className="t-panel" style={{ padding: 0, textAlign: 'center' }}>
        <div className="t-panel-body" style={{ padding: '28px 20px' }}>
          <div style={{ fontSize: 19, fontWeight: 700, marginBottom: 6 }}>Still need help?</div>
          <p className="t-faint" style={{ fontSize: 14, margin: '0 0 16px' }}>
            Our support team is here to help you.
          </p>
          <a href="/feedback" className="t-btn t-btn-primary" style={{ textDecoration: 'none' }}>
            Contact Support
          </a>
        </div>
      </div>
    </div>
  )
}
