import type { Metadata } from 'next'
import localFont from 'next/font/local'
import './globals.css'
import { Providers } from './providers'
import AppLayout from '@/components/app-layout'
import ClarityScript from '@/components/clarity'
import AnalyticsTracker from '@/components/analytics-tracker'
import QuickOrderDrawer from '@/components/quick-order-drawer'
import PwaRegister from '@/components/pwa-register'

// Self-hosted (OFL, from Fontsource) so builds never fetch Google Fonts. The fetch
// failed intermittently in CI ("Cannot read properties of null (reading '1')").
const outfit = localFont({
  src: './fonts/outfit-latin-wght.woff2',
  weight: '100 900',
  variable: '--font-display',
  display: 'swap',
})

const dmSans = localFont({
  src: './fonts/dm-sans-latin-wght.woff2',
  weight: '100 1000',
  variable: '--font-body',
  display: 'swap',
})

export const viewport = {
  width: 'device-width',
  initialScale: 1,
  maximumScale: 5,
  viewportFit: 'cover' as const,
  themeColor: '#000000',
}

export const metadata: Metadata = {
  title: { default: 'TradeMetrix Terminal', template: '%s | TradeMetrix' },
  description: 'Algo trading terminal for Nifty and Sensex options: ready strategies, backtests and paper trading on live market prices.',
  manifest: '/manifest.json',
  appleWebApp: { capable: true, statusBarStyle: 'black-translucent', title: 'TradeMetrix' },
  icons: {
    icon: '/favicon.svg',
    shortcut: '/favicon.svg',
    apple: '/logo.jpg',
  },
  openGraph: {
    title: 'TradeMetrix Terminal',
    description: 'Algo trading terminal for Nifty and Sensex options: ready strategies, backtests and paper trading on live market prices.',
    url: 'https://app.trademetrix.co',
    siteName: 'TradeMetrix',
    type: 'website',
  },
  twitter: {
    card: 'summary_large_image',
    title: 'TradeMetrix Terminal',
    description: 'Algo trading terminal for Nifty and Sensex options, paper trading on live prices.',
  },
  robots: { index: true, follow: true },
  keywords: ['trading', 'algorithmic trading', 'stock market', 'broker', 'Fyers', 'Zerodha', 'Angel One', 'automated trading'],
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${outfit.variable} ${dmSans.variable}`}>
      <head />
      <body>
        <ClarityScript />
        <Providers>
          <AnalyticsTracker />
          <AppLayout>{children}</AppLayout>
          <QuickOrderDrawer />
          <PwaRegister />
        </Providers>
      </body>
    </html>
  )
}
