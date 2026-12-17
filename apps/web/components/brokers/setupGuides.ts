/**
 * Step-by-step help for creating a broker's API app, shown in the connect wizard.
 *
 * Only the brokers people connect most get a written guide. Every other broker falls
 * back to the `instructions` text in its own metadata, so a new broker still shows
 * something useful.
 */
export interface SetupGuide {
  /** Where the user creates the API app. */
  portal?: { label: string; url: string }
  steps: string[]
  /** Shown above the form: what the user is about to need. */
  needs: string
  /** True when the redirect URL must be pasted into the broker's app. */
  needsRedirect: boolean
}

export const SETUP_GUIDES: Record<string, SetupGuide> = {
  fyers: {
    portal: { label: 'Fyers API dashboard', url: 'https://myapi.fyers.in/dashboard' },
    needs: 'Your Fyers login and 2 minutes.',
    needsRedirect: true,
    steps: [
      'Open the Fyers API dashboard and log in with your Fyers account.',
      'Tap Create App. Give it any name, for example Trade Metrix.',
      'Paste the redirect URL below into the Redirect URL box.',
      'Turn on all permissions, then create the app.',
      'Copy the App ID and the Secret ID, and paste them on the next step.',
    ],
  },
  zerodha: {
    portal: { label: 'Kite Connect developer console', url: 'https://developers.kite.trade/apps' },
    needs: 'A Kite Connect app on your Zerodha account.',
    needsRedirect: true,
    steps: [
      'Open the Kite Connect developer console and log in.',
      'Create a new app of type Connect.',
      'Paste the redirect URL below into the Redirect URL box.',
      'Copy the API key and the API secret, and paste them on the next step.',
    ],
  },
  angelone: {
    portal: { label: 'Angel One SmartAPI', url: 'https://smartapi.angelone.in/' },
    needs: 'Your Angel One client code, password and a SmartAPI app key.',
    needsRedirect: false,
    steps: [
      'Open SmartAPI, log in and create an app of type Trading API.',
      'Copy the API key it gives you.',
      'In the Angel One app, turn on TOTP and copy the TOTP secret (optional, for automatic login).',
      'Enter your client code, password, API key and TOTP secret on the next step.',
    ],
  },
  dhan: {
    portal: { label: 'Dhan web', url: 'https://web.dhan.co/' },
    needs: 'Your Dhan Client ID and an API key from Dhan.',
    needsRedirect: true,
    steps: [
      'Log in to Dhan web, open your profile and go to Access DhanHQ APIs.',
      'Choose API key, give it any app name, for example Trade Metrix.',
      'Paste the redirect URL below into the Redirect URL box and generate the key.',
      'Copy the API key and the API secret. Your Client ID is on your Dhan profile.',
      'Enter the Client ID, API secret and API key on the next step.',
    ],
  },
  upstox: {
    portal: { label: 'Upstox developer apps', url: 'https://account.upstox.com/developer/apps' },
    needs: 'Your Upstox login and 2 minutes.',
    needsRedirect: true,
    steps: [
      'Open the Upstox developer apps page and log in.',
      'Tap New App and give it any name, for example Trade Metrix.',
      'Paste the redirect URL below into the Redirect URL box and create the app.',
      'Copy the API key and the API secret, and paste them on the next step.',
    ],
  },
}

/**
 * Brokers people ask for that have no connection yet. The Brokers page lists them as
 * coming soon so a user can see their broker is planned instead of missing.
 */
export const COMING_SOON_BROKERS: readonly { id: string; name: string }[] = [
  { id: 'paytmmoney', name: 'Paytm Money' },
  { id: 'samco', name: 'Samco' },
  { id: 'nuvama', name: 'Nuvama' },
  { id: 'sharekhan', name: 'Sharekhan' },
  { id: 'mstock', name: 'm.Stock' },
  { id: 'zebu', name: 'Zebu' },
  { id: 'tradejini', name: 'Tradejini' },
  { id: 'choice', name: 'Choice' },
]

/** Popular brokers shown first, in this order, when they are available. */
export const POPULAR_BROKERS: readonly string[] = ['fyers', 'zerodha', 'angelone', 'upstox', 'dhan']

/** Brokers whose login token lasts one trading day and needs a morning login. */
export const DAILY_LOGIN_BROKERS: readonly string[] = ['fyers', 'zerodha', 'upstox', 'angelone', 'dhan']

export function guideFor(broker: string, instructions?: string): SetupGuide {
  const known = SETUP_GUIDES[broker]
  if (known) return known
  const steps = (instructions || '')
    .split('\n')
    .map(s => s.replace(/^\d+\.\s*/, '').trim())
    .filter(Boolean)
  return { steps, needs: 'Your API details from the broker.', needsRedirect: false }
}
