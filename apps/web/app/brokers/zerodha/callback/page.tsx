'use client'

import { useEffect, useState } from 'react'
import { api, friendlyApiError } from '@/lib/api'

/**
 * Where Zerodha's Kite login sends the user back to (the redirect URL shown in the
 * Brokers setup guide). Kite adds `request_token` and `status`; this page trades the
 * token for today's login and returns to /brokers with the result.
 *
 * Before this page existed the redirect landed on a 404, so a Zerodha login could
 * never finish.
 */
export default function ZerodhaCallbackPage() {
  const [text, setText] = useState('Finishing your Zerodha login…')

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const token = params.get('request_token')
    const status = params.get('status')
    const back = (q: string) => window.location.replace(`/brokers?${q}`)
    if (!token || (status && status !== 'success')) {
      back(`auth_error=${encodeURIComponent('Zerodha login was cancelled or failed. Please try again.')}`)
      return
    }
    api.brokers.zerodhaExchangeRequestToken(token)
      .then(() => back('auth_success=1'))
      .catch((e) => {
        setText('Zerodha login did not finish.')
        back(`auth_error=${encodeURIComponent(friendlyApiError(e))}`)
      })
  }, [])

  return (
    <div className="t-panel" style={{ padding: 24, maxWidth: 420, margin: '40px auto', textAlign: 'center' }}>
      <p style={{ margin: 0, fontSize: 15 }}>{text}</p>
    </div>
  )
}
