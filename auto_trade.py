"""
Auto-trade tool (practice account). See modules/auto_trader.py.

  py auto_trade.py status            switch, account, open bot trades/orders
  py auto_trade.py test EUR_USD      place ONE small test order far from price
  py auto_trade.py cancel-test       cancel any test orders still waiting
  py auto_trade.py sync              update today's trade log from OANDA / candles
  py auto_trade.py log [DATE]        print the trade log for a day + win rate
  py auto_trade.py sheet [all]       send today's trades (or every trade) to the Google sheet
  py auto_trade.py fulltest EUR_USD  one tiny REAL practice trade end to end: order -> fill ->
                                     close, Telegram replies (OPT CHAD) and the Google sheet row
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


def fulltest(pair):
    """End-to-end check, any time of day: a 1,000-unit practice trade that fills
    at once (limit just past the price) with a 5-pip stop and target, so it
    closes within minutes. Posts in OPT CHAD (not the team chats), replies
    under that post like a real trade, and writes a TEST row to the sheet."""
    import time
    from modules import notifier, sheet_sync
    if at.environment() != "practice":
        raise SystemExit("OANDA_ENVIRONMENT is not practice -- refusing.")
    if not notifier.chad_chat_configured():
        raise SystemExit("TELEGRAM_CHAD_CHAT_ID missing in .env -- the test posts there.")
    from modules.data_feed import get_candles
    pair = pair.upper()
    pip = at._pip(pair)
    last = float(get_candles(pair, "M1", count=5)["close"].iloc[-1])
    entry = last + 3 * pip                       # buy limit above price -> fills now
    stop, target = last - 5 * pip, last + 5 * pip   # 5 pips either side of the price now
    now = datetime.now(NY)
    sid = f"TEST|{pair}|{now:%H%M%S}"
    tok = notifier.short_token(sid)

    print("1/4 Telegram: posting the test trade in OPT CHAD ...")
    msg = notifier.send_message(
        f"🧪 TEST TRADE (practice account, not a signal)\n{pair.replace('_', '/')} LONG "
        f"entry {at._price(pair, entry)} | stop {at._price(pair, stop)} | target {at._price(pair, target)}\n"
        f"Order updates should appear as replies to this message.", chat="chad")
    if not msg:
        raise SystemExit("   Telegram post failed -- check the bot token / OPT CHAD chat id.")
    notifier.update_signal(tok, alert_chat_id=notifier._chat_id("chad"), alert_message_id=msg["message_id"])
    print("    ok")

    rows = at._read()
    r = {f: "" for f in at.FIELDS}
    r.update(day=now.strftime("%Y-%m-%d"), posted_et=now.strftime("%Y-%m-%d %H:%M"), sid=sid, token=tok,
             pair=pair, direction="LONG", zone="TEST", zone_tf="-", trade_type="TEST",
             entry=at._price(pair, entry), stop=at._price(pair, stop), target=at._price(pair, target),
             sl_pips=5, tp_pips=5, posted_as="test", order_status="none", source="estimate",
             order_note="TEST trade -- not a signal, safe to delete")
    rows.append(r)
    at._write(rows)

    print("2/4 OANDA: placing the practice order ...")
    resp = at._send_limit(pair, "LONG", entry, stop, target, 1000, f"opt-test-{now:%Y%m%d%H%M%S}",
                          "OPT bot FULL TEST", datetime.now(pytz.UTC) + timedelta(hours=1))
    if "orderRejectTransaction" in resp or "orderCreateTransaction" not in resp:
        why = (resp.get("orderRejectTransaction") or {}).get("rejectReason", "unknown")
        at._set(sid, order_status="rejected", order_note=f"TEST -- {why}", result="test failed")
        at._reply(sid, f"🤖 TEST order NOT placed: {why}")
        raise SystemExit(f"   OANDA rejected the order: {why}")
    fill = resp.get("orderFillTransaction") or {}
    at._set(sid, order_status="open" if fill else "pending", source="oanda", units=1000,
            order_id=resp["orderCreateTransaction"]["id"],
            trade_id=(fill.get("tradeOpened") or {}).get("tradeID", ""),
            fill_price=fill.get("price", ""), fill_time_et=at._et(fill.get("time")) if fill else "")
    at._reply(sid, f"🤖 Practice order placed: BUY 1,000 units, "
                   + (f"FILLED at {fill.get('price')}" if fill else f"waiting at {at._price(pair, entry)}")
                   + f"\nStop {at._price(pair, stop)} | Target {at._price(pair, target)}")
    print("    ok -- " + (f"filled at {fill.get('price')}" if fill else "waiting to fill"))

    print("3/4 Waiting for the stop or target (checks every 30s, up to 30 min; Ctrl+C to stop) ...")
    for i in range(60):
        at.sync()
        row = at._find(at._read(), sid) or {}
        if row.get("result"):
            print(f"    closed: {row['exit_reason']} at {row['exit_price']}, {row['result_pips']} pips ({row['result']})")
            break
        if i % 4 == 0:
            print(f"    still open ({row.get('order_status', '?')}) ...")
        time.sleep(30)
    else:
        print("    not closed after 30 min -- run 'py auto_trade.py sync' later, or close it on OANDA")

    print("4/4 Google sheet ...")
    print("    " + (sheet_sync.push(force=True) if sheet_sync.configured() else "not set up"))
    print("Done. Check OPT CHAD for the replies and the sheet for a TEST row (delete it when done).")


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
    elif cmd == "fulltest":
        fulltest(arg or "EUR_USD")
    elif cmd == "sheet":
        from modules import sheet_sync
        print(sheet_sync.push(everything=(arg == "all"), force=True))
    else:
        print(__doc__)
