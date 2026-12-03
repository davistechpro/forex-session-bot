"""
Auto-trade tool (practice account). See modules/auto_trader.py.

  py auto_trade.py status            switch, account, open bot trades/orders
  py auto_trade.py test EUR_USD      place ONE small test order far from price
  py auto_trade.py cancel-test       cancel any test orders still waiting
  py auto_trade.py sync              update today's trade log from OANDA / candles
  py auto_trade.py log [DATE]        print the trade log for a day + win rate
  py auto_trade.py sheet [all]       send today's trades (or every trade) to the Google sheet
"""
import sys
from datetime import datetime, timedelta

import pytz
from dotenv import load_dotenv

load_dotenv()

from modules import auto_trader as at  # noqa: E402

NY = pytz.timezone("America/New_York")


def status():
    print(f"AUTO_TRADE        : {'ON' if at.enabled() else 'off'}")
    print(f"OANDA_ENVIRONMENT : {at.environment() or 'missing'}"
          + ("" if at.environment() == "practice" else "   <-- orders blocked, practice only"))
    print(f"Trade size        : {at.units()} units")
    print(f"Max open          : {at.max_open()}")
    from oandapyV20.endpoints import accounts, orders, trades
    api, acct = at._api()
    s = accounts.AccountSummary(acct)
    api.request(s)
    a = s.response["account"]
    print(f"Account           : {a.get('alias') or ''} {acct[-4:].rjust(len(acct), '*')}  "
          f"balance {a['balance']} {a['currency']}, margin free {a['marginAvailable']}")
    t = trades.OpenTrades(acct)
    api.request(t)
    o = orders.OrdersPending(acct)
    api.request(o)
    mine_t = [x for x in t.response.get("trades", []) if (x.get("clientExtensions") or {}).get("tag") == at.TAG]
    mine_o = [x for x in o.response.get("orders", [])
              if x.get("type") == "LIMIT" and (x.get("clientExtensions") or {}).get("tag") == at.TAG]
    print(f"Bot trades open   : {len(mine_t)}")
    for x in mine_t:
        print(f"   {x['instrument']} {x['currentUnits']} @ {x['price']}  P/L {x.get('unrealizedPL')}")
    print(f"Bot orders waiting: {len(mine_o)}")
    for x in mine_o:
        print(f"   {x['instrument']} {x['units']} @ {x['price']}  id {x['id']}  "
              f"{(x.get('clientExtensions') or {}).get('comment', '')}")


def test(pair):
    """Small limit order 50 pips away from price (won't fill), stop/target attached,
    expires in 1 hour. Check it on the OANDA practice screen, then cancel-test."""
    if at.environment() != "practice":
        raise SystemExit("OANDA_ENVIRONMENT is not practice -- refusing.")
    from modules.data_feed import get_candles
    pair = pair.upper()
    last = float(get_candles(pair, "M1", count=5)["close"].iloc[-1])
    pip = at._pip(pair)
    entry = last - 50 * pip
    stop, target = entry - 8 * pip, entry + 16 * pip
    cid = f"opt-test-{datetime.now(NY):%Y%m%d%H%M%S}"
    resp = at._send_limit(pair, "LONG", entry, stop, target, 1000, cid, "OPT bot TEST order",
                          datetime.now(pytz.UTC) + timedelta(hours=1))
    if "orderRejectTransaction" in resp:
        print("REJECTED:", resp["orderRejectTransaction"].get("rejectReason"))
        return
    print(f"Test order placed on the PRACTICE account: {pair} BUY 1000 @ {at._price(pair, entry)}")
    print(f"  stop {at._price(pair, stop)}, target {at._price(pair, target)}, price now {at._price(pair, last)}")
    print(f"  order id {resp['orderCreateTransaction']['id']} -- expires in 1 hour")
    print("Check it on the OANDA practice screen, then: py auto_trade.py cancel-test")


def cancel_test():
    from oandapyV20.endpoints import orders
    api, acct = at._api()
    o = orders.OrdersPending(acct)
    api.request(o)
    n = 0
    for x in o.response.get("orders", []):
        if (x.get("clientExtensions") or {}).get("id", "").startswith("opt-test-"):
            api.request(orders.OrderCancel(acct, x["id"]))
            print(f"cancelled test order {x['id']} ({x['instrument']})")
            n += 1
    print(f"{n} test order(s) cancelled")


def log(day=None):
    day = day or datetime.now(NY).strftime("%Y-%m-%d")
    rows = [r for r in at._read() if r["day"] == day]
    if not rows:
        print(f"No trades logged for {day}.")
        return
    print(f"Trade log {day}:")
    for r in rows:
        res = r["result"] or "open"
        pips = f"{float(r['result_pips']):+.1f}" if r["result_pips"] else ""
        print(f"  {r['posted_et'][11:]} {r['pair']:8} {r['direction']:5} {r['zone_tf']:3} "
              f"entry {r['entry']} stop {r['stop']} target {r['target']}  "
              f"order {r['order_status']:8} {res} {pips}  [{r['source']}]"
              + (f"  ({r['order_note']})" if r["order_note"] else ""))
    done = [r for r in rows if r["result"] in ("win", "loss")]
    wins = sum(r["result"] == "win" for r in done)
    if done:
        print(f"Win rate {day}: {wins}/{len(done)} = {100 * wins / len(done):.0f}%")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    arg = sys.argv[2] if len(sys.argv) > 2 else None
    if cmd == "status":
        status()
    elif cmd == "test":
        test(arg or "EUR_USD")
    elif cmd == "cancel-test":
        cancel_test()
    elif cmd == "sync":
        left = at.sync(arg)
        print(f"synced; {left} trade(s) still open")
        log(arg)
    elif cmd == "log":
        log(arg)
    elif cmd == "sheet":
        from modules import sheet_sync
        print(sheet_sync.push(everything=(arg == "all"), force=True))
    else:
        print(__doc__)
