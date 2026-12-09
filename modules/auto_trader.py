"""
Auto-trader -- the bot places its own trades on the OANDA PRACTICE account
(team, Nov 23 + Nov 30 calls; see "OPT Bot: Auto-Trading Build Proposal").

Two parts:

1. TRADE LOG (always on). Every trade the bot posts (PENDING or ACTIVE) gets
   one row in trade_log.csv: pair, direction, trends, zone, trade type,
   planned entry/stop/target, then the fill, exit and result. Without an
   order the result is ESTIMATED from 1-minute candles (same as Chad's
   updates); with an order it is what OANDA actually did.

2. ORDERS (off until AUTO_TRADE=on in .env). When the bot posts a trade it
   sends a LIMIT order at the posted entry with the stop and target attached.
   Safety rails, all enforced here:
     - practice only: refuses if OANDA_ENVIRONMENT is not "practice"
       (there is no live switch in this build at all)
     - off switch: AUTO_TRADE=off in .env stops new orders at once (re-read
       every time, no restart needed); alerts, Chad and the board carry on
     - same limits as the alerts: 9:00 AM - 12:59 PM ET, no Fridays or bank
       holidays, one trade per zone per day
     - cap: AUTO_TRADE_MAX_OPEN (default 3) open trades + pending orders
     - an unfilled order expires at 12:59 PM ET on its own (OANDA GTD)
     - open trades are left to hit stop or target

  Every order update is posted as a reply under the trade's own Telegram post
  (Dec 2: Telegram + the Google sheet are the team's record, not OANDA's screen).

  .env:
    AUTO_TRADE=off            # on = place orders (practice account only)
    AUTO_TRADE_UNITS=10000    # same fixed size every trade
    AUTO_TRADE_MAX_OPEN=3

  py auto_trade.py status | test EUR_USD | cancel-test | sync | log [DATE]

Nothing in here may ever stop an alert: every public function catches its
own errors.
"""
import csv
import os
import threading
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytz
from dotenv import dotenv_values

NY = pytz.timezone("America/New_York")
LOG_FILE = Path("trade_log.csv")
TAG = "opt-bot"
SESSION_START = (9, 0)
SESSION_END = (12, 59)

FIELDS = [
    "day", "posted_et", "sid", "token", "pair", "direction",
    "trend_d", "trend_4h", "trend_1h", "zone", "zone_tf", "trade_type",
    "entry", "stop", "target", "sl_pips", "tp_pips", "posted_as", "triggered_at",
    "order_status", "order_id", "trade_id", "units", "order_note",
    "fill_price", "fill_time_et", "exit_price", "exit_time_et", "exit_reason",
    "result_pips", "result", "source",
]
_lock = threading.Lock()


# ------------------------------------------------------------------ settings

def _env(key: str, default: str = "") -> str:
    """Re-read .env every call so AUTO_TRADE can be flipped without a restart."""
    try:
        v = dotenv_values(".env").get(key)
    except Exception:
        v = None
    return (v if v not in (None, "") else os.getenv(key, default) or default).split("#")[0].strip()


def enabled() -> bool:
    return _env("AUTO_TRADE", "off").lower() in ("on", "1", "true", "yes")


def environment() -> str:
    return _env("OANDA_ENVIRONMENT", "").lower()


def units() -> int:
    try:
        return max(1, int(float(_env("AUTO_TRADE_UNITS", "10000"))))
    except ValueError:
        return 10000


def max_open() -> int:
    try:
        return max(1, int(_env("AUTO_TRADE_MAX_OPEN", "3")))
    except ValueError:
        return 3


def _api():
    from oandapyV20 import API
    if environment() != "practice":
        raise RuntimeError(f"OANDA_ENVIRONMENT is '{environment() or 'missing'}' -- orders are practice only")
    return API(access_token=_env("OANDA_API_KEY"), environment="practice"), _env("OANDA_ACCOUNT_ID")


def _price(pair: str, p) -> str:
    return f"{float(p):.{3 if 'JPY' in pair.upper() else 5}f}"


def _pip(pair: str) -> float:
    return 0.01 if "JPY" in pair.upper() else 0.0001


def _et(ts) -> str:
    if ts in (None, "", "NaT"):
        return ""
    t = pd.Timestamp(ts)
    t = t if t.tzinfo else t.tz_localize("UTC")
    return t.tz_convert(NY).strftime("%Y-%m-%d %H:%M")


# ------------------------------------------------------------------ trade log

def _read() -> list:
    if not LOG_FILE.exists():
        return []
    with LOG_FILE.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _write(rows: list):
    tmp = LOG_FILE.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(LOG_FILE)


def _key(sid: str) -> str:
    return sid.replace("PENDING|", "")


def _find(rows, sid):
    k = _key(sid)
    for r in rows:
        if r["sid"] == k and r["day"] == datetime.now(NY).strftime("%Y-%m-%d"):
            return r
    return None


def _tr(result, k):
    return str((result.get(k) or {}).get("trend", ""))


def record(pair: str, result: dict, sid: str, kind: str):
    """Log a posted PENDING/ACTIVE trade (one row per zone per day)."""
    try:
        e, z = result["entry"], result["zone"]
        from modules.notifier import short_token
        with _lock:
            rows = _read()
            r = _find(rows, sid)
            if r is None:
                r = {f: "" for f in FIELDS}
                rows.append(r)
                r.update({
                    "day": datetime.now(NY).strftime("%Y-%m-%d"),
                    "posted_et": datetime.now(NY).strftime("%Y-%m-%d %H:%M"),
                    "sid": _key(sid), "token": short_token(_key(sid)), "pair": pair,
                    "direction": e["direction"],
                    "trend_d": _tr(result, "daily_trend"), "trend_4h": _tr(result, "h4_trend"),
                    "trend_1h": _tr(result, "h1_trend"),
                    "zone": f"{z['type']} {z['bottom']}-{z['top']}",
                    "zone_tf": result.get("zone_source_tf", ""),
                    "trade_type": e.get("method", ""),
                    "entry": e["entry_price"], "stop": e["stop_loss"], "target": e["take_profit"],
                    "sl_pips": e.get("sl_pips", ""), "tp_pips": e.get("tp_pips", ""),
                    "triggered_at": str(e.get("time", "")),
                    "order_status": "none", "source": "estimate",
                })
            if kind == "active" or not r["posted_as"]:
                r["posted_as"] = kind
            if e.get("filled_at") is not None and not r["fill_time_et"] and r["source"] == "estimate":
                r["fill_price"], r["fill_time_et"] = e["entry_price"], _et(e["filled_at"])
            _write(rows)
    except Exception as ex:
        print(f"  trade log: could not record {pair} ({type(ex).__name__}: {ex})")


def row(sid: str):
    """Today's trade-log row for this zone (None if the bot never posted it)."""
    return _find(_read(), sid)


def order_live(sid: str) -> bool:
    """True if a practice order for this zone was placed today (any outcome)."""
    r = row(sid)
    return bool(r and r["order_id"])


# Dec 8: the ACTIVE post must show the order's own numbers, and be posted when
# OANDA fills even if the scanner no longer returns that entry -- so the
# PENDING post's result is kept here.
SNAP_FILE = Path("status") / "order_results.json"


def _slim(result: dict) -> dict:
    keep = {k: result.get(k) for k in ("entry", "zone", "valid_direction", "deciding_tf", "zone_source_tf")}
    for k in ("daily_trend", "h4_trend", "h1_trend"):
        keep[k] = {"trend": (result.get(k) or {}).get("trend")}
    return keep


def save_result(sid: str, pair: str, result: dict):
    import json
    try:
        SNAP_FILE.parent.mkdir(exist_ok=True)
        data = json.loads(SNAP_FILE.read_text(encoding="utf-8")) if SNAP_FILE.exists() else {}
        today = datetime.now(NY).strftime("%Y-%m-%d")
        data = {k: v for k, v in data.items() if k.startswith(today)}
        data[f"{today}|{_key(sid)}"] = {"pair": pair, "result": json.loads(json.dumps(_slim(result), default=str))}
        SNAP_FILE.write_text(json.dumps(data), encoding="utf-8")
    except Exception as ex:
        print(f"  trade log: could not keep the posted trade ({type(ex).__name__}: {ex})")


def saved_result(sid: str):
    import json
    try:
        data = json.loads(SNAP_FILE.read_text(encoding="utf-8"))
        return data.get(f"{datetime.now(NY):%Y-%m-%d}|{_key(sid)}")
    except Exception:
        return None


def fills_to_post(sent: list) -> list:
    """(sid, pair, result) for practice orders OANDA has filled today that have
    no ACTIVE post yet. The result carries the ORDER's entry/stop/target and
    the real fill time and price."""
    out = []
    for r in _read():
        if r["day"] != datetime.now(NY).strftime("%Y-%m-%d") or r["source"] != "oanda":
            continue
        if r["order_status"] not in ("open", "closed") or r["sid"] in sent or r["sid"].startswith("TEST|"):
            continue
        snap = saved_result(r["sid"])
        if not snap:
            continue
        res = snap["result"]
        e = res["entry"]
        e.update(entry_price=float(r["entry"]), stop_loss=float(r["stop"]), take_profit=float(r["target"]),
                 filled_at=pd.Timestamp(r["fill_time_et"]).tz_localize(NY) if r["fill_time_et"] else None,
                 fill_note=f"practice order FILLED at {r['fill_price']} --")
        out.append((r["sid"], snap["pair"], res))
    return out


# ------------------------------------------------------------------ orders

def _notify(text: str):
    """Fallback: OPT CHAD, quietly (used only when the trade's post can't be found)."""
    try:
        from modules import notifier
        if notifier.chad_chat_configured():
            notifier.send_message(text, chat="chad", silent=True)
    except Exception:
        pass


def _post_for(sid: str):
    """(chat_id, message_id) of the trade's own Telegram post: the ACTIVE post
    in the trades chat if it exists yet, else the PENDING post in the setups chat."""
    from modules import notifier
    k = _key(sid)
    for tok in (notifier.short_token(k), notifier.short_token("PENDING|" + k)):
        sig = notifier.lookup_signal(tok)
        if sig.get("alert_chat_id") and sig.get("alert_message_id"):
            return sig["alert_chat_id"], sig["alert_message_id"]
    return None, None


def _reply(sid: str, text: str, loud: bool = False):
    """Dec 2 (Devin): Telegram is the team's record. Each order update is a
    reply under that trade's post, so the whole story sits in one thread."""
    try:
        from modules import notifier
        chat_id, msg_id = _post_for(sid)
        if not chat_id:
            _notify(text)
            return
        import html
        payload = {"chat_id": chat_id, "text": html.escape(text, quote=False), "parse_mode": "HTML",
                   "reply_to_message_id": msg_id, "allow_sending_without_reply": True}
        if not loud:
            payload["disable_notification"] = True
        if notifier._call("sendMessage", payload) is None:
            _notify(text)
    except Exception:
        _notify(text)


def _session_end_utc() -> datetime:
    now = datetime.now(NY)
    end = NY.localize(datetime(now.year, now.month, now.day, *SESSION_END))
    return end.astimezone(pytz.UTC)


def block_reason(pair: str, sid: str) -> str | None:
    """Why an order may NOT go out right now (None = OK)."""
    if not enabled():
        return "AUTO_TRADE is off"
    if environment() != "practice":
        return f"OANDA_ENVIRONMENT is '{environment() or 'missing'}', orders are practice only"
    now = datetime.now(NY)
    if not (SESSION_START <= (now.hour, now.minute) <= SESSION_END):
        return "outside 9:00 AM - 12:59 PM ET"
    from modules.scan_engine import trading_day_block_reason
    why = trading_day_block_reason(pair)
    if why:
        return f"not trading today ({why})"
    r = _find(_read(), sid)
    if r and r["order_status"] not in ("", "none", "blocked", "rejected"):
        return "already have an order for this zone today"
    n = open_count()
    if n >= max_open():
        return f"cap reached ({n} open trades/orders, max {max_open()})"
    return None


def open_count() -> int:
    """Bot trades still open + bot LIMIT orders still waiting, on the account."""
    from oandapyV20.endpoints import orders, trades
    api, acct = _api()
    t = trades.OpenTrades(acct)
    api.request(t)
    o = orders.OrdersPending(acct)
    api.request(o)
    n_t = sum(1 for x in t.response.get("trades", [])
              if (x.get("clientExtensions") or {}).get("tag") == TAG)
    n_o = sum(1 for x in o.response.get("orders", [])
              if x.get("type") == "LIMIT" and (x.get("clientExtensions") or {}).get("tag") == TAG)
    return n_t + n_o


def _send_limit(pair, direction, entry, stop, target, n_units, client_id, comment, gtd_utc):
    from oandapyV20.endpoints import orders
    api, acct = _api()
    signed = n_units if direction == "LONG" else -n_units
    body = {"order": {
        "type": "LIMIT", "instrument": pair, "units": str(signed),
        "price": _price(pair, entry),
        "timeInForce": "GTD", "gtdTime": gtd_utc.strftime("%Y-%m-%dT%H:%M:%S.000000000Z"),
        "positionFill": "DEFAULT",
        "stopLossOnFill": {"price": _price(pair, stop), "timeInForce": "GTC"},
        "takeProfitOnFill": {"price": _price(pair, target), "timeInForce": "GTC"},
        "clientExtensions": {"id": client_id, "tag": TAG, "comment": comment[:120]},
        "tradeClientExtensions": {"id": client_id, "tag": TAG, "comment": comment[:120]},
    }}
    req = orders.OrderCreate(acct, data=body)
    api.request(req)
    return req.response


def place(pair: str, result: dict, sid: str, late: bool = False):
    """Send the posted trade to the practice account, if every rail allows it.
    Never raises; the row in trade_log.csv says what happened."""
    try:
        why = block_reason(pair, sid)
        if why:
            if why not in ("AUTO_TRADE is off", "already have an order for this zone today"):
                _set(sid, order_status="blocked", order_note=why)
                print(f"  {pair}: auto-trade -- no order ({why})")
                if why.startswith("cap reached"):
                    _reply(sid, f"🤖 No practice order: {why}")
            return
        e = result["entry"]
        n = units()
        cid = f"opt-{datetime.now(NY):%Y%m%d}-{_find(_read(), sid)['token']}"
        resp = _send_limit(pair, e["direction"], e["entry_price"], e["stop_loss"], e["take_profit"],
                           n, cid, f"{pair} {e['direction']} {result.get('zone_source_tf', '')} zone",
                           _session_end_utc())
        if "orderRejectTransaction" in resp or "orderCancelTransaction" in resp:
            bad = resp.get("orderRejectTransaction") or resp.get("orderCancelTransaction")
            reason = bad.get("rejectReason") or bad.get("reason") or "rejected"
            _set(sid, order_status="rejected", order_note=reason, units=n)
            _reply(sid, f"🤖 Practice order NOT placed: OANDA rejected it ({reason})")
            print(f"  {pair}: auto-trade -- order REJECTED ({reason})")
            return
        oid = resp["orderCreateTransaction"]["id"]
        fields = dict(order_status="pending", order_id=oid, units=n, source="oanda",
                      fill_price="", fill_time_et="",
                      order_note="placed late (first seen already filled)" if late else "")
        fill = resp.get("orderFillTransaction")
        if fill:
            fields.update(order_status="open", fill_price=fill.get("price"), fill_time_et=_et(fill.get("time")),
                          trade_id=(fill.get("tradeOpened") or {}).get("tradeID", ""))
        _set(sid, **fields)
        word = "FILLED at " + str(fill.get("price")) if fill else f"waiting at {_price(pair, e['entry_price'])}"
        _reply(sid, f"🤖 Practice order placed: {'BUY' if e['direction'] == 'LONG' else 'SELL'} {n:,} units, {word}\n"
                    f"Stop {_price(pair, e['stop_loss'])} | Target {_price(pair, e['take_profit'])}"
                    + ("" if fill else " | cancels at 12:59 PM if not filled"))
        print(f"  {pair}: auto-trade -- order {oid} {word}")
    except Exception as ex:
        msg = f"{type(ex).__name__}: {str(ex)[:200]}"
        _set(sid, order_status="rejected", order_note=msg)
        _reply(sid, f"🤖 Practice order NOT placed: {msg[:150]}")
        print(f"  {pair}: auto-trade -- order failed ({msg})")


def _set(sid, **fields):
    with _lock:
        rows = _read()
        r = _find(rows, sid)
        if r is None:
            return
        r.update({k: ("" if v is None else v) for k, v in fields.items()})
        _write(rows)


# ------------------------------------------------------------------ results

def _result(pair, direction, fill, exit_px):
    pips = (float(exit_px) - float(fill)) / _pip(pair)
    pips = round(pips if direction == "LONG" else -pips, 1)
    return pips, ("win" if pips > 0 else "loss" if pips < 0 else "flat")


def _sync_oanda(r):
    from oandapyV20.endpoints import orders, trades, transactions
    api, acct = _api()
    if r["order_status"] == "pending":
        req = orders.OrderDetails(acct, r["order_id"])
        api.request(req)
        o = req.response["order"]
        if o["state"] == "PENDING":
            return
        if o["state"] == "CANCELLED":
            r.update(order_status="expired", order_note="not filled by 12:59 PM ET (or cancelled)",
                     result="no fill")
            _reply(r["sid"], "🤖 Practice order expired: price never reached the entry")
            return
        if o["state"] == "FILLED":
            r["trade_id"] = o.get("tradeOpenedID", "")
            r["order_status"] = "open"
            tx = transactions.TransactionDetails(acct, o["fillingTransactionID"])
            api.request(tx)
            f = tx.response["transaction"]
            r["fill_price"], r["fill_time_et"] = f.get("price", ""), _et(f.get("time"))
            _reply(r["sid"], f"🤖 Practice order FILLED at {f.get('price', '')} ({_et(f.get('time'))[11:]} ET)")
    if r["order_status"] == "open" and r["trade_id"]:
        req = trades.TradeDetails(acct, r["trade_id"])
        api.request(req)
        t = req.response["trade"]
        r["fill_price"] = r["fill_price"] or t.get("price", "")
        if t["state"] != "CLOSED":
            return
        r["exit_price"] = t.get("averageClosePrice", "")
        r["exit_time_et"] = _et(t.get("closeTime"))
        reason = "closed"
        for tid in t.get("closingTransactionIDs", [])[-1:]:
            tx = transactions.TransactionDetails(acct, tid)
            api.request(tx)
            raw = tx.response["transaction"].get("reason", "")
            reason = {"STOP_LOSS_ORDER": "stop", "TAKE_PROFIT_ORDER": "target",
                      "MARKET_ORDER_TRADE_CLOSE": "closed by hand"}.get(raw, (raw or "closed").lower())
        r["exit_reason"] = reason
        r["order_status"] = "closed"
        r["result_pips"], r["result"] = _result(r["pair"], r["direction"], r["fill_price"], r["exit_price"])
        icon = {"win": "✅", "loss": "❌"}.get(r["result"], "➖")
        _reply(r["sid"], f"{icon} Practice trade closed at {reason.upper()}: {r['exit_price']} "
                         f"({r['exit_time_et'][11:]} ET), {r['result_pips']:+} pips, {r['result'].upper()}", loud=True)


def _sync_estimate(r):
    """No order: estimate from 1m candles, same rules as Chad's updates."""
    from modules.trade_tracker import follow
    t = follow({"pair": r["pair"], "direction": r["direction"],
                "entry": float(r["entry"]), "stop": float(r["stop"]), "target": float(r["target"]),
                "sl_pips": float(r["sl_pips"] or 0), "tp_pips": float(r["tp_pips"] or 0),
                "triggered_at": r.get("triggered_at", ""), "filled_at": ""})
    now = datetime.now(NY)
    if t["state"] == "waiting for fill" and (r["day"] < now.strftime("%Y-%m-%d")
                                             or (now.hour, now.minute) > SESSION_END):
        r["result"] = "no fill"
        return
    if t["state"] in ("stop loss hit", "take profit hit"):
        hit_tp = t["state"] == "take profit hit"
        r["fill_price"] = r["fill_price"] or r["entry"]
        r["exit_price"] = r["target"] if hit_tp else r["stop"]
        r["exit_reason"] = "target" if hit_tp else "stop"
        r["exit_time_et"] = f"{r['day']} {t.get('closed_at', '')}".strip()
        r["result_pips"], r["result"] = _result(r["pair"], r["direction"], r["entry"], r["exit_price"])
        if t.get("note"):
            r["order_note"] = t["note"]


def sync(day: str = None) -> int:
    """Bring today's open rows up to date. Returns rows still open."""
    day = day or datetime.now(NY).strftime("%Y-%m-%d")
    try:
        with _lock:
            rows = _read()
        todo = [r for r in rows if r["day"] == day and not r["result"]]
        for r in todo:
            try:
                if r["order_id"] and r["order_status"] in ("pending", "open"):
                    _sync_oanda(r)
                elif r["order_status"] in ("none", "blocked", "rejected", ""):
                    _sync_estimate(r)
            except Exception as ex:
                print(f"  trade log: could not update {r['pair']} ({type(ex).__name__}: {str(ex)[:120]})")
        with _lock:
            fresh = {(x["day"], x["sid"]): x for x in _read()}
            for r in todo:
                fresh[(r["day"], r["sid"])] = r
            _write(list(fresh.values()))
        from modules import sheet_sync
        if sheet_sync.configured():
            msg = sheet_sync.push(day)
            if "failed" in msg:
                print(f"  {msg}")
        return sum(1 for r in todo if not r["result"])
    except Exception as ex:
        print(f"  trade log: sync failed ({type(ex).__name__}: {ex})")
        return 0
