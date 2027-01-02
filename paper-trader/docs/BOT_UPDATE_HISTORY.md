# Paper Trader update history

Resume file for a later session. If context or data resets, read this file first, then `docs/OPERATOR_EBOOK.md`. Do not print `.env` values.

## Request (2026-12-20)

Rick asked to update the trading bot and to keep this history so a later session, including Sonnet 5.5, can finish the whole bot if data runs out.

The requested upgrade covers:

- Paper-only risk firewall before any order path
- Idempotent paper order ids and restart reconciliation
- Quants and Volume Spikes regime, RVOL, z-score, squeeze, CVD, locked arrows
- Multi-channel alerts that do not block fills
- Desk controls for alerts, kill switch, and operator ebook download
- Operator ebook in Markdown and PDF
- Windows package and a 6-step runbook

## Safety that must stay true

- Paper only. Live stays locked. No broker orders.
- Auto-trade stays off on startup.
- Missing quotes, bid, or ask stay unread. Never invent a price or a spread.
- Do not print secrets.
- Existing desk tabs, quote feeds, and paper ticket rules stay in place.

## Base

- Computer repo: `/agent/repos/software`
- Start branch: `cursor/quants-zoom-lock-a2d1` at seal 2.1.36
- Work branch: `cursor/institutional-bot-update-a2d1`
- Phone repo `/agent/repos/mac-pro-promo` is a separate published app. Computer phone files are rebuilt by `tools/stamp_version.py`.

## Already in the desk before this update

- Quants tab: `web/volume_spike_engine.js`, `web/volume_spike_ui.js`
- Paper sizing: `paper_trader/sizing.py`, max risk 1%, max notional 18%, ATR stop 1.5
- Desk breaker: `BREAKER_DROP = 0.05` in `paper_trader/server.py`, button Sell all · Stop buys
- Live lock: clicking Live changes nothing
- Start: `Start-Paper-Trader.bat` or `python -m paper_trader serve` at `http://127.0.0.1:8765/`

## This update

Status: implementation landed on `cursor/institutional-bot-update-a2d1`. Seal target 2.1.37.

- [x] `paper_trader/risk_manager.py` gates paper buys
- [x] `paper_trader/order_lifecycle.py` idempotent client order ids and restart reconcile
- [x] `paper_trader/alert_dispatcher.py` queued Discord, Telegram, webhook, and local test alerts
- [x] Quants regime uses ADX, ATR percentile, and dollar volume; chop and illiquid bars do not lock new arrows
- [x] Desk panel Notifications & Alerts, kill switch, ebook download
- [x] `docs/OPERATOR_EBOOK.md` and `docs/Institutional_Trading_Bot_Manual.pdf`
- [x] Tests for risk block, duplicate order id, alert queue, ebook files
- [x] Seal bump to 2.1.37, phone rebuild, zip
- [ ] Commit, push, pull request

Left unchanged on purpose:

- Live remains locked. No broker order route was added.
- The existing 5% Sell all breaker remains.
- Discord and Telegram stay off until `.env` keys are set.
- A later Sonnet 5.5 session should read this file before changing the desk.

## Resume steps

1. `git -C /agent/repos/software status` and read this file.
2. Keep Live locked. Do not add a broker order route.
3. Finish any unchecked item without rewriting the existing desk.
4. Run `python -m pytest paper-trader/tests/test_risk_manager.py paper-trader/tests/test_alert_dispatcher.py paper-trader/tests/test_order_lifecycle.py` and `node paper-trader/tests/volume_spike_engine.test.js`.
5. Stamp the next seal only after tests pass.
6. Leave a Windows 11 PowerShell runbook in the reply.

## Seal 2.1.52

- The desk has a session price box. Outside regular hours it shows AFTER HOURS and the best real after-hours price the feed publishes.
- The box refreshes while the desk is open. When Schwab publishes a bid and an ask, best buy is the ask and best sell is the bid. Otherwise the best price is the last real print. A missing price stays unread.
- When regular hours open, the box switches to REGULAR HOURS and uses the regular-session price.
- Live stays locked.

## Seal 2.1.51

- AFTER HOURS turns orange when it is on.
- With AFTER HOURS on, paper futures can trade while the futures night session is open, including Sunday evening.
- A night futures buy waits until that future is GREEN on the closed-bar read. RED stays refused.
- The night board ranks the best GREEN futures. Circle 1 is the best night trade.
- Stock orders still follow the stock clock. Live stays locked.

## Seal 2.1.50

- The command bar has an AFTER HOURS button. It starts off, so the desk stays the same until you press it.
- With AFTER HOURS on, paper stock and ETF orders can trade from 4:00 PM to 8:00 PM Eastern on a trading day.
- The fill uses the real after-hours print. A missing or stale print stays unread. No price is invented.
- The weekend, the maintenance pause, and regular options hours stay as they were. Live stays locked.

## Seal 2.1.49

- Working option orders no longer stack copies of the same contract while the market is closed.
- Opening the desk keeps one working order per contract and drops the later duplicates.
- Options Auto buy skips a symbol that already has a working order.
- Scanner lists mark the best three products with circle 1, circle 2, and circle 3. That includes Daily scan, Fire 5, Product Scan, Squeeze scan, Rank Board, Scout Sheet, Quants, Range Print, Cycle Desk, Forecaster, Desk Pool, Lean Book, and Latch Desk.

## Seal 2.1.48

- Circle 1, 2, and 3 sit beside the Buy or Sell button for the best trades on Options and on Journal buy and sell signals.
- Circle 1 is the best trade on that list. A missing chain stays unread and gets no circle.
- Manual Options trades still need Confirm, then Buy or Sell.
- Options Auto buy opens the circle 1 structure. Options Auto sell closes a call or put at its stop or first target, and closes a credit spread after half the credit. A butterfly stays buy only.

## Seal 2.1.47

- Options has Buy and Sell. A call or put Sell closes a long you hold. Sell opens a put credit spread or a call credit spread. Buy closes that spread.
- A butterfly is buy only. Selling a butterfly is refused.
- Buy and Sell on a strategy use the best expiration and strike from the real Schwab chain. A missing bid, ask, or chain stays unread.
- Journal records the buy or sell fire, including a working or refused order.

## Seal 2.1.46

- Every paper stock, ETF, crypto, and option fill teaches the learn book on closed bars. A refused order is not a trade.
- A closed paper trade records the win or loss against the buy setup and rule. After two closed trades that lost more than they won, the next Auto buy waits for a closed-bar buy setup.
- Background learning covers every desk tab, including Quants & Volume Spikes, Range Print, and Notifications & Alerts.
- Opening the desk restarts the score if an older learner is missing a shipped page.
- The score keeps going while the computer is on and you are signed in. A phone tab pauses when you leave it. Closed bars only.

## Seal 2.1.45

- Strike engine uses the real underlying price and the Schwab chain. A missing price or chain stays unread. The ladder is not filled from 450.
- Each strike, scanner, best-contract, and chain row has a Buy button. Green Buy has a real Schwab ask. Red Buy is refused. Strike, expiry, and days of expiration show on the row.
- This desk buys calls and puts only. Sell and Options Auto sell are off.
- Journal records when a manual buy or an Options Auto buy fired, including a working order or a refused unread fire.

## Seal 2.1.44

- Options Auto buy and Options Auto sell show GREEN AUTO BUY and GREEN AUTO SELL when they are on.
- Confirm shows MANUAL GREEN. Buy buttons are large and green. A scored best-contract row shows GREEN.
- A missing Schwab chain stays UNREAD. No contract is invented.

## Seal 2.1.43

- Journal lists paper option buys and sells with the stock fills. Why says option manual, option auto buy, or option auto sell.
- Options Buy and Sell use the real Schwab ask and bid. A missing bid, ask, or chain stays unread. No contract is invented.
- Options Auto buy and Options Auto sell walk the desk option products. One contract per product. Spreads stay research-only.
- Outside options hours, a paper option order stays working in Journal until it can fill.
- Broker balance reads Paper, Schwab, Alpaca, Tradier, IBKR, or Coinbase. A missing key stays unread. Paper balance is the desk equity, not a sample 25000.
- Live option orders stay locked. Shadow paper stays the default.

## Seal 2.1.42

- Press Scan waited only 25 seconds, while the Safe check alone may take 20 seconds. The scan now waits up to 70 seconds, and a late finish cannot paint DESK GREEN after a timeout.
- A saved "Breaker tripped" auto block is cleared when the paper breaker is armed again.

## Seal 2.1.41

- Windows embeddable Python has no tzdata package. Quotes and the 23/5 session guard now load the packaged America/New_York zone, the same path the rest of the desk already uses.
- A missing system zone no longer stops install with `No module named 'tzdata'`.

## Seal 2.1.40

- Best contract per product scores each liquid strike from 0 to 100 using volume and open interest, delta, gamma, theta, and vega.
- The matrix and chain viewer show that score with volume, open interest, and the greeks. The highest scored strike is highlighted.
- Options Tools use sliders and show modeled greeks, cones, and a PoP estimate from the numbers you enter.
- Send Test Alert names score, volume, open interest, and greeks as unread. Send Alert on a scored row includes the real chain fields.
- A missing greek or unread IV rank stays unread. No contract is invented.

## Seal 2.1.39

- 23/5 session guard blocks weekend and maintenance equity orders and forces limit-only outside the core session.
- Schwab client reads quotes, chains, balances, and working orders. Shadow paper fills use bid and ask when both are real.
- Multi-style options picks and Options Tools sit on the existing Options tab. Missing chains stay unread.
- Command bar shows session, token countdown, latency, equity, day PnL, and drawdown. Live still needs two confirmations.
- Kill switch turns Live off and tries to cancel working Schwab orders.
- Operator ebook and `docs/Schwab_Institutional_Bot_Manual.pdf` match this seal.

## Seal 2.1.38

- Quants Daily loss circuit breaker stops new buys and can trip the desk stop.
- Weekly drawdown uses the Denver-week start equity, not the day start.
- A stale quote refuses a new buy. The Trade panel shows the refusal before Send.
- Header, Signals version, zip, and install seal are stamped together.
- Process matrix paints GREEN or RED for each of the 20 processes after the Safe check.
- Live Trading can be turned on after Schwab Connect and Confirm. Paper stays the default. Restart clears Live. Auto stays paper. Crypto stays paper.

## Known limits

- The computer quote path has no bid or ask. The spread guard rejects a buy only when both bid and ask are present and the spread is wider than the cap. An unread spread is recorded and does not invent a number.
- The existing desk breaker still sells all and stops buys after a 5% Denver-day drop. The new risk firewall also refuses new paper buys after a 2% daily drawdown. Both stay on.
- Discord and Telegram send only when the matching `.env` keys are set. A test alert still queues locally when they are blank.

## 2.2.0-AI (2027-01-02)

New features live in `paper_trader/ext_*.py` and `web/ext_*`, loaded by `paper_trader/ext.py`. AI code is `paper_trader/ai_*.py` with re-exports in `backend/`. Execution rules are in `desk_exec.py`, `execution_guard.py`, `market_calendar.py`, `schwab_adapter.py`, and `reconciler.py`. Rebuild the manual with `python tools/build_ebook_pdf.py --render`. The bundled Windows runtime has no numpy, so desk code must stay pure Python.
