"""Run one Trade Tracker sync by hand and print what came back.

Use it to check a real broker account before turning the background loop on.

    cd apps/api
    python scripts/tracker_sync_once.py --user-id <uuid> --broker fyers
    python scripts/tracker_sync_once.py --user-id <uuid> --broker dhan --dry-run
    python scripts/tracker_sync_once.py --all

--dry-run reads the trade book and prints it without writing to Supabase.
Read-only either way: no order is placed, changed or cancelled.
"""

from __future__ import annotations

import argparse
import asyncio
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


async def _dry_run(user_id: str, broker: str) -> int:
    from brokers import create_broker
    from brokers.token_manager import TokenManager
    from tracker import pnl
    from tracker.readers import READERS

    session = await TokenManager(user_id, broker).get_session()
    adapter = create_broker(broker)
    await adapter.authenticate(session)
    rows = await READERS[broker](adapter)
    print(f"{len(rows)} fills in today's {broker} trade book")
    for r in sorted(rows, key=lambda x: x.traded_at):
        print(f"  {r.traded_at:%H:%M:%S}  {r.side:<4}  {r.display_symbol:<28} {r.quantity:>6} @ {r.price:>10,.2f}  {r.product:<4} key={r.broker_trade_key}")
    result = pnl.compute([pnl.Fill(r.broker_trade_key, r.broker, r.symbol, r.product, r.side, r.quantity, r.price, r.traded_at.isoformat()) for r in rows])
    print(f"Realised P&L (FIFO, before charges): {result.realised_total:,.2f}")
    for p in result.positions:
        print(f"  open: {p.symbol} {p.product} qty={p.quantity} avg={p.avg_price:,.2f}")
    return 0


async def _main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--user-id")
    ap.add_argument("--broker", choices=["fyers", "dhan"])
    ap.add_argument("--all", action="store_true", help="sync every linked Fyers/Dhan account")
    ap.add_argument("--dry-run", action="store_true", help="read and print only; write nothing")
    a = ap.parse_args()

    from tracker.sync import tracker_sync_service

    if a.all:
        results = await tracker_sync_service.sync_all()
        for r in results:
            print(f"{r.user_id} {r.broker:<6} {r.status:<14} fetched={r.fetched} new={r.new} {r.error}")
        return 0 if all(r.status == "ok" for r in results) else 1
    if not (a.user_id and a.broker):
        ap.error("give --user-id and --broker, or --all")
    if a.dry_run:
        return await _dry_run(a.user_id, a.broker)
    r = await tracker_sync_service.sync_user_broker(a.user_id, a.broker)
    print(f"status={r.status} fetched={r.fetched} new={r.new} {r.error}")
    return 0 if r.status == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
