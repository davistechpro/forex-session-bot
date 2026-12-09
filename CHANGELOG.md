# OPT Bot Changelog

Every change to the bot gets an entry here BEFORE it goes live. This is how we
answer "it used to do X, why doesn't it anymore?" and get back to a version
that worked. (Team decision, Nov 3 call: "every time we take a step forward
we take two steps back.")

## The routine

1. **Save point.** Tag the current code before touching anything:
   `git tag before-YYYY-MM-DD` (add `-b`, `-c` if there's more than one change that day).
2. **One change at a time.** Never bundle a trade-logic change with anything
   else. If two things go in together and something breaks, we can't tell which.
3. **Trade-logic changes get a replay check** (anything in `modules/scan_engine.py`,
   `zone_detector.py`, `trend.py`, `rejection.py`, `confirmation_entry.py`, `setup_planner.py`):
   - before: `py replay_check.py --save before-YYYY-MM-DD`
   - after:  `py replay_check.py --compare before-YYYY-MM-DD`
   - Paste the "N of M reference days changed" line into the entry. If a day
     changed that the change wasn't meant to touch, stop and look first.
   - Chad, chat, chart-drawing and ops changes don't need it.
4. **Write the entry** (template below), commit, then tag the result:
   `git tag <name>-YYYY-MM-DD`.
5. **Revert** = the REVERT line of the entry. Then restart the three windows.

Add a day the team judged to the reference set any time:
`py replay_check.py --add GBP_CAD 2026-10-27 "Gage: wrong 4H zone"`

## Entry template

```
### YYYY-MM-DD  <short name>
TAG:      <tag after>   (previous: <tag before>)
WHAT:     what changed, in trader terms
WHY:      who asked / which trade showed the problem
AFFECTS:  Trade decisions? yes/no. Which pairs, timeframes, post types.
          Side effects we know of.
PROOF:    replay_check result, or the test that shows it works
REVERT:   exact command
```

---

## Open leads

- **Trend accuracy (Gage, Nov 3: "it used to be really accurate").** DONE Dec 8:
  zone-break rule (b1) is live, see entry. The
  trend lookback (Daily 60 / 4H 120 / 1H 200 candles) has NOT changed since
  Sept 9, so "we limited how far it looks back" isn't supported by the
  history. Trend = the most recent push zone on each timeframe, or a later
  rejection of a zone (`modules/trend.py`). Anything that changes which zones
  exist or when they die changes trend. Suspects, in order: the Oct 28 zone fix
  (zones live longer), the Sept 9 invalidation fix, and the overlap rule (a
  new zone overlapping a live one is skipped). Next step: Gage/Steven send
  3-5 wrong-trend posts -> add them as reference days -> replay them on the
  tags around each suspect. UPDATE Nov 10: 5 posts received; two code flaws
  found (rejection touch check, hidden newest push); fix running in shadow.
  If `--why` shows the live trend coming from a push that is many days old,
  there is a third cause: a steady trend with no pullback candle never makes
  a new push, so the trend stays on the old one. That one needs a team rule.

---

## 2026-12-08  Trend version b5 (broken zones flip) -- scoring only
TAG:      b5-test-2026-12-08   (previous: daily-diag-2026-12-08)
WHAT:     New trend version b5 = b1 + a broken zone flips: a supply price
          closed above becomes demand at the same prices (a later close below
          its bottom = bearish); a broken demand becomes supply (a later close
          above its top = bullish). Added to --score, --sweep, --why, --breaks.
          NOT live: the bot still runs b1 (TREND_RULE in .env picks it).
WHY:      --breaks Dec 8: EUR/JPY Nov 5 closed 177.896 back above the demand
          177.827 top it broke Oct 21 (team: bullish); EUR/USD Nov 9 closed
          1.11407 back below the supply 1.1172 bottom it broke Oct 15 (team:
          bearish). No lookback or zone setting fixed either (--sweep 9/11 all).
AFFECTS:  Trade decisions: no (scoring only).
PROOF:    Synthetic EUR/USD pattern: b1 bullish, b5 bearish (flip break Nov 5).
          Real check: py replay_check.py --score / --sweep (paste result).
REVERT:   git revert <this commit>

---

## 2026-12-08  Diagnostics for the two Daily misses (no trade change)
TAG:      daily-diag-2026-12-08   (previous: fills-2026-12-08)
WHAT:     replay_check --breaks PAIR DAY HH:MM [D|4H|1H]: every zone and every
          body-close break the trend rule saw, newest last, plus the result
          with other settings. replay_check --sweep: scores every setting
          (Daily lookback 30/60/120/200 candles; overlapping zones skipped or
          kept; any zone vs most recent zone) against the team's graded calls.
          USD/CAD Dec 8 added as a reference day (team: Daily bullish, 9:30).
WHY:      Under the zone-break rule the Daily is still wrong on EUR/JPY Nov 5
          and EUR/USD Nov 9; need to see which break decided it.
AFFECTS:  Trade decisions: no. Live settings unchanged (b1, Daily 60 candles,
          overlapping zones skipped).
PROOF:    Ran on synthetic candles: lists zones/breaks, sweep prints 16 rows.
REVERT:   git revert <this commit>

---

## 2026-12-08  Trade chat only gets trades OANDA actually filled
TAG:      fills-2026-12-08   (previous: trend-b1-2026-12-08)
WHAT:     With AUTO_TRADE=on, OANDA's practice order decides when a trade is
          ACTIVE: the bot posts PENDING (and places the order); the trade
          chat post comes when OANDA fills it, with the ORDER's entry, stop
          and target and the real fill time/price -- even if the scanner has
          moved on from that zone. No more "placed late" orders: a trade first
          seen already past its entry also goes PENDING + order first.
          Without orders, the fill check now uses the real BUY price for
          longs (ask) and SELL price for shorts (bid), not the middle price.
          Chad's updates/recap report OANDA's result for every practice order
          (fill, stop, target, or "NO FILL" when it expired).
          Trade posts show times in ET ("11:00 AM ET"), not UTC.
WHY:      Dec 8 log: GBP/CAD 9:06 counted as a +16 win in the recap but the
          practice order never filled; GBP/CAD 11:13 posted entry 1.85305 while
          the order sat at 1.85338; four trades went to the trade chat before
          any order existed. Devin: "It should only post when entry is hit".
AFFECTS:  Trade decisions: no (same trades found). WHEN a trade reaches the
          trade chat, and the numbers on it. Chart is text-only if the scanner
          has moved to another zone by the time the order fills.
PROOF:    Mocked run: pass 1 PENDING + order at 1.85338; pass 2 scanner says
          1.85305 and the price check says filled -> nothing posted (order
          still waiting); OANDA fills -> one trade post at 1.85338, "FILLED at
          1.85338 -- 11:22 AM ET"; next pass posts nothing. Bid/ask check: a
          long fills on the minute the ASK reaches the entry, not the middle.
REVERT:   git revert <this commit>  (AUTO_TRADE=off also returns to the price check)

---

## 2026-12-08  TREND: the team's zone-break rule goes live
TAG:      trend-b1-2026-12-08   (previous: admin-alerts-2026-12-08)
WHAT:     Each timeframe's trend (Daily, 4H, 1H) now comes from the team's
          rule: a candle BODY closing above a supply zone = bullish, below a
          demand zone = bearish; the latest such break sets the trend (any
          zone, rejections not counted = version "b1"). Was: the newest zone
          that FORMED (modules/trend.py), which flipped trend when a zone
          appeared, not when one broke. 2-of-3 is unchanged.
          Affects the bot, Chad, the trend board AND the Streamlit app (same
          engine). Shadow mode is off by default now (SHADOW_TREND=old turns
          on a side-by-side with the old rule). replay_check: "old" = the old
          rule, default = whatever is live.
WHY:      Dec 8 USD/CAD: old rule called the Daily bearish off a supply zone
          formed Dec 1 although price never closed below demand -> morning
          long stopped, then a SHORT setup at 12:02; team read bullish all
          day. Devin Nov 11: "the breaking points of a supply and demand zone
          [identify the trend]".
AFFECTS:  Trade decisions: YES -- trend direction on every pair, so which
          setups/trades post. Known misses still: EUR/JPY Nov 5 and EUR/USD
          Nov 9 Daily (both b-versions miss them) -- next to look at.
PROOF:    py replay_check.py --score (Dec 8): old rule 3 of 10 team calls,
          b1-b4 8 of 10. Dec 8 USD/CAD 9:30: all b-versions Daily bullish.
          Replay: py replay_check.py --compare before-trend-b1 (paste result).
REVERT:   TREND_RULE=old in .env + restart (instant), or git revert.

---

## 2026-12-08  Bot errors to Devin privately; recap icons show win/loss
TAG:      admin-alerts-2026-12-08   (previous: fulltest-2026-12-02)
WHAT:     1) Bot errors and health alerts ("watcher stale", "Back to normal")
             go to Devin's private chat with the bot (TELEGRAM_ADMIN_CHAT_ID),
             never the team chats. A pair's scan failing once (OANDA 504
             timeout) is ignored; failing two passes in a row (within 12 min)
             is reported once, then "scanning normally again". Other errors
             are reported as they happen. Team updates no longer mention
             errors. Red-news warnings still go to the team.
          2) Message the bot privately (while vote_listener runs) and it
             replies with your chat id for .env.
          3) Chad's updates/recap: icon = result (✅ target, ❌ stop,
             ⏳ open/waiting), LONG/SHORT in words. Was 🟢 long / 🔴 short,
             read as win/loss.
WHY:      Devin, Dec 8: "my team doesn't need to see that"; the 1 PM recap
          showed a winning short in red and a losing long in green.
AFFECTS:  Trade decisions: no. Chat routing and Chad's wording only.
PROOF:    Mocked errors: one-offs -> nothing; EUR_USD twice in 5 min -> one
          private report; still failing -> nothing; quiet 12+ min -> "scanning
          normally again"; other error -> reported at once.
REVERT:   git revert <this commit>

---

## 2026-12-02  Full end-to-end test command
TAG:      fulltest-2026-12-02   (previous: sheet-2026-12-02)
WHAT:     py auto_trade.py fulltest EUR_USD -- any time of day, one 1,000-unit
          practice trade that fills at once with a 5-pip stop and target:
          test post in OPT CHAD, "placed/filled" and "closed" replies under
          it, OANDA result in the trade log, TEST row in the Google sheet.
          TEST rows never count in the Weekly win rate.
WHY:      Devin, Dec 2: "we need to test" before turning orders on.
AFFECTS:  Trade decisions: no. Runs only when typed.
PROOF:    Mocked run: post -> order (fills) -> close at target -> two
          replies under the post -> sheet row; Weekly stays empty.
REVERT:   git revert <this commit>

---

## 2026-12-02  Google sheet: shared trade record + weekly win rate
TAG:      sheet-2026-12-02   (previous: order-replies-2026-12-02)
WHAT:     The bot sends trade_log.csv rows to a Google sheet the team shares:
          Trades tab (one row per trade: pair, direction, trends, zone, type,
          entry/stop/target, order, fill, exit, pips, result, OANDA or
          estimate, team votes + Chad) and Weekly tab (trades, wins, losses,
          win rate, pips, real orders, no-fills per week). Rows match on Key,
          so re-sends update in place. Sent automatically whenever today's
          rows change (every watcher pass), or by hand:
          py auto_trade.py sheet  /  py auto_trade.py sheet all
          Setup: sheets/apps_script.gs (paste into the sheet, deploy as web
          app) + SHEET_WEBHOOK_URL and SHEET_SECRET in .env.
WHY:      Gage, Nov 23 (log it to Google every day); Devin, Dec 2 (Telegram +
          the sheet are the source of truth).
AFFECTS:  Trade decisions: no. Does nothing until the two .env lines are set.
PROOF:    Mocked test: one row sent, second send skipped (no change); sheet
          script run against a mock: header + row, re-send updated the same
          row (no duplicate), Weekly 1 trade / 1 win / 100%, wrong secret
          refused.
REVERT:   git revert <this commit>  (or blank SHEET_WEBHOOK_URL in .env)

---

## 2026-12-02  Order updates as replies under the trade's Telegram post
TAG:      order-replies-2026-12-02   (previous: chart-tf-2026-11-23)
WHAT:     Practice-order updates now reply under the trade's own post
          instead of a quiet note in OPT CHAD: "order placed" (under the
          PENDING post), "FILLED at ..." and "closed at TARGET/STOP, +16 pips,
          WIN" (under the ACTIVE post once it exists), plus expired / not
          placed / cap reached. Only the close buzzes phones. OPT CHAD is the
          fallback if the post can't be found.
WHY:      Devin, Dec 2: Telegram and the Google sheet are the team's record,
          not the OANDA screen.
AFFECTS:  Trade decisions: no. Only posts while AUTO_TRADE=on.
PROOF:    Mocked test: placed -> reply to setups post; filled and closed ->
          replies to the trades post; close sent with notification.
REVERT:   git revert <this commit>

---

## 2026-11-23  Trade chart uses the zone's own timeframe
TAG:      chart-tf-2026-11-23   (previous: auto-trade-2026-11-30; never installed on Nov 23, re-sent Dec 2)
WHAT:     The chart attached to setups/trades was hard-coded to 1H candles
          ("{pair} 1H candles -- 4H SUPPLY setup"), so every 4H setup showed
          1H candles. It now draws 4H candles for a 4H zone and 1H candles for
          a 1H zone, 8 candles before the zone to 4 after the entry.
WHY:      Nov 17 call: a USD/JPY 4H trade showed 1H candles.
AFFECTS:  Trade decisions: no. Chart image only.
PROOF:    Rendered EUR/USD Oct 29: 9:30 (4H supply) -> 4H candles; 10:30
          (1H supply + short) -> 1H candles with entry/SL/TP, as before.
REVERT:   git revert <this commit>

---

## 2026-11-30  Auto-trading on the practice account (built, OFF) + trade log
TAG:      auto-trade-2026-11-30   (previous: before-2026-11-30)
WHAT:     1) Trade log: every PENDING/ACTIVE trade the bot posts gets a row in
             trade_log.csv (trends, zone, type, entry/stop/target, fill,
             exit, result). Always on. Without an order the result is
             estimated from 1m candles, like Chad's updates.
          2) Orders: with AUTO_TRADE=on the bot sends a LIMIT order to the
             OANDA PRACTICE account when it posts PENDING (or ACTIVE, if it
             never posted PENDING), stop and target attached, expiring
             12:59 PM ET if not filled. Open trades run to stop or target.
             Rails: practice only (no live switch exists), AUTO_TRADE off
             switch re-read every time (no restart), 9:00-12:59 ET, no
             Fridays/holidays, one order per zone per day, max open
             (AUTO_TRADE_MAX_OPEN, default 3). Order, fill and close notes
             go to OPT CHAD quietly.
          3) py auto_trade.py status | test EUR_USD | cancel-test | sync | log
WHY:      Nov 23 + Nov 30 calls; "OPT Bot: Auto-Trading Build Proposal".
AFFECTS:  Trade decisions: no -- which trades post is unchanged; orders only
          copy what posts. Default OFF. New file trade_log.csv (gitignored).
          Not yet: daily Google sheet, 1H/4H overlap rule, pending-order swap.
PROOF:    Mocked-account test: order body (limit, GTD 12:59 ET, SL/TP),
          dedupe, cap at 3, fill -> stop -> -8.0 pips loss in the log.
          On the desktop: py auto_trade.py status, then test / cancel-test.
REVERT:   set AUTO_TRADE=off (orders stop at once); full revert:
          git revert <this commit>

---

## 2026-11-11  Trend board layout + escaped-text fix
TAG:      trend-board-v2-2026-11-11   (previous: trend-board-2026-11-11)
WHAT:     Board is a fixed-width table (▲/▼ per timeframe, 🟢 LONG / 🔴 SHORT),
          holiday note once at the top, scan problems listed under the table.
          Fix: Chad's replies to requests ("mid market update", "Chad,
          trends", recap, oil report) were HTML-escaped but sent without
          parse_mode, so "->" showed as "-&gt;". Now sent as HTML.
AFFECTS:  Trade decisions: no. Presentation only.
REVERT:   git checkout trend-board-2026-11-11 -- chad.py

---

## 2026-11-11  Trend board in Telegram
TAG:      trend-board-2026-11-11   (previous: zone-break-shadow-2026-11-11)
WHAT:     Chad posts a trend board: a FRESH scan of every pair, the same
          run_scan the Streamlit app's "Scan now" calls, laid out like the
          app (Daily/4H/1H + direction; holidays still scanned, marked ⚪).
          Once at ~9:06 in the setups chat, and on request: "Chad, trends" /
          "trend board". Where the zone-break shadow reads a timeframe
          differently it adds a "zone-break test:" line. Purpose: compare the
          app and Telegram button-press for button-press to pin down where the
          trend discrepancy the team sees comes from (stale earlier posts vs
          a different setup/price feed).
WHY:      Nov 11: the team wants the Streamlit app's view in Telegram.
          Checked first: at the same moment the app and the bot give the
          same trends (21 of 21 matched, Nov 11 21:43 vs 21:56) -- same code.
          The board shows the app's view; it does not change any trend call.
AFFECTS:  Trade decisions: no. One extra silent message per day.
REVERT:   git checkout zone-break-shadow-2026-11-11 -- chad.py vote_listener.py

---

## 2026-11-11  Zone-break trend rule in SHADOW (live trading unchanged)
TAG:      zone-break-shadow-2026-11-11   (previous: a70abea + 0fd638d)
WHAT:     The Nov 10 "push fixes" (v2) did NOT fix the flagged posts:
          replay of the 5 posts gave the same trend as live (3 of 10 team
          calls matched either way). Root cause: the bot reads trend from the
          most recent zone that FORMED; the team's rule (recorded Sept,
          restated Nov 11) is a candle BODY CLOSE through a zone -- above
          supply = bullish, below demand = bearish -- holding until the
          opposite break. `modules/trend_v2.py` now has that rule in four
          versions (b1 any unbroken zone, b2 + rejections, b3 most recent zone
          only, b4 + rejections). `replay_check.py --score` scores live, v2 and
          b1-b4 against every team call in one table; `--why` shows all of
          them. Shadow runs the version in SHADOW_TREND (.env, default b1) and
          now posts in the Chad chat whenever any timeframe's trend differs.
          Dashboard: fixed the crash on "TRADE FOUND" (entry has no
          'timeframe' field) and the out-of-date trend caption.
WHY:      Gage + Steven Nov 5-9; Devin Nov 11 ("the breaking points of a
          supply and demand zone [identify the trend]").
AFFECTS:  Trade decisions: NO. Live trend still modules/trend.py.
OPEN:     Which version is the rule (any vs most recent zone; rejections or
          not) is the team's call -- the --score table is evidence, not the
          decision.
REVERT:   git checkout a70abea -- modules/trend_v2.py modules/shadow.py replay_check.py shadow_report.py dashboard/app.py

### 2026-11-11  Dashboard: six package
COMMIT:   0fd638d (Devin). Streamlit Cloud rebuilt on Python 3.14 and the OANDA
          library no longer pulled in `six`; app crashed on load.
AFFECTS:  Dashboard only.

---

## 2026-11-10  Trend v2 in SHADOW (live trading unchanged)
TAG:      shadow-trend-2026-11-10   (previous: chad-v1-2026-11-03)
WHAT:     `modules/trend_v2.py` = the live trend rule plus two fixes:
          A "touch": a rejection only counts if the candle actually enters
            the zone (the written rule). Live code only checked one side, so a
            red candle anywhere above an old supply zone could count.
          B "push": the newest push is taken from every push, including new
            zones the zone list skips because they overlap a live one.
          The watcher runs it side by side on the SAME candles after each
          pass's posts (`modules/shadow.py`): logs every scan to
          status/shadow_DATE.csv and posts a quiet "SHADOW" line in the Chad
          chat when the fix would act differently. `py shadow_report.py`
          lists the day's differences next to the team's votes.
          `replay_check.py`: --trend v2|A|B, --why PAIR DAY HH:MM, and a
          TEAM CHECK score; 5 flagged posts added as reference days with the
          team's read (Nov 5 GBP/JPY, EUR/JPY; Nov 9 EUR/USD, GBP/USD, GBP/JPY).
          `detect_zones(dedupe=...)` parameter added; default = old behaviour.
WHY:      Gage + Steven, Nov 5-9: "marking the right zones but marking
          direction wrong", mostly the Daily.
AFFECTS:  Trade decisions: NO. Live trend still comes from modules/trend.py.
          Adds ~2 s per pair per pass, after the posts. SHADOW_TREND=off disables.
PROOF:    trend_v2 with no fixes == live trend on 400 random series.
          Shadow ran on frozen Oct 29 scans with no errors.
          Replay of the 6 earlier reference days with v2: 0 of 6 changed
          (nothing that was right before moves). The 5 flagged days need the
          desktop (OANDA): py replay_check.py --trend v2.
TO GO LIVE: only after the team confirms from the shadow log; then one line in
          scan_engine.py (import determine_trend from trend_v2), its own
          entry, replay check, tag.
REVERT:   git checkout chad-v1-2026-11-03 -- watch.py modules/zone_detector.py replay_check.py
          (or SHADOW_TREND=off and restart watch.py)

---

## 2026-11-03  Phase 1 + versioning (this entry covers several non-trade changes)

### 2026-11-03  Versioning: CHANGELOG + replay check
TAG:      chad-v1-2026-11-03   (previous: before-2026-11-03)
WHAT:     This file, `replay_check.py` (frozen-candle replays of reference
          days, save/compare), `reference_days.json` seeded with 6 days.
AFFECTS:  Trade decisions: no. Tools only.
REVERT:   delete the files.

### 2026-11-03  Chad is the fourth voter; verdict on the post; Chad chat
TAG:      chad-v1-2026-11-03
WHAT:     Chad's verdict + one-line reason is recorded in votes.csv as voter
          "Chad" and shown ON the bot's post ("Chad: ✅ VALID -- reason")
          above the team's votes. His full review goes to a separate Chad
          chat (TELEGRAM_CHAD_CHAT_ID) with a link to the post; without that
          setting he replies under the post as before. Scorecard never counts
          Chad as team.
WHY:      Nov 3 call (Gage): main chat should show trades, not Chad; Chad's
          read should be captured like the team's.
AFFECTS:  Trade decisions: no. Posts get edited once more (Chad's line).
REVERT:   git checkout before-2026-11-03 -- modules/agent_reviewer.py modules/notifier.py vote_listener.py modules/scorecard.py

### 2026-11-03  Chad always commits (no UNSURE), 25-word reason
TAG:      chad-v1-2026-11-03
WHAT:     trade_reviewer.md v1.0: VALID or INVALID only; open questions are
          graded the way the bot currently works and flagged after "Check:".
          Two Oct 27 questions added to the open list. Reason line ≤ 25 words.
WHY:      Gage, Nov 3: "it should be him saying valid or invalid."
AFFECTS:  Trade decisions: no. Chad's agreement score now counts every post.
REVERT:   git checkout before-2026-11-03 -- agent/trade_reviewer.md

### 2026-11-03  Session disagreement report
TAG:      chad-v1-2026-11-03
WHAT:     ~1:05 PM Chad posts (Chad chat, else setups) every post where the
          team or he disagreed with the bot or each other, the rule it comes
          down to, and proposed rules a teammate stated. Manual:
          `py chad.py --now disagreements`.
WHY:      Nov 3 call: stop reading votes out on calls.
AFFECTS:  Trade decisions: no.

### 2026-11-03  Gate (built, OFF)
TAG:      chad-v1-2026-11-03
WHAT:     CHAD_GATE=on makes Chad review a TRADE before it posts; INVALID holds
          it (Chad chat only). Timeout/error = post anyway. Default off.
WHY:      Phase 3 of the Nov 3 plan; turn on when Chad's agreement with the
          team holds ~90% (Gage's bar).
AFFECTS:  Trade decisions: ONLY when switched on. Adds 20-60 s before a trade posts.
REVERT:   CHAD_GATE=off in .env, restart watch.py.

### 2026-11-03  Charts in ET; ⚪ holiday line
TAG:      chad-v1-2026-11-03
WHAT:     Chart axis and boxes drawn in New York time (title says "times in
          ET"). Morning note's not-trading line starts with ⚪.
WHY:      Devin (17:00 = 1 PM confusion), Steven (holiday bubble), Nov 3.
AFFECTS:  Trade decisions: no. Chad's chart-time warning in trade_reviewer.md
          is now outdated but harmless (BOT FACTS are ET either way).

### 2026-10-29  Watcher crash fix (charts drawn off-screen)
TAG:      chad-v1-2026-11-03 (first committed here; was on the desktop since Oct 29)
WHAT:     matplotlib uses the Agg backend instead of Tk.
WHY:      "Tcl_AsyncDelete" killed the watcher right after the first posts
          (Oct 21, 22, 29 "9:05 freezes").
AFFECTS:  Trade decisions: no. Stability.

---

## Backfill (before this log existed, from git history and call notes)

### 2026-10-28  Prompt-size fix
TAG:      chad-fix-2026-10-28 (commit 25d0553)
WHAT:     Errors stored as one short line; Chad's day data capped.
WHY:      OANDA 504 page (190 KB) saved as a scan error -> Chad prompt 1.76M tokens.
AFFECTS:  Trade decisions: no.

### 2026-10-28  Zone wick-before-ready fix  ** TRADE LOGIC **
TAG:      chad-fix-2026-10-28   (previous: before-2026-10-28 = 9387a72)
WHAT:     A wick into a zone no longer kills it before the zone is ready
          (push candle + next candle of its timeframe closed). A body close
          through the zone still kills it any time.
WHY:      Gage's Oct 20 rule; GBP/CAD Oct 27 fell back to an old Friday 4H.
AFFECTS:  Trade decisions: YES. All pairs, all timeframes, including the
          zones trend is read from. More zones stay alive; newer zones that
          overlap a still-live one are skipped (GBP/CAD Mon 5 PM 4H vanished).
          Suspect for the trend complaint -- see Open leads.
PROOF:    why_no_post GBP_CAD 2026-10-27 picks the Mon 5 AM 4H 1.86995-1.87242.
          No replay check existed yet.
REVERT:   git checkout before-2026-10-28 -- modules/zone_detector.py modules/scan_engine.py

### 2026-10-28  Chad: short reviews, on-request updates, self-review, team rules
TAG:      chad-fix-2026-10-28
AFFECTS:  Trade decisions: no.

### 2026-10-22  Chad ops, Friday test day (Oct 23 only), oil from NYMEX WTI
TAG:      chad-ops-2026-10-22, friday-test-2026-10-23
AFFECTS:  Trade decisions: Friday Oct 23 only (scan_engine TEST_FRIDAYS).

### 2026-10-20/21  Chad reviews every post; trend direction shown on posts
TAG:      safe-2026-10-20 (f9706ac)
AFFECTS:  Trade decisions: no.

### 2026-10-12  No scanning on weekends   ** TRADE LOGIC (calendar) **
COMMIT:   553e25d

### 2026-10-08  Zone must wait for the NEXT candle of its timeframe   ** TRADE LOGIC **
COMMIT:   4b8b3f8   WHY: Gage, Oct 8.
AFFECTS:  Entries only (when a tap counts). Not trend.

### 2026-10-08  Setups 9 AM start; PENDING vs ACTIVE; setup voting
COMMITS:  388cac1, 932fb0f, 70f2ad8

### 2026-10-01  Setups/trades chat split, wait for zone candle close, cascade fix   ** TRADE LOGIC **
COMMIT:   40f36d1

### 2026-09-25  Aligned to Jordan's Strategy v3   ** TRADE LOGIC (large) **
COMMIT:   cfa102f
WHAT:     First-touched entry, doc 4.2 stop cascade, 4H wick tap today,
          confirmation at the 1m zone 8/16, 7-day zone age limit (entries,
          not trend), Friday/holiday calendar.

### 2026-09-15 / 09-17  Entry selection, cascade, wick tolerance   ** TRADE LOGIC **
COMMITS:  50452e9, f4f9f03

### 2026-09-09  2-of-3 trend agreement; zone invalidation direction fixed   ** TRADE LOGIC **
COMMITS:  0db99bf, 8b084fc
WHAT:     The trend rule and lookbacks (D 60 / 4H 120 / 1H 200) date from here.
