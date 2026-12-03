"""
Google sheet -- the team's shared trade record (Gage's ask, Nov 23; Dec 2:
Telegram + the sheet are the source of truth).

The bot sends trade_log.csv rows to a small script inside the Google sheet
(sheets/apps_script.gs). Rows are matched on Key, so re-sending only updates.
A Weekly tab gets trades / wins / losses / win rate / pips per week.

  .env:
    SHEET_WEBHOOK_URL=https://script.google.com/macros/s/.../exec
    SHEET_SECRET=<same value as SECRET in the script>

Sent automatically when today's rows change (from auto_trader.sync, every
watcher pass), or by hand: py auto_trade.py sheet [all]
Never raises -- a sheet problem must not touch alerts or orders.
"""
import csv
import hashlib
import json
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import pytz

NY = pytz.timezone("America/New_York")
LAST_FILE = Path("status") / "sheet_last.txt"

HEADERS = ["Date", "Posted (ET)", "Pair", "Direction", "Trend D / 4H / 1H", "Zone", "Zone TF",
           "Trade type", "Entry", "Stop", "Target", "Order", "Fill price", "Fill time (ET)",
           "Exit price", "Exit time (ET)", "Exit reason", "Pips", "Result", "Source",
           "Team votes / Chad", "Note", "Key"]
WEEKLY_HEADERS = ["Week of (Mon)", "Trades closed", "Wins", "Losses", "Win rate", "Pips",
                  "Real orders closed", "No fill"]


def configured() -> bool:
    from modules.auto_trader import _env
    return bool(_env("SHEET_WEBHOOK_URL") and _env("SHEET_SECRET"))


def _votes() -> dict:
    """signal_token -> 'Gage invalid, Chad valid' (latest vote per voter)."""
    p = Path("votes.csv")
    if not p.exists():
        return {}
    by = defaultdict(dict)
    with p.open(encoding="utf-8", newline="") as fh:
        for v in csv.DictReader(fh):
            if v.get("signal_token") and v.get("voter"):
                by[v["signal_token"]][v["voter"]] = (v.get("verdict") or "").lower()
    return by


def _row(r: dict, votes: dict) -> list:
    from modules.notifier import short_token
    v = {}
    for tok in (r["token"], short_token("PENDING|" + r["sid"])):
        v.update(votes.get(tok, {}))
    team = [f"{k} {x}" for k, x in v.items() if k != "Chad"] + ([f"Chad {v['Chad']}"] if "Chad" in v else [])
    result = r["result"] or ("open" if r["order_status"] == "open" else "waiting")
    return [r["day"], r["posted_et"][11:], r["pair"].replace("_", "/"), r["direction"],
            " / ".join(x[:4] for x in (r["trend_d"], r["trend_4h"], r["trend_1h"])),
            r["zone"], r["zone_tf"], r["trade_type"], r["entry"], r["stop"], r["target"],
            r["order_status"], r["fill_price"], r["fill_time_et"][11:], r["exit_price"],
            r["exit_time_et"][11:], r["exit_reason"], r["result_pips"], result,
            "OANDA practice" if r["source"] == "oanda" else "estimate (no order)",
            ", ".join(team), r["order_note"], f"{r['day']}|{r['sid']}"]


def _weekly(rows: list) -> list:
    w = defaultdict(lambda: {"n": 0, "win": 0, "loss": 0, "pips": 0.0, "real": 0, "nofill": 0})
    for r in rows:
        if r["sid"].startswith("TEST|"):          # fulltest rows never count
            continue
        d = datetime.strptime(r["day"], "%Y-%m-%d")
        k = (d - timedelta(days=d.weekday())).strftime("%Y-%m-%d")
        x = w[k]
        if r["result"] in ("win", "loss", "flat"):
            x["n"] += 1
            x[r["result"]] = x.get(r["result"], 0) + 1
            x["pips"] += float(r["result_pips"] or 0)
            x["real"] += r["source"] == "oanda"
        elif r["result"] == "no fill":
            x["nofill"] += 1
    out = []
    for k in sorted(w, reverse=True):
        x = w[k]
        rate = f"{100 * x['win'] / x['n']:.0f}%" if x["n"] else ""
        out.append([k, x["n"], x["win"], x["loss"], rate, round(x["pips"], 1), x["real"], x["nofill"]])
    return out


def push(day: str = None, everything: bool = False, force: bool = False) -> str:
    """Send one day's rows (or every row) plus the weekly totals. Skips the
    send when nothing changed since the last one, unless force."""
    try:
        if not configured():
            return "sheet not set up (SHEET_WEBHOOK_URL / SHEET_SECRET missing in .env)"
        import requests
        from modules.auto_trader import _env, _read
        allrows = _read()
        day = day or datetime.now(NY).strftime("%Y-%m-%d")
        rows = allrows if everything else [r for r in allrows if r["day"] == day]
        votes = _votes()
        body = {"secret": _env("SHEET_SECRET"), "headers": HEADERS,
                "rows": [_row(r, votes) for r in rows],
                "weekly": {"headers": WEEKLY_HEADERS, "rows": _weekly(allrows)}}
        sig = hashlib.sha1(json.dumps([body["rows"], body["weekly"]], default=str).encode()).hexdigest()
        if not force and not everything and LAST_FILE.exists() and LAST_FILE.read_text().strip() == f"{day} {sig}":
            return "sheet already up to date"
        if not rows and not everything and not force:
            return "no trades to send"
        resp = requests.post(_env("SHEET_WEBHOOK_URL"), json=body, timeout=30)
        try:
            res = resp.json()
        except ValueError:
            return f"sheet send failed (HTTP {resp.status_code}; is the web app deployed for 'Anyone'?)"
        if not res.get("ok"):
            return f"sheet send failed ({res.get('error', 'unknown')})"
        LAST_FILE.parent.mkdir(exist_ok=True)
        LAST_FILE.write_text(f"{day} {sig}")
        return f"sheet updated ({res.get('rows', len(rows))} trade rows)"
    except Exception as ex:
        return f"sheet send failed ({type(ex).__name__}: {str(ex)[:150]})"
