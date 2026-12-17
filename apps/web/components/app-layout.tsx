'use client'

import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import Link from 'next/link'
import { Suspense, useEffect, useState, useRef } from 'react'
import { useAuth } from '@/lib/auth-context'
import { useTheme } from '@/lib/use-theme'
import { useMarketData } from '@/lib/use-market-data'
import { api } from '@/lib/api'
import { tracker, type TrackerNotification } from '@/lib/tracker'
import Logo from '@/components/logo'
import StatusBar from '@/components/status-bar'
import MarketTicker from '@/components/market-ticker'
import BrokerStatusWidget from '@/components/BrokerStatusWidget'

function NavIcon({ href, active }: { href: string; active?: boolean }) {
  const s = active ? 'var(--cyan)' : 'currentColor'
  const common = { width: 13, height: 13, viewBox: '0 0 24 24', fill: 'none', stroke: s, strokeWidth: 1.8, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const }
  if (href === '/live') return <svg {...common}><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/></svg>
  if (href === '/go-live') return <svg {...common}><path d="M12 2l3 7h7l-5.5 4 2 7L12 16 5.5 20l2-7L2 9h7z"/><path d="M12 16v4"/></svg>
  if (href === '/trade') return <svg {...common}><path d="M9 5h6"/><path d="M9 12h6"/><path d="M9 19h6"/><path d="M5 5h.01"/><path d="M5 12h.01"/><path d="M5 19h.01"/></svg>
  if (href === '/positions') return <svg {...common}><circle cx="12" cy="12" r="3"/><path d="M12 2v3"/><path d="M12 19v3"/><path d="M2 12h3"/><path d="M19 12h3"/></svg>
  if (href === '/portfolio') return <svg {...common}><path d="M3 9h18v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9z"/><path d="M9 9V7a3 3 0 0 1 6 0v2"/></svg>
  if (href === '/funds') return <svg {...common}><rect x="2" y="5" width="20" height="14" rx="2"/><path d="M16 10h.01"/><path d="M2 10h20"/></svg>
  if (href === '/paper') return <svg {...common}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8"/><path d="M8 17h8"/></svg>
  if (href === '/portal/brokers' || href === '/brokers') return <svg {...common}><path d="M3 21h18"/><path d="M5 21V7l8-4 8 4v14"/><path d="M9 21v-6h6v6"/></svg>
  if (href === '/marketplace') return <svg {...common}><path d="M6 6h15l-1.5 9h-12z"/><path d="M6 6L5 3H2"/><circle cx="9" cy="20" r="1.5"/><circle cx="18" cy="20" r="1.5"/></svg>
  if (href === '/strategies/builder') return <svg {...common}><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/><path d="M14 6h3"/><path d="M6 14v3"/></svg>
  if (href === '/backtest') return <svg {...common}><path d="M9 3H5a2 2 0 0 0-2 2v4"/><path d="M15 3h4a2 2 0 0 1 2 2v4"/><path d="M9 21H5a2 2 0 0 1-2-2v-4"/><path d="M15 21h4a2 2 0 0 1 2-2v-4"/><path d="M9 9h6v6H9z"/></svg>
  if (href === '/strategies/results') return <svg {...common}><path d="M4 20V10"/><path d="M10 20V4"/><path d="M16 20v-7"/><path d="M22 20H2"/></svg>
  if (href === '/analytics') return <svg {...common}><path d="M3 17l6-6 4 4 8-8"/><path d="M14 7h7v7"/></svg>
  if (href === '/marketdata') return <svg {...common}><circle cx="11" cy="11" r="7"/><path d="M21 21l-3.5-3.5"/></svg>
  if (href === '/terminal') return <svg {...common}><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>
  if (href === '/alerts') return <svg {...common}><path d="M6 8a6 6 0 0 1 12 0c0 7-6 11-6 11S6 15 6 8z"/><path d="M10 21h4"/></svg>
  if (href === '/reports/daily') return <svg {...common}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M10 13H8"/><path d="M16 13h-2"/><path d="M10 17H8"/><path d="M16 17h-2"/></svg>
  if (href === '/risk') return <svg {...common}><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
  if (href === '/settings') return <svg {...common}><circle cx="12" cy="12" r="3"/><path d="M12 1v2"/><path d="M12 21v2"/><path d="M4.22 4.22l1.42 1.42"/><path d="M18.36 18.36l1.42 1.42"/><path d="M1 12h2"/><path d="M21 12h2"/><path d="M4.22 19.78l1.42-1.42"/><path d="M18.36 5.64l1.42-1.42"/></svg>
  if (href === '/help') return <svg {...common}><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/></svg>
  if (href === '/ai') return <svg {...common}><path d="M12 2l2.4 7.2H22l-6.2 4.5 2.4 7.2L12 16.4 5.8 20.9 8.2 13.7 2 9.2h7.6z"/></svg>
  if (href === '/strategies') return <svg {...common}><path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5"/><path d="M2 12l10 5 10-5"/></svg>
  return <svg {...common}><circle cx="12" cy="12" r="2"/></svg>
}

// Six sections, each page listed once. Pages left out (Go Live, Terminal, AI Assistant)
// still open from search, the header's AI button and their own links.
const USER_SECTIONS = [
  {
    label: 'Home',
    items: [
      { href: '/live', label: 'Dashboard' },
      { href: '/portfolio', label: 'Portfolio' },
    ],
  },
  {
    label: 'Trade',
    items: [
      { href: '/trade', label: 'Trade' },
      { href: '/positions', label: 'Positions' },
      { href: '/paper', label: 'Paper Trading' },
    ],
  },
  {
    label: 'Strategies',
    items: [
      { href: '/strategies', label: 'Strategies' },
      { href: '/strategies/results', label: 'Results' },
      { href: '/strategies/builder', label: 'Builder' },
      { href: '/backtest', label: 'Backtest' },
    ],
  },
  {
    label: 'Markets',
    items: [
      { href: '/marketdata', label: 'Markets' },
      { href: '/alerts', label: 'Alerts' },
    ],
  },
  {
    label: 'Reports',
    items: [
      { href: '/analytics', label: 'Analytics' },
      { href: '/reports/daily', label: 'Daily Report' },
    ],
  },
  {
    label: 'Settings',
    items: [
      { href: '/brokers', label: 'Brokers' },
      { href: '/risk', label: 'Risk' },
      { href: '/funds', label: 'Funds' },
      { href: '/settings', label: 'Settings' },
      { href: '/help', label: 'Help' },
    ],
  },
]

// The admin tools are one page; its own tab bar lists them, so the menu needs one link.
const ADMIN_SECTIONS = [
  {
    label: 'Admin',
    items: [
      { href: '/dashboard', label: 'Admin', icon: '◉' },
    ],
  },
]

const MENU_HREFS = [...USER_SECTIONS, ...ADMIN_SECTIONS].flatMap(sec => sec.items.map(i => i.href.split('?')[0]))

const STANDALONE_PAGES = ['/', '/auth', '/auth/callback', '/onboarding', '/status']
const STANDALONE_PREFIXES = ['/portal']
const ADMIN_ROUTE_RE = /^\/admin(\/|$)|\/dashboard(\/|$)/

function isStandalone(pathname: string) {
  if (STANDALONE_PAGES.includes(pathname)) return true
  if (STANDALONE_PREFIXES.some(p => pathname.startsWith(p))) return true
  return false
}

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  const [currentTab, setCurrentTab] = useState('')
  const router = useRouter()
  const { user, loading, isAdmin, signout } = useAuth()
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [profileOpen, setProfileOpen] = useState(false)
  const [searchOpen, setSearchOpen] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const [searchResults, setSearchResults] = useState<any[]>([])
  const [searchLoading, setSearchLoading] = useState(false)
  const searchTimer = useRef<ReturnType<typeof setTimeout>>()
  const [notifOpen, setNotifOpen] = useState(false)
  const [notifs, setNotifs] = useState<TrackerNotification[]>([])
  const [unread, setUnread] = useState(0)
  const searchRef = useRef<HTMLInputElement>(null)
  const { theme, toggleTheme } = useTheme()
  const { connected } = useMarketData()

  const isAuthenticated = !!user

  // The bell showed a fixed red dot and "No new notifications". It now reads the
  // user's notes (fills, loss alerts, open delivery positions at the close).
  useEffect(() => {
    if (!user) return
    let alive = true
    const load = () => tracker.notifications()
      .then(r => {
        if (!alive) return
        // Opening the bell marks every note read, so show every unread one (not just
        // the newest five); otherwise older unread notes would be cleared unseen.
        const unreadItems = r.items.filter(n => !n.read_at)
        setNotifs(unreadItems.length > 5 ? unreadItems : r.items.slice(0, 5))
        setUnread(r.unread)
      })
      .catch(() => {})
    load()
    const id = setInterval(load, 60_000)
    return () => { alive = false; clearInterval(id) }
  }, [user])
  const standalone = isStandalone(pathname)

  useEffect(() => {
    if (loading || standalone) return
    if (!isAuthenticated) {
      router.replace('/auth')
    } else if (!isAdmin && ADMIN_ROUTE_RE.test(pathname)) {
      router.replace('/live')
    }
  }, [loading, isAuthenticated, isAdmin, standalone, router, pathname])

  useEffect(() => {
    const stored = localStorage.getItem('sidebar-collapsed')
    if (stored === 'true') localStorage.setItem('sidebar-collapsed', 'false')
    setCollapsed(false)
  }, [])

  useEffect(() => {
    localStorage.setItem('sidebar-collapsed', String(collapsed))
  }, [collapsed])

  useEffect(() => {
    const handleClick = () => { setProfileOpen(false); setNotifOpen(false) }
    window.addEventListener('click', handleClick)
    return () => window.removeEventListener('click', handleClick)
  }, [])

  useEffect(() => {
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setSearchOpen(false); setSearchQuery(''); setSearchResults([])
        restoreFocus()
      }
      if ((e.metaKey || e.ctrlKey) && e.key === 'k' && pathname !== '/workspace') { e.preventDefault(); setSearchOpen(true) }
    }
    window.addEventListener('keydown', handleKey)
    return () => window.removeEventListener('keydown', handleKey)
  }, [pathname])

  const closeSearch = () => {
    setSearchOpen(false); setSearchQuery(''); setSearchResults([])
    restoreFocus()
  }

  const restoreFocus = () => {
    const prev = document.activeElement as HTMLElement | null
    const inOverlay = prev && prev.closest('[data-search-overlay]')
    if (inOverlay) {
      const openButton = document.querySelector<HTMLElement>('[data-search-open]')
      openButton?.focus()
    }
  }

  useEffect(() => {
    if (!searchOpen) return
    const handleTab = (e: KeyboardEvent) => {
      if (e.key !== 'Tab') return
      const overlay = document.querySelector<HTMLElement>('[data-search-overlay]')
      if (!overlay) return
      const focusables = Array.from(overlay.querySelectorAll<HTMLElement>(
        'a[href], input, button, [tabindex]:not([tabindex="-1"])',
      )).filter(el => !el.hasAttribute('disabled'))
      if (focusables.length === 0) { e.preventDefault(); return }
      const first = focusables[0]
      const last = focusables[focusables.length - 1]
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
    }
    window.addEventListener('keydown', handleTab)
    return () => window.removeEventListener('keydown', handleTab)
  }, [searchOpen])

  useEffect(() => {
    if (searchTimer.current) clearTimeout(searchTimer.current)
    if (searchQuery.length < 2) { setSearchResults([]); return }
    setSearchLoading(true)
    searchTimer.current = setTimeout(async () => {
      try {
        const data = await api.get<{ results?: { symbol: string; name: string; instrument_type: string; exchange: string }[]; instruments?: { symbol: string; name: string; instrument_type: string; exchange: string }[] }>(`/marketdata/instruments?query=${encodeURIComponent(searchQuery)}&limit=8`)
        setSearchResults(data?.results || (data as { instruments?: { symbol: string; name: string; instrument_type: string; exchange: string }[] })?.instruments || [])
      } catch { setSearchResults([]) }
      setSearchLoading(false)
    }, 300)
    return () => { if (searchTimer.current) clearTimeout(searchTimer.current) }
  }, [searchQuery])

  if (standalone) return <>{children}</>

  const sections = isAdmin ? [...USER_SECTIONS, ...ADMIN_SECTIONS] : USER_SECTIONS

  const isActive_ = (href: string) => {
    // Admin items are one page with a ?tab=… switch; match on the tab so only the open
    // item is highlighted (Admin Panel used to stay lit on every admin tab).
    if (href.includes('?')) {
      const [base, query] = href.split('?')
      const wanted = new URLSearchParams(query).get('tab') || ''
      return pathname === base && wanted !== '' && wanted === currentTab
    }
    if (href === '/dashboard') return pathname === '/dashboard' || pathname.startsWith('/admin/')
    if (pathname === href) return true
    if (!pathname.startsWith(href + '/')) return false
    // A deeper menu link that matches wins, so Builder lights up alone on
    // /strategies/builder instead of together with Strategies.
    return !MENU_HREFS.some(h => h !== href && h.startsWith(href + '/') && (pathname === h || pathname.startsWith(h + '/')))
  }

  return (
    <div style={{
      display: 'flex', height: '100dvh', width: '100%', overflow: 'hidden',
      background: 'var(--bg)',
    }}>
      <Suspense fallback={null}><TabWatcher onChange={setCurrentTab} /></Suspense>
      <a href="#main-content" style={{
        position: 'fixed', top: -48, left: 12, zIndex: 300,
        padding: '8px 14px', borderRadius: 'var(--radius-md)',
        background: 'var(--bg-tertiary)', color: 'var(--text)',
        fontSize: 14, fontWeight: 700, border: '1px solid var(--border-accent)',
        textDecoration: 'none', transition: 'top 150ms ease',
      }}
        onFocus={e => { e.currentTarget.style.top = '12px' }}
        onBlur={e => { e.currentTarget.style.top = '-48px' }}
      >Skip to content</a>
      {/* Sidebar */}
      <nav className={`tm-sidebar${mobileOpen ? ' tm-open' : ''}`} style={{
        width: collapsed ? 'var(--sidebar-collapsed)' : 'var(--sidebar-width)',
        background: 'var(--panel)',
        borderRight: '1px solid var(--border)',
        display: 'flex', flexDirection: 'column', flexShrink: 0,
        overflow: 'hidden',
        transition: 'width 200ms cubic-bezier(0.4, 0, 0.2, 1)',
        position: 'relative', zIndex: 10,
      }}>
        {/* Logo + Toggle */}
        <div style={{
          display: 'flex', alignItems: 'center',
          padding: collapsed ? '8px 6px' : '8px 10px',
          borderBottom: '1px solid var(--border)',
          gap: 6, height: 40, boxSizing: 'border-box',
        }}>
          {!collapsed && (
            <Link href={isAdmin ? '/dashboard' : '/live'} style={{
              display: 'flex', alignItems: 'center', gap: 6, textDecoration: 'none', flex: 1, minWidth: 0,
            }}>
              <Logo size={20} />
              <span style={{
                fontFamily: 'var(--font-display)', fontSize: 14, fontWeight: 700,
                background: 'var(--gradient-primary)',
                WebkitBackgroundClip: 'text',
                WebkitTextFillColor: 'transparent',
                backgroundClip: 'text',
                whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
              }}>TradeMetrix</span>
            </Link>
          )}
          {collapsed && (
            <Logo size={20} />
          )}
          {!collapsed && (
            <button
              onClick={() => setCollapsed(true)}
              aria-label="Collapse sidebar"
              className="tm-collapse-btn"
              style={{
                background: 'none', border: 'none', color: 'var(--text-faint)',
                cursor: 'pointer', fontSize: 14, padding: 2, flexShrink: 0,
                fontFamily: 'var(--font-sans)',
                transition: 'color var(--transition-fast)',
              }}
              onMouseEnter={e => { e.currentTarget.style.color = 'var(--text)' }}
              onMouseLeave={e => { e.currentTarget.style.color = 'var(--text-faint)' }}
            >◁</button>
          )}
          {collapsed && (
            <button
              onClick={() => setCollapsed(false)}
              aria-label="Expand sidebar"
              className="tm-collapse-btn"
              style={{
                position: 'absolute', right: -10, top: 10, zIndex: 20,
                width: 18, height: 18, borderRadius: '50%',
                background: 'var(--bg-3)', border: '1px solid var(--border)',
                color: 'var(--text-sub)', cursor: 'pointer', fontSize: 11,
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                padding: 0,
                transition: 'all var(--transition-fast)',
              }}
              onMouseEnter={e => { e.currentTarget.style.color = 'var(--cyan)'; e.currentTarget.style.borderColor = 'var(--border-hi)' }}
              onMouseLeave={e => { e.currentTarget.style.color = 'var(--text-sub)'; e.currentTarget.style.borderColor = 'var(--border)' }}
            >▷</button>
          )}
        </div>

        {/* Navigation */}
        <div style={{ flex: 1, overflowY: 'auto', padding: '2px 0' }}>
          {sections.map((section) => (
            <div key={section.label}>
              {(!collapsed || mobileOpen) && (
                <div style={{ padding: '6px 10px 1px' }}>
                  <div style={{
                    fontSize: 11, fontWeight: 700, textTransform: 'uppercase',
                    letterSpacing: '0.10em', color: 'var(--text-faint)',
                  }}>{section.label}</div>
                </div>
              )}
              {section.items.map((item) => {
                const active = isActive_(item.href)
                return (
                   <Link
                     key={item.href}
                     href={item.href}
                     aria-current={active ? 'page' : undefined}
                     onClick={() => setMobileOpen(false)}
                      style={{
                       display: 'flex', alignItems: 'center', gap: 6,
                       padding: collapsed && !mobileOpen ? '6px' : '4px 10px',
                       margin: collapsed && !mobileOpen ? '1px 4px' : '0 4px',
                       borderRadius: 'var(--radius-sm)',
                       color: active ? 'var(--cyan)' : 'var(--text-sub)',
                       fontSize: active ? 11 : 10, fontWeight: 700,
                       textDecoration: 'none',
                       background: active ? 'var(--cyan-dim)' : 'transparent',
                       transition: 'all var(--transition-fast)',
                       justifyContent: collapsed && !mobileOpen ? 'center' : 'flex-start',
                     }}
                    onMouseEnter={e => {
                      if (!active) { e.currentTarget.style.color = 'var(--text)'; e.currentTarget.style.background = 'var(--bg-hover)' }
                    }}
                    onMouseLeave={e => {
                      if (!active) { e.currentTarget.style.color = 'var(--text-sub)'; e.currentTarget.style.background = 'transparent' }
                    }}
                  >
                    <span style={{
                      width: 18, display: 'flex', alignItems: 'center', justifyContent: 'center',
                      flexShrink: 0, opacity: active ? 1 : 0.55,
                    }}>{(item as any).icon ? <span style={{ fontSize: 14 }}>{(item as any).icon}</span> : <NavIcon href={item.href} active={active} />}</span>
                    {(!collapsed || mobileOpen) && (
                      <span style={{
                        whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                      }}>{item.label}</span>
                    )}
                  </Link>
                )
              })}
            </div>
          ) )}
        </div>

        {/* Footer */}
        <div style={{
          padding: collapsed && !mobileOpen ? 2 : 6, borderTop: '1px solid var(--border)',
        }}>
          <button
            onClick={signout}
            aria-label="Sign out"
            style={{
              display: 'flex', alignItems: 'center', gap: 6,
              padding: collapsed && !mobileOpen ? '6px' : '4px 8px',
              width: '100%', borderRadius: 'var(--radius-sm)',
              border: 'none', background: 'none', color: 'var(--text-sub)',
              fontFamily: 'var(--font-sans)', fontSize: 12, fontWeight: 700,
              cursor: 'pointer', transition: 'all var(--transition-fast)',
              justifyContent: collapsed && !mobileOpen ? 'center' : 'flex-start',
            }}
            onMouseEnter={e => { e.currentTarget.style.color = 'var(--text)'; e.currentTarget.style.background = 'var(--bg-hover)' }}
            onMouseLeave={e => { e.currentTarget.style.color = 'var(--text-sub)'; e.currentTarget.style.background = 'none' }}
          >
            <span style={{ fontSize: 14, opacity: 0.5 }}>⏻</span>
            {(!collapsed || mobileOpen) && <span>Sign Out</span>}
          </button>
        </div>
      </nav>

      {/* Mobile drawer backdrop */}
      {mobileOpen && (
        <div
          onClick={() => setMobileOpen(false)}
          aria-hidden="true"
          style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.55)', zIndex: 55 }}
        />
      )}

      {/* Main */}
      <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minWidth: 0 }}>
        {/* Top Navbar */}
        <header className="tm-topbar" style={{
          height: 'var(--header-height)', display: 'flex', alignItems: 'center',
          padding: '0 var(--space-2)', background: 'var(--bg-2)',
          borderBottom: '1px solid var(--border)', gap: 6, flexShrink: 0,
        }}>
          {/* Hamburger (mobile) */}
          <button
            onClick={() => setMobileOpen(o => !o)}
            aria-label="Toggle navigation menu"
            aria-expanded={mobileOpen}
            className="tm-hamburger"
            style={{
              display: 'none', alignItems: 'center', justifyContent: 'center',
              width: 28, height: 28, borderRadius: 'var(--radius-sm)',
              border: '1px solid var(--border)', background: 'transparent',
              color: 'var(--text-sub)', cursor: 'pointer', flexShrink: 0, fontSize: 17,
            }}
          >☰</button>

          {/* Search */}
          <button
            onClick={() => { setSearchOpen(true); setTimeout(() => searchRef.current?.focus(), 50) }}
            data-search-open
            aria-label="Search symbols, strategies, pages (⌘K)"
            className="tm-search-btn"
            style={{
              display: 'flex', alignItems: 'center', gap: 5,
              background: 'var(--bg-3)', border: '1px solid var(--border)',
              borderRadius: 'var(--radius-sm)', padding: '0 8px',
              height: 28, width: 200, cursor: 'pointer', flexShrink: 0,
              fontFamily: 'var(--font-sans)', textAlign: 'left',
              transition: 'border-color var(--transition-fast)',
            }}
            onMouseEnter={e => { e.currentTarget.style.borderColor = 'var(--border-hi)' }}
            onMouseLeave={e => { e.currentTarget.style.borderColor = 'var(--border)' }}
          >
            <span style={{ color: 'var(--text-faint)', fontSize: 13 }}>🔍</span>
            <span style={{ color: 'var(--text-faint)', fontSize: 13, flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {searchQuery || 'Search...'}
            </span>
            <span style={{ color: 'var(--text-faint)', fontSize: 11, fontFamily: 'var(--font-mono)' }}>⌘K</span>
          </button>

          {/* Market Ticker */}
          <div className="tm-ticker" style={{ flex: 1, minWidth: 0, overflow: 'hidden' }}>
            <MarketTicker />
          </div>

          {/* AI Assistant button */}
          <Link href="/ai" className="tm-ai-btn" style={{
            display: 'flex', alignItems: 'center', gap: 4,
            padding: '3px 8px', borderRadius: 'var(--radius-sm)',
            background: 'var(--cyan-dim)', border: '1px solid var(--cyan-dim)',
            color: 'var(--cyan)', fontSize: 12, fontWeight: 700,
            textDecoration: 'none', height: 24, flexShrink: 0,
            transition: 'all var(--transition-fast)',
          }}
            onMouseEnter={e => { e.currentTarget.style.background = 'var(--cyan-dim)'; e.currentTarget.style.boxShadow = 'var(--shadow-glow)' }}
            onMouseLeave={e => { e.currentTarget.style.background = 'var(--cyan-dim)'; e.currentTarget.style.boxShadow = 'none' }}
          >
            <span style={{ fontSize: 14 }}>✦</span>
            AI
          </Link>

          {/* Broker connection status */}
          <span className="tm-broker-widget"><BrokerStatusWidget /></span>

          {/* Theme toggle */}
          <button onClick={toggleTheme} aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`} style={{
            width: 26, height: 26, borderRadius: 'var(--radius-sm)',
            border: '1px solid var(--border)', background: 'transparent',
            color: 'var(--text-sub)', cursor: 'pointer',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            fontSize: 14, flexShrink: 0,
            transition: 'all var(--transition-fast)',
          }}
            onMouseEnter={e => { e.currentTarget.style.color = 'var(--text)'; e.currentTarget.style.borderColor = 'var(--border-hi)' }}
            onMouseLeave={e => { e.currentTarget.style.color = 'var(--text-sub)'; e.currentTarget.style.borderColor = 'var(--border)' }}
            title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
          >
            {theme === 'dark' ? '☀' : '☽'}
          </button>

          {/* Notifications */}
          <div style={{ position: 'relative' }}>
            <button onClick={(e) => {
              e.stopPropagation()
              const opening = !notifOpen
              setNotifOpen(opening)
              if (opening && unread > 0) {
                setUnread(0)
                tracker.markNotificationsRead().catch(() => {})
              }
            }} aria-label={unread ? `Notifications, ${unread} unread` : 'Notifications'} aria-expanded={notifOpen} aria-controls="notifications-popover" style={{
              width: 26, height: 26, borderRadius: 'var(--radius-sm)',
              border: '1px solid var(--border)', background: 'transparent',
              color: 'var(--text-sub)', cursor: 'pointer',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              fontSize: 14, position: 'relative', flexShrink: 0,
              transition: 'all var(--transition-fast)',
            }}
              onMouseEnter={e => { e.currentTarget.style.color = 'var(--text)'; e.currentTarget.style.borderColor = 'var(--border-hi)' }}
              onMouseLeave={e => { e.currentTarget.style.color = 'var(--text-sub)'; e.currentTarget.style.borderColor = 'var(--border)' }}
            >
              🔔
              {unread > 0 && (
                <span style={{
                  position: 'absolute', top: 2, right: 2, width: 5, height: 5,
                  borderRadius: '50%', background: 'var(--red)',
                }} />
              )}
            </button>
            {notifOpen && (
              <div id="notifications-popover" role="menu" aria-label="Notifications" onClick={e => e.stopPropagation()} style={{
                position: 'absolute', top: '100%', right: 0, marginTop: 4,
                width: 300, background: 'var(--bg-2)',
                border: '1px solid var(--border)', borderRadius: 'var(--radius-md)',
                boxShadow: 'var(--shadow-lg)',
                zIndex: 100, overflow: 'hidden',
              }}>
                <div style={{ padding: '8px 10px', borderBottom: '1px solid var(--border)' }}>
                  <div style={{ color: 'var(--text)', fontSize: 13, fontWeight: 600 }}>Notifications</div>
                </div>
                {notifs.length === 0 ? (
                  <div style={{ padding: '12px 10px', textAlign: 'center' }}>
                    <span className="t-faint" style={{ fontSize: 12 }}>No notifications yet</span>
                  </div>
                ) : (
                  <div style={{ maxHeight: 320, overflowY: 'auto' }}>
                    {notifs.map(n => (
                      <div key={n.id} style={{ padding: '8px 10px', borderBottom: '1px solid var(--border)' }}>
                        <div style={{ color: 'var(--text)', fontSize: 12, fontWeight: 600 }}>{n.title}</div>
                        {n.body && (
                          <div className="t-faint" style={{ fontSize: 11, marginTop: 2, whiteSpace: 'pre-line' }}>{n.body}</div>
                        )}
                        <div className="t-faint" style={{ fontSize: 10, marginTop: 3 }}>
                          {new Date(n.created_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
                <Link href="/alerts" style={{
                  display: 'block', padding: '6px 10px', borderTop: '1px solid var(--border)',
                  color: 'var(--cyan)', fontSize: 12, fontWeight: 600, textDecoration: 'none', textAlign: 'center',
                }}>View all alerts →</Link>
              </div>
            )}
          </div>

          {/* User Profile */}
          <div style={{ position: 'relative' }}>
            <button
              onClick={(e) => { e.stopPropagation(); setProfileOpen(!profileOpen) }}
              aria-label="Account menu" aria-expanded={profileOpen} aria-controls="profile-popover"
              style={{
                display: 'flex', alignItems: 'center', gap: 6,
                padding: '1px 6px 1px 1px', borderRadius: 'var(--radius-sm)',
                border: '1px solid var(--border)', background: 'transparent',
                cursor: 'pointer', height: 26,
                transition: 'all var(--transition-fast)', flexShrink: 0,
              }}
              onMouseEnter={e => { e.currentTarget.style.borderColor = 'var(--border-hi)' }}
              onMouseLeave={e => { e.currentTarget.style.borderColor = 'var(--border)' }}
            >
              <div style={{
                width: 20, height: 20, borderRadius: '50%',
                background: 'var(--gradient-primary)',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                fontSize: 'var(--text-xxs)', fontWeight: 700, color: 'var(--text-inverse)',
              }}>
                {(user?.full_name || user?.email)?.[0]?.toUpperCase() || '?'}
              </div>
              <span className="tm-profile-email" style={{ color: 'var(--text)', fontSize: 12, fontWeight: 600, fontFamily: 'var(--font-sans)', maxWidth: 140, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {user?.full_name || user?.email?.split('@')[0] || '—'}
              </span>
              <span className={`t-dot ${connected ? 't-dot-green' : 't-dot-red'}`} style={{ width: 4, height: 4 }} />
            </button>

            {profileOpen && (
              <div id="profile-popover" role="menu" aria-label="Account" onClick={e => e.stopPropagation()} style={{
                position: 'absolute', top: '100%', right: 0, marginTop: 4,
                minWidth: 160, background: 'var(--bg-2)',
                border: '1px solid var(--border)', borderRadius: 'var(--radius-md)',
                boxShadow: 'var(--shadow-lg)',
                zIndex: 100, overflow: 'hidden',
              }}>
                <div style={{ padding: '8px 10px', borderBottom: '1px solid var(--border)' }}>
                  <div style={{ color: 'var(--text)', fontSize: 13, fontWeight: 600 }}>{user?.full_name || user?.email}</div>
                  {user?.full_name && <div style={{ color: 'var(--text-faint)', fontSize: 11, marginTop: 1 }}>{user.email}</div>}
                  <div style={{ color: 'var(--text-faint)', fontSize: 11, marginTop: 1 }}>
                    {isAdmin ? 'Administrator' : 'Trader'}
                  </div>
                </div>
                <Link href="/settings" style={{
                  display: 'block', padding: '6px 10px', color: 'var(--text-sub)',
                  fontSize: 13, textDecoration: 'none',
                  transition: 'all 100ms ease',
                }}
                  onMouseEnter={e => { e.currentTarget.style.background = 'var(--bg-hover)'; e.currentTarget.style.color = 'var(--text)' }}
                  onMouseLeave={e => { e.currentTarget.style.background = 'none'; e.currentTarget.style.color = 'var(--text-sub)' }}
                >Settings</Link>
                <Link href="/account" style={{
                  display: 'block', padding: '6px 10px', color: 'var(--text-sub)',
                  fontSize: 13, textDecoration: 'none',
                  transition: 'all 100ms ease',
                }}
                  onMouseEnter={e => { e.currentTarget.style.background = 'var(--bg-hover)'; e.currentTarget.style.color = 'var(--text)' }}
                  onMouseLeave={e => { e.currentTarget.style.background = 'none'; e.currentTarget.style.color = 'var(--text-sub)' }}
                >Account</Link>
                <Link href="/feedback" style={{
                  display: 'block', padding: '6px 10px', color: 'var(--text-sub)',
                  fontSize: 13, textDecoration: 'none',
                  transition: 'all 100ms ease',
                }}
                  onMouseEnter={e => { e.currentTarget.style.background = 'var(--bg-hover)'; e.currentTarget.style.color = 'var(--text)' }}
                  onMouseLeave={e => { e.currentTarget.style.background = 'none'; e.currentTarget.style.color = 'var(--text-sub)' }}
                >Feedback</Link>
                <Link href="/changelog" style={{
                  display: 'block', padding: '6px 10px', color: 'var(--text-sub)',
                  fontSize: 13, textDecoration: 'none',
                  transition: 'all 100ms ease',
                }}
                  onMouseEnter={e => { e.currentTarget.style.background = 'var(--bg-hover)'; e.currentTarget.style.color = 'var(--text)' }}
                  onMouseLeave={e => { e.currentTarget.style.background = 'none'; e.currentTarget.style.color = 'var(--text-sub)' }}
                >Changelog</Link>
                <Link href="/status" style={{
                  display: 'block', padding: '6px 10px', color: 'var(--text-sub)',
                  fontSize: 13, textDecoration: 'none',
                  transition: 'all 100ms ease',
                }}
                  onMouseEnter={e => { e.currentTarget.style.background = 'var(--bg-hover)'; e.currentTarget.style.color = 'var(--text)' }}
                  onMouseLeave={e => { e.currentTarget.style.background = 'none'; e.currentTarget.style.color = 'var(--text-sub)' }}
                >Status</Link>
                <button onClick={signout} style={{
                  display: 'block', width: '100%', textAlign: 'left',
                  padding: '6px 10px', color: 'var(--red)',
                  fontSize: 13, background: 'none', border: 'none',
                  cursor: 'pointer', fontFamily: 'var(--font-sans)',
                  transition: 'all 100ms ease',
                }}
                  onMouseEnter={e => { e.currentTarget.style.background = 'rgba(239,68,68,0.08)' }}
                  onMouseLeave={e => { e.currentTarget.style.background = 'none' }}
                >Sign Out</button>
              </div>
            )}
          </div>
        </header>

        {/* Search Overlay */}
        {searchOpen && (
          <div data-search-overlay role="dialog" aria-modal="true" aria-label="Global search"
            style={{
            position: 'fixed', inset: 0, zIndex: 200,
            background: 'rgba(0,0,0,0.55)',
            display: 'flex', justifyContent: 'center', paddingTop: '12vh',
          }} onClick={closeSearch}>
            <div className="t-panel" style={{
              width: 440, maxWidth: '90vw', padding: 0, maxHeight: '65vh', overflow: 'hidden',
              display: 'flex', flexDirection: 'column',
            }} onClick={e => e.stopPropagation()}>
              <div style={{ padding: '10px 12px', borderBottom: '1px solid var(--border)', display: 'flex', gap: 6, alignItems: 'center' }}>
                <span style={{ color: 'var(--text-faint)', fontSize: 14 }}>🔍</span>
                <input
                  ref={searchRef}
                  value={searchQuery}
                  onChange={e => setSearchQuery(e.target.value)}
                  placeholder="Search symbols, strategies, pages..."
                  style={{
                    background: 'none', border: 'none', outline: 'none',
                    color: 'var(--text)', fontFamily: 'var(--font-sans)',
                    fontSize: 16, width: '100%',
                  }}
                />
                <span style={{ color: 'var(--text-faint)', fontSize: 11 }}>ESC</span>
              </div>
              <div style={{ flex: 1, overflow: 'auto', padding: 6 }}>
                {searchQuery.length < 2 ? (
                  <div style={{ padding: '14px', textAlign: 'center' }}>
                    <span className="t-faint" style={{ fontSize: 13 }}>Type at least 2 characters to search</span>
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
                    {searchLoading && (
                      <div style={{ padding: '10px', textAlign: 'center' }}>
                        <span className="t-faint" style={{ fontSize: 12 }}>Searching...</span>
                      </div>
                    )}
                    {searchResults.length > 0 && (
                      <>
                        <div style={{ padding: '3px 10px' }}>
                          <span className="t-faint" style={{ fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.08em' }}>Symbols</span>
                        </div>
                        {searchResults.map((r: any, i: number) => (
                          <Link key={i} href={`/terminal?symbol=${r.symbol}`} onClick={() => setSearchOpen(false)} style={{
                            display: 'flex', alignItems: 'center', gap: 8, padding: '5px 10px',
                            borderRadius: 'var(--radius-sm)', color: 'var(--text)', fontSize: 13,
                            textDecoration: 'none', transition: 'all 100ms ease',
                          }}
                            onMouseEnter={e => { e.currentTarget.style.background = 'var(--bg-hover)' }}
                            onMouseLeave={e => { e.currentTarget.style.background = 'none' }}
                          >
                            <span style={{ fontSize: 13, width: 18, textAlign: 'center', color: 'var(--cyan)' }}>
                              {r.instrument_type === 'option' ? '⚡' : r.instrument_type === 'future' ? '📊' : '📈'}
                            </span>
                            <div style={{ flex: 1 }}>
                              <div style={{ fontWeight: 600 }}>{r.symbol}</div>
                              <span className="t-faint" style={{ fontSize: 11 }}>{r.name}</span>
                            </div>
                            <span style={{ fontSize: 11, color: 'var(--text-faint)', fontFamily: 'var(--font-mono)' }}>
                              {r.instrument_type?.toUpperCase()}
                            </span>
                          </Link>
                        ))}
                        <div style={{ height: 1, background: 'var(--border)', margin: '3px 0' }} />
                      </>
                    )}
                    {!searchLoading && searchQuery.length >= 2 && searchResults.length === 0 && (
                      <div style={{ padding: '6px 10px', textAlign: 'center' }}>
                        <span className="t-faint" style={{ fontSize: 12 }}>No matching symbols found</span>
                      </div>
                    )}
                    <Link href={`/terminal?symbol=${searchQuery}`} onClick={() => setSearchOpen(false)} style={{
                      display: 'flex', alignItems: 'center', gap: 8, padding: '6px 10px',
                      borderRadius: 'var(--radius-sm)', color: 'var(--text)', fontSize: 13,
                      textDecoration: 'none', transition: 'all 100ms ease',
                    }}
                      onMouseEnter={e => { e.currentTarget.style.background = 'var(--bg-hover)' }}
                      onMouseLeave={e => { e.currentTarget.style.background = 'none' }}
                    >
                      <span style={{ fontSize: 14 }}>▶</span>
                      <div>
                        <div style={{ fontWeight: 600 }}>Trade {searchQuery}</div>
                        <span className="t-faint" style={{ fontSize: 11 }}>Open in terminal</span>
                      </div>
                    </Link>
                    <Link href={`/marketdata?symbol=${searchQuery}`} onClick={() => setSearchOpen(false)} style={{
                      display: 'flex', alignItems: 'center', gap: 8, padding: '6px 10px',
                      borderRadius: 'var(--radius-sm)', color: 'var(--text)', fontSize: 13,
                      textDecoration: 'none', transition: 'all 100ms ease',
                    }}
                      onMouseEnter={e => { e.currentTarget.style.background = 'var(--bg-hover)' }}
                      onMouseLeave={e => { e.currentTarget.style.background = 'none' }}
                    >
                      <span style={{ fontSize: 14 }}>▲</span>
                      <div>
                        <div style={{ fontWeight: 600 }}>Analyze {searchQuery}</div>
                        <span className="t-faint" style={{ fontSize: 11 }}>Market analysis & chart</span>
                      </div>
                    </Link>
                    <Link href={`/strategies?search=${searchQuery}`} onClick={() => setSearchOpen(false)} style={{
                      display: 'flex', alignItems: 'center', gap: 8, padding: '6px 10px',
                      borderRadius: 'var(--radius-sm)', color: 'var(--text)', fontSize: 13,
                      textDecoration: 'none', transition: 'all 100ms ease',
                    }}
                      onMouseEnter={e => { e.currentTarget.style.background = 'var(--bg-hover)' }}
                      onMouseLeave={e => { e.currentTarget.style.background = 'none' }}
                    >
                      <span style={{ fontSize: 14 }}>◈</span>
                      <div>
                        <div style={{ fontWeight: 600 }}>Strategies</div>
                        <span className="t-faint" style={{ fontSize: 11 }}>Search strategies</span>
                      </div>
                    </Link>
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* Content */}
        <div className="t-content" id="main-content">
          {children}
        </div>

        {/* Mobile bottom nav — 4 core destinations */}
        <nav aria-label="Primary" className="tm-bottomnav" style={{
          display: 'none', position: 'sticky', bottom: 0, zIndex: 50,
          background: 'var(--bg-2)', borderTop: '1px solid var(--border)',
          paddingBottom: 'env(safe-area-inset-bottom)',
        }}>
          {[
            { href: '/live', label: 'Home' },
            { href: '/trade', label: 'Trade' },
            { href: '/strategies', label: 'Algos' },
            { href: '/settings', label: 'More' },
          ].map(t => {
            const active = isActive_(t.href)
            return (
              <Link key={t.href} href={t.href} aria-current={active ? 'page' : undefined} style={{
                flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 1,
                padding: '6px 0 4px', textDecoration: 'none',
                color: active ? 'var(--cyan)' : 'var(--text-sub)',
                fontSize: 11, fontWeight: 700, minHeight: 48,
              }}>
                <span style={{ display: 'flex' }}><NavIcon href={t.href} active={active} /></span>
                {t.label}
              </Link>
            )
          })}
        </nav>

        {/* Status Bar */}
        <StatusBar />
      </div>

      <style jsx global>{`
        .t-content {
          flex: 1 1 auto;
          min-width: 0;
          overflow-y: auto;
        }

        @media (max-width: 640px) {
          .t-content [style*="repeat(3"], .t-content [style*="repeat(4"],
          .t-content [style*="repeat(5"], .t-content [style*="repeat(6"],
          .t-content [style*="1fr 1fr 1fr"] {
            grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
          }
          .t-content [style*="grid-template-columns"] > * {
            min-width: 0;
          }
        }
        @media (max-width: 400px) {
          .t-content [style*="repeat(3"], .t-content [style*="1fr 1fr 1fr"] {
            grid-template-columns: minmax(0, 1fr) !important;
          }
        }

        @media (max-width: 860px) {
          .tm-sidebar {
            position: fixed !important;
            top: 0;
            bottom: 0;
            left: 0;
            width: min(264px, 85vw) !important;
            z-index: 61 !important;
            transform: translateX(-100%);
            transition: transform 200ms cubic-bezier(0.4, 0, 0.2, 1);
            box-shadow: var(--shadow-lg);
          }
          .tm-sidebar.tm-open {
            transform: translateX(0);
          }
          .tm-topbar { z-index: 50 !important; }
          .tm-collapse-btn {
            display: none !important;
          }
          .tm-hamburger {
            display: flex !important;
            width: 40px !important;
            height: 40px !important;
            min-width: 40px !important;
            min-height: 40px !important;
          }
          .tm-topbar {
            padding: 0 6px !important;
            gap: 4px !important;
          }
          .tm-search-btn {
            width: 40px !important;
            height: 40px !important;
            min-width: 40px !important;
            min-height: 40px !important;
            padding: 0 !important;
            justify-content: center !important;
          }
          .tm-search-btn > span:not(:first-child) {
            display: none !important;
          }
          .tm-ticker {
            display: none !important;
          }
          .tm-broker-widget {
            display: none !important;
          }
          .tm-ai-btn > span:last-child {
            display: none !important;
          }
          .tm-ai-btn, .tm-topbar button { min-height: 40px !important; }
          .tm-profile-email {
            display: none !important;
          }
        }

          @media (min-width: 861px) {
            .tm-hamburger {
              display: none !important;
            }
            .tm-bottomnav {
              display: none !important;
            }
          }
          @media (max-width: 860px) {
            /* Phones: nothing may push the page sideways. Wide tables scroll inside
               their own box; iOS zooms into any field under 16px, so fields are 16px. */
            .t-content {
              overflow-x: hidden;
            }
            .t-content table {
              display: block;
              max-width: 100%;
              overflow-x: auto;
              -webkit-overflow-scrolling: touch;
            }
            .t-content img, .t-content canvas, .t-content video, .t-content iframe {
              max-width: 100%;
            }
            input, select, textarea {
              font-size: 16px !important;
            }
            .tm-live-header {
              display: none !important;
            }
            .tm-bottomnav {
              display: flex !important;
            }
            .t-content {
              padding-bottom: calc(48px + env(safe-area-inset-bottom)) !important;
            }
            .t-btn, .t-chip, button.t-btn {
              min-height: 40px !important;
            }
            .t-btn-xs, .t-btn-sm {
              min-height: 40px !important;
              padding: 8px 12px !important;
            }
            .chart-btn, .chain-panel .t-btn-sm, .t-trade-grid .t-btn-sm {
              min-height: 40px !important;
              min-width: 40px !important;
            }
            input.t-input, .t-input, select, textarea {
              font-size: 16px !important;
            }
            .t-terminal-stack {
              flex-direction: column !important;
            }
            .t-terminal-stack > div {
              width: 100% !important;
              max-width: 100% !important;
            }
            .t-ai-stack {
              flex-direction: column !important;
            }
            .t-ai-stack > div {
              width: 100% !important;
              max-width: 100% !important;
            }
            .t-ws-watchlist, .t-ws-market {
              display: none !important;
            }
          }
      `}</style>
    </div>
  )
}


/** Reports the `?tab=` value. Kept in its own Suspense boundary because reading search
 *  params would otherwise opt every page that uses this layout out of static rendering. */
function TabWatcher({ onChange }: { onChange: (tab: string) => void }) {
  const params = useSearchParams()
  const tab = params?.get('tab') || ''
  useEffect(() => { onChange(tab) }, [tab, onChange])
  return null
}
