# Trade Metrix — Trade Tracker

Client apna demat (Fyers / Dhan) link karta hai, aur uske account mein jo bhi trade hota hai woh
Trade Metrix pe dikhta hai: trades, positions, realised P&L, daily report, alerts.

**Read-only hai.** Ye code broker ki trade book sirf *padhta* hai (ek GET call). Order lagana,
modify ya cancel karna is code se possible hi nahi hai, aur ek test is baat ko check karta hai.

---

## Is folder mein Trade Tracker ki files

| Path | Kya hai |
|---|---|
| `apps/api/tracker/` | Backend module: readers (Fyers/Dhan), FIFO P&L, sync loop, Supabase store |
| `apps/api/routes/v1_tracker.py` | API: `/api/v1/tracker/*` |
| `apps/api/main.py` | 3 lines: router + background sync loop |
| `apps/api/scripts/tracker_sync_once.py` | Asli account pe haath se ek sync |
| `apps/api/tests/test_tracker.py` | 28 tests |
| `apps/web/lib/tracker.ts` | Next.js typed client |
| `supabase/migrations/20261202_01000_trade_tracker.sql` | 4 tables + RLS |
| `docs/trade-tracker/website-preview.html` | Client + admin panel design preview (sample data) |

---

## Step 1 — Code pehle se laga hua hai

Is folder mein Trade Tracker already jud chuka hai (branch `feature/trade-tracker`, changes abhi commit nahi kiye).
Dekhne ke liye:

```bash
cd trademetrix-terminal
git status            # naye/badle files dikhenge
git diff apps/api/main.py
```

Tests chalane ho to:

```bash
cd apps/api
pip install -r requirements.txt pytest pytest-asyncio
SUPABASE_URL=http://localhost:54321 SUPABASE_SERVICE_KEY=test-key SUPABASE_ANON_KEY=test-key \
SECRET_KEY=test-secret-key-for-testing-only ENCRYPTION_KEY=MWVizZu2ZaJoSu6BoPII1xFR-gpEmktStXfpzDLh7_I= \
TRACKER_SYNC_ENABLED=0 python -m pytest -q tests/test_tracker.py --asyncio-mode=auto
```

---

## Step 2 — Database (Supabase)

Do mein se koi ek:

```bash
# A) Supabase CLI se
cd trademetrix-terminal
supabase db push
```

B) Ya Supabase dashboard → SQL Editor → `supabase/migrations/20261202_01000_trade_tracker.sql` ka poora
text paste karke Run. File dobara chalane pe kuch nahi tootega (idempotent hai).

Banne wale tables:

| Table | Kaam |
|---|---|
| `tracker_trades` | Har fill jo broker ne report kiya. Duplicate nahi banta (unique key) |
| `tracker_sync_state` | Har client + broker ka last sync, status (`ok` / `token_expired` / `error`) |
| `tracker_alert_levels` | Client ka loss alert level aur trades alert level |
| `tracker_notifications` | Bell icon wali notifications (fill, loss alert) |

RLS: client sirf apni rows padh sakta hai, kuch likh nahi sakta. Likhta sirf backend (service role).

---

## Step 3 — Asli account pe pehle haath se test karo

Background loop on karne se pehle ek client (ya apne khud ke) Fyers/Dhan account pe check karo.
User ID Supabase → Authentication → Users se milega (ya `profiles` table ka `id`).

```bash
cd trademetrix-terminal/apps/api
# .env mein SUPABASE_URL, SUPABASE_SERVICE_KEY, ENCRYPTION_KEY wahi jo production mein hain

# sirf padh ke dikhaye, database mein kuch na likhe
python scripts/tracker_sync_once.py --user-id <USER_UUID> --broker fyers --dry-run

# padh ke Supabase mein save kare
python scripts/tracker_sync_once.py --user-id <USER_UUID> --broker fyers

# saare linked Fyers/Dhan accounts ek saath
python scripts/tracker_sync_once.py --all
```

`--dry-run` ka output aisa dikhega:

```
4 fills in today's fyers trade book
  10:15:32  BUY   NIFTY26D0825700CE                65 @     187.50  MIS  key=52612020012345:25000123
  10:41:05  SELL  NIFTY26D0825700CE                65 @     201.00  MIS  key=…
Realised P&L (FIFO, before charges): 877.50
```

Broker app ki trade book se milao: time, qty, price, side same hone chahiye.

> Note: client ka broker pehle se Trade Metrix ke Brokers page se linked hona chahiye
> (`broker_credentials` table mein entry). Tracker wahi saved, encrypted login use karta hai.

---

## Step 4 — Deploy

```bash
git add -A && git commit -m "Add read-only Trade Tracker (Fyers v3 + Dhan v2 trade-book sync)"
git push -u origin feature/trade-tracker
# PR merge karo, phir VPS pe
git pull
docker compose up -d --build
```

Deploy ke baad API ke andar sync loop apne aap chalta hai:

| Time (IST, sirf trading days) | Kya hota hai |
|---|---|
| 09:15 – 15:30 | Har 20 second mein sab linked accounts ki trade book sync |
| 15:30 – 15:45 | Ek aakhri sync (late fills ke liye) |
| Baaki time, weekend, NSE holiday | Kuch nahi, bas har minute time check |

Loop band karna ho to API ke env mein: `TRACKER_SYNC_ENABLED=0`

Logs mein har cycle ki line dikhegi:
`Tracker sync: 12 accounts, 5 new fills, 1 token expired, 0 errors`

---

## Step 5 — Frontend (client panel) ko API se jodo

`apps/web/lib/tracker.ts` ab repo mein hai. Kisi bhi page/component mein:

```tsx
'use client'
import { useEffect, useState } from 'react'
import { tracker, type TrackerSummary, type TrackerTrade, needsReconnect } from '@/lib/tracker'

export default function TrackerOverview() {
  const [summary, setSummary] = useState<TrackerSummary | null>(null)
  const [trades, setTrades] = useState<TrackerTrade[]>([])

  useEffect(() => {
    const load = async () => {
      const [s, t] = await Promise.all([tracker.summary(), tracker.trades()])
      setSummary(s)
      setTrades(t.trades)
    }
    load()
    const id = setInterval(load, 20_000) // market hours mein har 20s
    return () => clearInterval(id)
  }, [])

  if (!summary) return null
  return (
    <div>
      <h2>Trades {summary.session}: {summary.trades} · Realised ₹{summary.realised_pnl.toLocaleString('en-IN')}</h2>
      {summary.sync.filter(needsReconnect).map(s => (
        <p key={s.broker}>{s.broker} ko dobara connect karo, trades sync nahi ho rahe.</p>
      ))}
      <table>
        <tbody>
          {trades.map(t => (
            <tr key={t.id ?? t.order_id + t.traded_at}>
              <td>{new Date(t.traded_at).toLocaleTimeString('en-IN')}</td>
              <td>{t.symbol}</td><td>{t.side}</td><td>{t.quantity}</td><td>₹{t.price}</td>
              <td>{t.product}</td><td>{t.broker}</td><td>{t.realised_pnl || '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
```

Broker link hone ke turant baad `await tracker.syncNow()` call karo, taaki client ko 20 second wait na karna pade.

Design ke liye `docs/trade-tracker/website-preview.html` browser mein kholo: client panel (Overview, Positions,
Trades, Performance, Brokers, Alerts, Loss alerts, Report, Activity, Support, Subscription, Profile)
aur admin panel ka poora layout usme hai. Usme data sample hai; asli page banate waqt upar wale
`tracker.*` calls se data bharo.

---

## API reference — `/api/v1/tracker/*`

Sab endpoints login chahiye (tumhara existing cookie/JWT auth). Koi bhi endpoint order nahi lagata.

| Method | Path | Kya deta hai |
|---|---|---|
| GET | `/tracker/trades?session=YYYY-MM-DD&broker=fyers` | Us din ke fills + har fill ka realised P&L |
| GET | `/tracker/summary?session=…` | Count, turnover, realised P&L, broker-wise, segment-wise, sync status |
| GET | `/tracker/positions` | Broker ki apni positions + MTM (abhi ke abhi, broker se) |
| GET | `/tracker/sync-status` | Har broker ka last sync / token status |
| POST | `/tracker/sync` | Abhi sync karo (10 second mein ek baar) |
| GET / PUT | `/tracker/alerts` | Loss alert level, trades alert level |
| GET | `/tracker/notifications` | Bell notifications + unread count |
| POST | `/tracker/notifications/read` | Sab read mark |
| GET | `/tracker/admin/clients?session=…` | (Admin) har client ke trades + realised P&L |
| GET | `/tracker/admin/trades?session=…&user_id=…` | (Admin) saare clients ke fills |

`session` na do to: market khulne ke baad aaj ka din, warna last din jisme trades the.

---

## Andar kaise kaam karta hai

- **Fyers v3:** `GET /api/v3/tradebook`. Duplicate pehchaan: `orderNumber:tradeNumber`.
- **Dhan v2:** `GET /v2/trades`. Dhan `exchangeTradeId` theek se nahi bharta, isliye pehchaan:
  `orderId : exchangeTradeId : exchangeTime : qty : price`.
- **Realised P&L:** FIFO, broker + symbol + product (MIS/NRML/CNC) ke hisaab se alag. Partial close,
  short aur long→short flip sab handle hote hain. **Charges (brokerage, STT, GST) shamil nahi.**
- **CNC sell bina aaj ke buy ke** (purane shares beche): isse short position nahi banata aur P&L
  guess nahi karta; `closes_holding: true` aata hai.
- **Loss alert:** din ka realised loss client ke level se upar gaya to ek baar in-app notification
  + email. Sirf message hai, kuch rokta nahi.
- **Token expire:** brokers roz login expire karte hain. Tab status `token_expired` hota hai aur
  client ko Brokers page se reconnect karna padta hai. Baaki clients ka sync chalta rehta hai.

---

## Dikkat aaye to

| Dikkat | Wajah / kya karo |
|---|---|
| Status `token_expired` | Client Brokers page se broker dobara connect kare |
| Trades nahi aa rahe | Market band hai? Broker linked hai (`broker_credentials`)? `--dry-run` chala ke dekho |
| `Fyers blocked the request` | Fyers ka WAF; next cycle apne aap retry hota hai |
| Zerodha / Upstox / Angel ke trades nahi dikhte | Abhi sirf Fyers aur Dhan ke readers bane hain |
| Installer: "uncommitted changes" | Repo mein pehle `git commit` ya `git stash` karo |
| Installer: "patch does not apply cleanly" | Step 1b wali 3 lines `main.py` mein haath se jodo |

---

## Abhi kya baaki hai

1. **Asli account pe test:** tests recorded payloads pe chale hain (28 pass, poora API suite 2118 pass).
   Production mein jaane se pehle Step 3 ka `--dry-run` ek asli Fyers aur ek asli Dhan account pe zaroor chalao.
2. **Client panel ka asli UI:** `website-preview` design hai; Next.js pages abhi banane hain (Step 5 ka client ready hai).
3. **Aur brokers:** Zerodha, Upstox, Angel One wagairah ke liye `tracker/readers.py` mein ek reader function
   aur `READERS` mein entry jodni hogi.
