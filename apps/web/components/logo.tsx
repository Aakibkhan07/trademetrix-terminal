/**
 * The TradeMetrix mark: three rising candles in orange and gold on black. Drawn as an
 * SVG so it stays sharp at every size and matches the black, orange and gold theme.
 */
export default function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" role="img" aria-label="TradeMetrix" style={{ flexShrink: 0, display: 'block' }}>
      <defs>
        <linearGradient id="tm-logo-grad" x1="0" y1="1" x2="1" y2="0">
          <stop offset="0" stopColor="#ff7a00" />
          <stop offset="1" stopColor="#f6c445" />
        </linearGradient>
      </defs>
      <rect x="0.75" y="0.75" width="30.5" height="30.5" rx="8" fill="#000" stroke="url(#tm-logo-grad)" strokeWidth="1.5" />
      <path d="M9.5 15v9M16 11v12M22.5 6.5v12" stroke="url(#tm-logo-grad)" strokeWidth="1.6" strokeLinecap="round" />
      <rect x="7.5" y="17" width="4" height="5" rx="1" fill="#ff8c1a" />
      <rect x="14" y="13" width="4" height="7.5" rx="1" fill="#ffa53a" />
      <rect x="20.5" y="8.5" width="4" height="8" rx="1" fill="#f6c445" />
    </svg>
  )
}

export function LogoText({ size = 18 }: { size?: number }) {
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
      <Logo size={size} />
      <span style={{
        fontFamily: 'var(--font-display)',
        fontSize: size - 4,
        fontWeight: 700,
        background: 'var(--gradient-primary)',
        WebkitBackgroundClip: 'text',
        WebkitTextFillColor: 'transparent',
        letterSpacing: '-0.02em',
      }}>
        TradeMetrix
      </span>
    </span>
  )
}
