# Paper Trader 2.1.64-AI
# User and Operations Manual

This manual describes the computer desk in Paper Trader 2.1.64-AI. Every rule below was read from the running desk code: the page markup, the chart and tool engines, the quote and breadth feeds, and the paper execution path.

Paper is the default. A missing quote, chain, or breadth print stays unread. The desk does not invent a price, a dark-pool book, or an implied volatility.

This manual is an operations guide for the paper desk. It is not a forecast and not a promise of a result.

## How to read a page

Each tab is written in the same six parts:

1. Purpose and core logic
2. Exact math, formulas, and thresholds
3. Every metric, label, and visual element
4. Buttons and interactive controls
5. Paper versus live, and data dependencies
6. How to use it

Closed bars are the decision bars. A forming bar can move on the screen and does not lock a closed-bar read. On stocks, ETFs, and futures, the last daily bar is forming when its date is today in America/New_York. Crypto uses the UTC day. The paper day used by the circuit breaker is the America/Denver calendar date.

## Shared desk rules

### Edge, the seven closed-bar checks

Edge is the desk buy gate used by Trade, Squeeze scan, Fire 5, Rank Board, Scout Sheet, and Best setup. It needs at least 52 closed bars. Checks are scored on closed bars only.

1. True momentum main is above -10. True momentum uses length 14, calculation 5, smooth 3. The oversold bound is -10.
2. True momentum main is above its signal.
3. Five squeeze dots, or the bar is currently in a squeeze.
4. Squeeze momentum is above zero.
5. CCI 50, CCI 14, and CCI 5 are all above +100, and at least one of them crossed into +100 on this closed bar.
6. Volume Wave direction is up, and the bar has volume. Missing volume fails this check.
7. VIX is falling: the latest real VIX daily close on or before the bar date is strictly below the prior VIX close. A missing VIX series fails this check.

Ready is 5 of 7. Aim is 6 of 7. Fire is 7 of 7. A Fire buy in the Edge record fills at the next open. The record exit is the next open when squeeze momentum drops below zero, or when the close breaks a trailing stop 2.5 average true ranges under the best close. The Edge record charges 10 basis points each way.

VIX comes from a real ^VIX or .VIX series. TICK, ADD, TRIN, and VOLD are not part of the seven Edge checks.

### Paper fill size

A paper buy does not spend all cash. Size uses ATR risk.

- Default mode: ATR times 1.5 stop distance, at most 1 percent of equity at risk, and at most 18 percent of equity in the name.
- Shares = equity times risk percent, divided by the stop distance, then capped by cash and by the 18 percent notional cap.
- Risk percent is 1 percent. The 2 percent sizing choice is capped back to 1 percent. Cash all-in is banned.
- If ATR is missing, the stop distance falls back to 1 percent of price.
- A computer market fill uses the latest real trade, 5 basis points of slippage, and the fee. The default fee is 5 basis points.
- When Schwab bid and ask are both real, the shadow fill can use those prices.
- A protective stop and a take-profit are attached on a paper buy: stop at entry minus 1.5 ATR, take-profit at entry plus 3 ATR.

New stock, ETF, and futures buys round down to whole units. See chapter 31.

### Fixes in 2.2.0-AI

- Strategies text and the chart flag both count seven Edge checks.
- The Best setup note says 2 new buys per Denver day.
- The Strategies board scores Edge with real VIX bars, like every other page.
- Every Master 401k card uses the same IRS limits and names the year and source.
- The Yes sheet describes ATR sizing.

Chapters 29 to 34 cover the AI engine, the walk-forward backtest, execution guards, order blocks and Rung Desk, Self-Healing, and Journal paging.

# Shared header and desk chrome

## 1. Purpose & Core Logic

The header identifies the open market and the desk state. Home shows the quote, the fear and greed clock, the index tape, the session price, Connect, and the command bar. Other main pages keep the quote and the Kill switch in the top nav. This chrome is status and routing. It does not place an order by itself.

## 2. Exact Math, Formulas & Thresholds

Fear and greed uses the last 20 bars.

- Position = (last close - window low) / (window high - window low).
- Thrust = clamp(0.5 + change / 0.3, 0, 1), where change is last close / first close in the window - 1.
- Score = round(100 * (0.65 * position + 0.35 * thrust)).
- Fear is 35 or lower. Greed is 65 or higher. Otherwise Neutral.

The index tape shows YM, RUT, NQ, and ES. The RUT chip requests RTY. Change is last versus the prior close. A move of 0.5 percent or less is treated as flat. A missing print stays as a dash.

Outlook on Home reads SPY closed bars. Day uses EMA 21 and EMA 50. Week uses EMA 10 and EMA 21. Month uses EMA 5 and EMA 10. Each horizon starts at 5 and adds or subtracts for close versus the slow and fast averages, the fast average versus the slow average, the 5-bar return versus 0.4 percent and 1.5 percent, and squeeze momentum. The board is the rounded mean of ready horizons. A Tide Alert forces Stay flat. Board 7 or higher is Go long. Board 4 or lower is Short bias and Stay flat. Otherwise Stay flat. Two ready horizons are required.

Session price prefers the regular session during cash hours and pre-market or after-hours prints otherwise. Best buy is the ask when present, else the last. Best sell is the bid when present, else the last. A missing print stays unread.

Command-bar Day is equity minus the breaker start equity. Drawdown is (start - equity) / start when equity is below the start.

## 3. Every Metric, Label & Visual Element

- Seal: Paper 2.1.64-AI.
- Quote: symbol, last, change, as-of, and mood label such as Neutral 62.
- A quote older than 120 seconds is marked stale.
- Mood clock needle, 0 to 100.
- Index chips: YM, RUT, NQ, ES.
- Session box: session name, best price, bid and ask, and a note.
- Command bar, visible on Home: SHADOW PAPER, session, AFTER HOURS, token, latency, Equity, Day, DD, SHADOW PAPER or live control, ebook download, and KILL SWITCH.
- Connect and Test, with OFF or a connected status.
- Outlook: Day, Week, Month, each with a score and a stance.

## 4. Buttons & Interactive Controls

- Home, Chart, Markets, Trade, Tools change the main page.
- Kill switch in the top nav clicks the Home KILL SWITCH button.
- Index chips open that market.
- Connect opens Schwab, or disconnects if already connected. Test checks the link.
- AFTER HOURS allows stock after-hours and the futures night path when the print is real.
- Outlook refresh reloads the SPY outlook.
- The live control opens a two-step confirm. Paper stays the default until that confirm.

## 5. Paper vs Live & Data Dependencies

Quotes come from the desk quote feed. Schwab can overlay session bid and ask after Connect. Breadth for TICK, ADD, TRIN, and VOLD needs Schwab. VIX can paint from Yahoo ^VIX. Live arming is memory-only. A restart returns the desk to paper.

## 6. How to Use It Most Efficiently

Start on Home. Confirm the quote is current, the session box has a real print, and the breaker is armed rather than tripped. Use Connect and Test before you expect NYSE breadth or an options chain. Leave paper on unless you have deliberately completed the live confirm.

## New in 2.2.0-AI

The AI DESK pill shows regime, model state, and latency. Train / Verify AI sits beside it on Home. The exchange session badge shows whether the open market is trading, in Denver time.

# 1. Home

## 1. Purpose & Core Logic

Home is the launcher and the account page. The quote, session price, Connect, equity, and the large Kill switch live here. Home does not rank markets. It opens the other pages.

## 2. Exact Math, Formulas & Thresholds

Home itself has no ranking formula. The mood, outlook, session, and tape math are the shared header rules above.

## 3. Every Metric, Label & Visual Element

Six tiles: Chart, Markets, Trade, Tools, Options, and Master 401k. Each tile has a one-line description. The command bar shows paper mode, session, equity, day change, and drawdown.

## 4. Buttons & Interactive Controls

Each tile opens that page. Options and Master 401k open those Tools pages. KILL SWITCH runs the halt path described in the Kill switch section.

## 5. Paper vs Live & Data Dependencies

Home shows paper equity. The live control is on this page. A missing quote stays blank.

## 6. How to Use It Most Efficiently

Open Home first. Read the quote, Neutral or Fear or Greed, equity, Day, and DD. Press Download Operator Ebook on Home to open this manual. Then open Chart or Tools. Use the tiles. The Home tiles are not a buy signal.

## New in 2.2.0-AI

The AI Desk card shows regime, win probability, meta-label, consensus, and model state, with a Train / Verify AI button.

# 2. Chart

## 1. Purpose & Core Logic

Chart draws the open market and the study stack. It is a closed-bar review page. Paper arrows can mark orders. Chart does not send a live order.

## 2. Exact Math, Formulas & Thresholds

Original timeframes: 1m, 5m, 15m, 30m, 1h, 4h, 1D, 1W, 1M, 1Q. John Carter timeframes: 5m, 30m, 39m, 78m, 195m, 1D, 1W. Starred Carter frames are 30m, 195m, and 1D. Default frame is 1D.

Zoom stops are 30, 50, 80, 120, 180, 260, 400, and 700 bars. The default is 180 bars. Zoom in shows fewer bars.

Price studies:

- SMA stack: 5 white, 9 cyan, 14 yellow, 50 blue, 100 gold, 200 red.
- True momentum 14 / 5 / 3.
- Squeeze length 20. Compression dots count consecutive squeeze bars. An alert is 5 dots or a current squeeze.
- CCI 50, 14, and 5.
- Volume Wave defaults: n 6, ATR multiplier 0.7, average length 6, SMA.
- Auto Fib overlay is always drawn from confirmed closed pivots. Pivot width is 5 on 1m and 5m, 4 on 15m and 30m, 2 on 1M and 1Q, and 3 otherwise. Retracements are 0, 0.236, 0.382, 0.5, 0.618, 0.786, and 1. Extensions include 1.272 and 1.618.

Big 4 candles need 8 confirmed closed bars. Entropy above 0.85 forces CHOP / NO TRADE. All four pillars bullish is BIG 4 BULL FIRE. All four bearish is BIG 4 BEAR FIRE.

Chart boxes:

- TICK, ADD, and VOLD are bullish above 0.
- TRIN is bullish below 1 and bearish above 1.
- VIX is bullish when the change is below 0.
- A missing print stays No feed.

Chart flags: trend is bullish when close is at least SMA 50 and SMA 50 is at least SMA 200, and bearish on the inverse. Breakout and breakdown use the 20-bar high and low.

## 3. Every Metric, Label & Visual Element

Back, chart title, position chip, layer legend, session line, Carter bar, original bar, zoom label, Layers, status flags, chart read, signal strip, Chart boxes, Desk boxes, Next pages, and the study panes. Desk boxes include VWAP day, week, and month, big4indicator, Bollinger percent B 20, Stage, Lane Align, Range Seat, and Cycle. The Chart key explains candle colors, cyan volume dots, Ready Aim Fire marks, and the study stack. The forming bar may shift. Closed history does not repaint.

## 4. Buttons & Interactive Controls

Timeframe buttons change the chart. Zoom in and Zoom out change the shared bar window. Layers opens the toggles. Defaults on: Edge stop and Fire arrows, Ready Aim Fire, Big 4 candles, support and resistance, VWAP, SMA stack, 200 EMA, and volume plus POC. Defaults off: EMA 50 trend, high close low, fast slow, lesson arrows, and chart notes. Study roll and Open change the panes. Clicking a candle fills the chart read. Next pages open Tools docks.

## 5. Paper vs Live & Data Dependencies

Bars come from the desk bar feed. Intraday frames load their own history. NYSE breadth needs Schwab Connect and indicator entitlement. VIX can paint without those four chips. Chart review works in paper. It does not unlock live orders.

## 6. How to Use It Most Efficiently

Keep 1D when you are checking Edge, because Auto and the daily scanners read daily bars. Use 39m, 78m, and 195m for the Carter review. Lock zoom after you set it. Read Chart boxes after Connect. Treat a Fire arrow as a review mark, then confirm on Trade.

## New in 2.2.0-AI

AI Regime & Meta-Label under Layers is off by default and works on 1D. It shades stored regimes and labels Fire arrows with the win probability. Stored history is never rewritten. Order blocks and Rung Desk are described in chapter 32.

If the quote feed fails, the desk retries once and tries other date ranges. After that the chart shows the last real bars marked STALE, and buys wait for a fresh quote. Markets without daily history, such as MCL, get daily bars built from hourly bars. Intraday charts hold up to 1,500 bars. 39m, 78m, 195m, and 4h bars start at the session open: 9:30 ET for stocks, 6 PM ET for most futures, and midnight UTC for crypto. Weeks start Monday. Cached timeframes open at once and refresh in the background. Pop-out charts have their own timeframe buttons and Reload. The session box reads FUTURES SESSION, FUTURES CLOSED, or 24H MARKET.

# 3. Markets

## 1. Purpose & Core Logic

Markets is the watch and scan page. It holds pins, the daily scan, today's names, Fire 5, Desk Cards, Tide Go Long 5, and shortcuts into Cycle, Forecaster, Product Scan, and Lean Book. It ranks names for review. It does not fill an order.

## 2. Exact Math, Formulas & Thresholds

Pin limit is 24. A scan name qualifies when it has at least 20 samples and a match rate of at least 60 percent. Best picks keep up to 5 names, fill the first 3, and keep a name within 5 rate points of the best.

Fire 5 requires an Edge Fire or an Edge buy, at least 20 samples, and a rate of at least 60. At most 5 names. Fire Precision is 0 to 100: check score share times 40, plus 25 for Fire, 12 for Aim, or 6 for Ready, plus 12 if big4 is bullish, plus 10 for an open lane or 4 for a soft lane, plus 8 for a high seat or 4 for a mid seat, plus 5 for a fresh fire, plus 3 for a seat trail.

Search returns up to 40 matches. Categories are crypto, stock, ETF, and future.

Tide Alert turns on when sector drain is present and either weekly tide or index soft is present. When Tide is on, new Edge longs wait. Go Long 5 is a review list, not Fire 5. The desk is long only.

## 3. Every Metric, Label & Visual Element

Pins, Pin this market, Rank Board teaser, Scanner on or off, scan note, scan pins, today's five, Fire 5, Desk Cards, Tide note, Go Long 5, Cycle lists, shortcut buttons, search, type, and results. Circle 1 is the best name on a ranked list. Circle 2 and circle 3 are next.

## 4. Buttons & Interactive Controls

Pin this market toggles the open symbol. Scanner on turns the daily scan on or off. A chip opens that market. Rank Board Open opens the Rank Board dock. Refresh Tide and Refresh Cycle rerun those lists. Search waits briefly, then filters. Desk Card buttons choose Auto by type, Stock Fire Card, or Coin Seat Card.

## 5. Paper vs Live & Data Dependencies

Scan and Fire 5 use daily bars and the lesson match. A buy still needs the Trade Yes. Missing bars drop a name from the list.

## 6. How to Use It Most Efficiently

Wait for the scanner to finish. Pin the names you will watch. Open Circle 1 and Fire 5 on the Chart. Use Go Long 5 only as a pressure review while Tide is on. Place the paper order on Trade.

## New in 2.2.0-AI

Each chip adds AI probability and regime. Meta PASS with a win probability of 65 or more adds 12 to Fire Precision, capped at 100.

# 4. Trade

## 1. Purpose & Core Logic

Trade is the paper execution page. It shows the Edge call, the account, the ticket, working orders, Auto paths, the breaker, and session replay controls. This page is execution-focused and risk-focused.

## 2. Exact Math, Formulas & Thresholds

Edge uses the seven checks above. Ready 5, Aim 6, Fire 7.

Buy gates include: breaker clear, Tide clear, lane clear, scanner finished, daily buy room, the name on today's best or Fire 5, and one buy per symbol per day. Ordinary daily buy room is 5. Best setup room is 2. A quote used for a market buy must be no older than 120 seconds during the cash session, or 15 minutes for delayed futures quotes.

Confirm Lock, when Fire 5 Auto or Best setup is on, requires Edge Fire, Fire Precision at the card floor, default 80, Lane open, and Range Seat mid or high.

Ticket types are market, limit, stop, and stop limit. Time in force is DAY or GTC. A DAY working order lasts through its session. Resting orders can be placed at any hour and fill only in session. A buy stop must sit above the last price. A sell stop must sit below the last price.

Risk firewall defaults that refuse a new buy, without selling the book: daily drawdown 2 percent, weekly drawdown 5 percent, 3 consecutive losses, 5 open positions, 90 percent exposure, 18 percent in one name, and a 15 basis point spread cap when bid and ask both exist.

The separate desk breaker trips at a 5 percent paper equity drop from the Denver day start, or at the Quants daily loss percent if that percent is lower. Default Quants loss is 5 percent.

Strategy settings defaults: fast 10, slow 30, RSI 14, starting cash 10000, fee 5 basis points, stop 8 percent. Those settings apply on Reset session. Stop 0 turns the percent stop off. RSI 0 turns RSI off.

## 3. Every Metric, Label & Visual Element

Signal, Edge call and score, seven checks, Gate Print, plan, Edge record, Edge timeframe chips, Equity, Cash, Position, Session, last fill note, ticket preview, working-order table, breaker note, Safe list, internals pill, and status line. The Live button on this row is a status lock. It does not arm Schwab.

## 4. Buttons & Interactive Controls

- Paper returns the desk to paper mode.
- Auto turns the paper Auto loop on or off. Auto still asks Yes.
- Trade buys when flat and sells when long, after the Yes sheet.
- Voice toggles spoken notes.
- Auto desk, shown when Auto is on: Fire 5 Auto, Best setup Auto, Journal Auto buy, Buy top signal.
- Ticket: Buy or Sell, order type, time in force, stop, limit, Confirm and Send, Send paper order.
- Cancel all clears working tickets. It is not the Kill switch.
- Connect, Test, Market Data, Live Trading, and Refresh shadow manage Schwab. Live Trading needs a confirm.
- Sizing mode selects ATR risk. The 2 percent choice is disabled and capped.
- Sell all · Stop buys asks Yes, then runs the same halt as the Kill switch.
- Safe check reruns the safety list. The list also refreshes every minute.
- Internals pill opens Internals.
- Next day, Run remaining days, Reset session, and Run full backtest replay or reset the paper session. Reset does not clear a breaker that is already tripped today.

Every paper buy and sell needs the second Yes, including Auto. The server refuses a trade, ticket, halt, or options order unless confirmed is true.

## 5. Paper vs Live & Data Dependencies

Default path is paper. A buy is refused when the breaker is tripped, the kill file is armed, the firewall fails, the quote is stale, or the session is closed and AFTER HOURS is off. Live stock orders require `TRADING_MODE=LIVE` in `.env`, Schwab Connect, Live Trading on, and Confirm. Auto stays on the paper path. Options fills on this desk stay paper unless live options are enabled in `.env`.

## 6. How to Use It Most Efficiently

Read Edge 7 of 7, the session price, and the breaker note. Use Trade for the simple buy or sell. Use the ticket for limit or stop. Leave Auto off unless you want Yes prompts.

## New in 2.2.0-AI

The AI Triple-Consensus & PPO Sizing card in the ticket and confirm box shows regime, win probability, meta-label, PPO shares, stop and target, and each gate. AI buy and AI Auto both need Yes. See chapters 29 and 31.

# 5. Kill switch

## 1. Purpose & Core Logic

The Kill switch is the emergency paper halt. It is risk-focused. It sells the open paper position on the current journal, stops new buys for the Denver day, and turns live trading off. It is not a chart tool and not a forecast.

## 2. Exact Math, Formulas & Thresholds

BREAKER_DROP is 0.05. The trip percent is the smaller of 5 percent and the Quants daily loss percent. With the default 5 percent loss setting, the automatic trip is a 5 percent drop from the Denver day start equity.

The breaker is tripped when breaker.json day equals today's Denver date. A 3 percent drop records a warning. It does not halt the book. The firewall 2 percent daily rule refuses new buys and does not sell the book.

## 3. Every Metric, Label & Visual Element

- Top nav: Kill switch. Shown on the computer desk pages.
- Home command bar: KILL SWITCH.
- Trade: Sell all · Stop buys.
- Armed note: a 5 percent paper drop in one day sells everything and stops buys until tomorrow.
- Tripped note: breaker tripped, time, reason, paper position is cash, buys stop until tomorrow.
- Buy refusal text: the circuit breaker is on. Buys stop until tomorrow. Sells still work.

## 4. Buttons & Interactive Controls

Three computer controls share the halt:

1. Top-nav Kill switch clicks the Home KILL SWITCH button.
2. Home KILL SWITCH posts the halt immediately with confirmed true. This path does not show a Yes sheet.
3. Trade Sell all · Stop buys shows the Yes sheet, then posts the same halt.

The request is POST /api/paper/halt with confirmed true. The stored reason is Sell all pressed, unless the automatic equity drop supplies its own reason.

What the halt does:

- If the current journal holds shares, it sells that position at the paper sell fill.
- If the current journal is already flat, it still trips the breaker.
- It clears working orders in every market.
- It clears protective brackets for the current symbol.
- It writes breaker.json for the Denver day and arms risk_kill.json.
- It turns Schwab Live Trading off.
- If Schwab is connected, it tries to cancel Schwab working orders. A cancel error does not undo the paper halt.
- It tries to close paper option longs only when a real Schwab bid exists. If the bid is unread, the option stays open.
- It queues a risk alert titled Kill switch.
- It does not sell positions shelved under other symbols in the paper book. Those shelf positions stay open.
- Working buy tickets are dropped while the breaker is tripped.

While tripped:

- New buys are refused.
- Sells still work.
- Auto is turned off and will not buy.
- Strategies Auto cannot buy.
- Latch Full will not buy.

## Reset steps

There is no reset button. Reset session does not clear a trip whose day is still today.

The trip ends when the Denver calendar date changes. The next day, tripped becomes false. The kill file also disarms when its saved day is no longer today. Start equity for the new day is written when the desk next reads equity.

After a trip, if you need other held markets closed, open each of those markets and sell them. The halt does not walk the shelf.

## 5. Paper vs Live & Data Dependencies

The equity halt is a paper action. Schwab cancel and live-off run only if those calls succeed. Option flatten needs a real Schwab bid. A separate Command Center on port 8787 has its own kill endpoint. That is not the desk Kill switch path.

## 6. How to Use It Most Efficiently

Use the top-nav Kill switch or the Home KILL SWITCH when you need the halt immediately. Use Sell all · Stop buys when you want the Yes sheet first. After a trip, do not expect buys to work again until the next Denver day. Check Journal open positions for any shelf market the halt left open.

## New in 2.2.0-AI

The halt locks buys first, even when quotes are down. It turns AI Auto off, writes `hmm_regime` into `breaker.json`, and clears working orders in every market. Realized paper losses of MAX_DAILY_LOSS_USD in a day also trip it.

# 6. Master 401k

## 1. Purpose & Core Logic

Master 401k is a paper planning page for a retirement balance, contribution limits, tax withholding, fund fees, and a fund signal. It is risk and planning focused. It does not send a broker order.

## 2. Exact Math, Formulas & Thresholds

The F401k board defaults include balance 185000, age 65, growth years 3, retire years 20, monthly draw 1450, reinvest 20 percent, salary 85000, and 26 pays.

Federal tax uses the 2026 and 2027 single and married brackets and the standard deduction, with a senior addition at age 65. Colorado tax is 4.4 percent in 2026. In 2027 the Colorado brackets are 4.0, 4.5, 4.8, and 4.9 percent.

The deferral ceiling is 24500 for 2026 (IRS Notice 2025-67) and 25500 for 2027 (IRS Notice 2026-66). Age 60 to 63 adds 11250 in 2026 and 11750 in 2027. Age 50 or older otherwise adds 8000 in 2026 and 8500 in 2027.

Fund signals need at least 210 closed daily bars. ADD requires SMA 50 above SMA 200, price above SMA 50, RSI between 45 and 70, and positive velocity. TRIM is a down trend, or RSI above 78, or velocity below -0.08. Otherwise an uptrend is HOLD. Under 210 bars is WAIT. Missing volatility falls back to 20 percent, or 15 percent on the retire sleeve.

Growth budget is 55 percent of balance when growth years are above zero, else 35 percent. Allocation uses inverse volatility on the top 3 names. The ratchet targets 80 percent equity. Raise cash if equity is below the floor by more than 2 points. Trim to 80/20 if equity is above 83 percent.

Monte Carlo uses 200 paths, seed 42, monthly drift 0.5 percent, and monthly sigma 3.5 percent. Success means the balance stays above zero through the draw.

The IRS scanner uses the same limits, 415(c) caps, a Roth catch-up wage threshold of 150000 for 2026 and 155000 for 2027, and a default safe withdrawal rate of 4 percent. Six cards cover deferral, 415(c), match, pacing, Roth catch-up, and weights.

The fund scanner flags an expense ratio above 0.25 percent and drift above 5 percent.

## 3. Every Metric, Label & Visual Element

Live desk LOCKED, Master light, closed-bar feed, ratchet action, paper balance, growth sleeve, retire sleeve, Monte Carlo success, projected refund, and deferral room. Fund tables show signal, light, last, RSI, and ATR percent. IRS cards are green, amber, or red. Missing numbers show a dash. Under 210 bars the feed says WAIT.

## 4. Buttons & Interactive Controls

Save settings and Run engine recompute the F401k board. Test webhook sends a ping only if a webhook URL is saved. Download ledger CSV writes the ratchet ledger. Run IRS Compliance Scanner and Run Fund / Fee / Match Scanner call the local planner. Opening the page runs the engines. Back returns to Tools.

## 5. Paper vs Live & Data Dependencies

No broker routing. Missing daily bars stay WAIT. The desk does not invent prices. Offline IRS can still run from the form defaults.

## 6. How to Use It Most Efficiently

Open the page, edit the profile, run the engine, then read ADD, TRIM, HOLD, and the tax gap. Run both scanners.

## New in 2.2.0-AI

An HMM Macro Regime advisory for SPY sits beside the ratchet and the Monte Carlo result. It does not change their math.

### Long-Term & Dividend Master Watchlist

Fourteen ETFs in five groups. The list only watches and never places orders. Filter with the category pills, and click Watching or Paused to include or skip a fund. Watched funds join the bot's rotation. Sync to Bot resends the list and Reset restores all 14. JEPI, JEPQ, and BND carry the 401k Tax-Sheltered Ideal badge. ETFs in a workplace 401(k) need a brokerage window.

- TTM yield is the last year of payouts divided by price. Values marked ~ ref are approximate reference figures.
- Dip alert: 5 percent or more below the 52-week high, re-armed within 4 percent.
- Cross alert: price moved below the 200-day SMA, at most once per fund in 30 days.
- Ex-dividend alert: 1 to 3 days before a known date. Upcoming dates need a connected Schwab account.
- Overlap alert: VOO and VTI, VIG and DGRO, QQQM and SCHG, VXUS and VYMI.
- The DRIP projection splits money equally across watched funds, grows price at your assumed rate less fees, and reinvests dividends when DRIP is on.

Alerts run while the desk is open. Test webhook accepts Discord webhook links only.

# 7. Options

## 1. Purpose & Core Logic

Options is one Tools page with several stacked views: the options terminal, the MAP and SOAP desk, the strike finder, the live scanner, best contract, the Schwab chain, options tools, and broker balance. Fills are paper fills from a real bid and ask. Live option orders are not sent.

## 2. Exact Math, Formulas & Thresholds

The desk needs at least 60 closed daily bars. MAP uses EMA 8, 21, and 55. SOAP uses a Fisher length of 14. Confluence has 5 parts: EMA 21 side, ADX 22 with DI sign, RSI above 55 or below 45, price versus 20-bar VWAP, and fair-value or sweep bias. Expected move is ATR times the square root of 30/21. Realized-vol z uses 10 and 60 bars.

LONG_CALL is green when confluence is at least 2 or MAP is bullish. LONG_PUT is green when confluence is at most -2 or MAP is bearish. A put credit is allowed when the read is not bearish. A call credit is allowed when the read is not bullish. A butterfly needs a neutral read and vol z below 0.

Best-contract liquidity requires open interest at least 250, volume at least 50, and spread at most 8 percent of mid. SCALP is 1 to 5 days and delta 0.50 to 0.60. SWING is 14 to 30 days and delta 0.55 to 0.65. SPREADS is 14 to 45 days and delta 0.25 to 0.30. Score weights are 0.25 depth, 0.25 delta, 0.20 gamma, 0.15 theta, and 0.15 vega.

The finder marks GREEN when the spread is within 4 or 5 percent, open interest is at least 500, delta sits in the class band, earnings are beyond the expiry, and size fits the risk cap. The server forces Long Call / Put for that finder.

Paper book multiplier is 100. A buy pays the ask. A sell receives the bid. A sell without a long is refused. A butterfly sell is refused. Cash must cover the premium. A closed session leaves a non-marketable order working for the day.

Options Auto can close a long at the stop or first target. A credit spread close uses half the credit. Auto skips a name already held. The options Auto pass runs every 60 seconds when Auto buy or sell is on and Confirm is checked.

The terminal paper start is 25000. Default frame is 30m. Chain poll is 30 seconds. A 0DTE flatten runs at or after 15:45 Eastern. Auto-bot delta band is 0.35 to 0.50, nearest 0.42. Terminal defaults are take-profit 40, stop 25, trail 15, risk 2, heat 6, daily loss 3.

## 3. Every Metric, Label & Visual Element

Desk HUD: last, MAP, Fisher, SOAP RSI, confluence n of 5, and vol z. Strategy table: strategy, signal, buy, sell, strikes, why. GREEN rows are buy class. RED rows are sell class. Circles 1 to 3 rank the desk. Butterfly sell cell says Buy only. Finder cells stay unread when the chain is missing. Chain note: chain unread until Schwab answers. Options tools say no order was sent.

## 4. Buttons & Interactive Controls

Scan options setup, symbol entry, Open Fibs, desk Buy and Sell, Run Strike Engine, Run Options Scanner, ladder Buy and Sell, Confirm, Options Auto buy and sell, Run Options Auto once, Read balance, style and right selectors, Scan best contracts, Load chain, Run options tools, and Send Alert. Send Alert queues an alert and does not place an order. The terminal has its own timeframes, chain filters, ticket, emergency pause, and a locked live-broker control.

## 5. Paper vs Live & Data Dependencies

Option chain, greeks, and fills need Schwab. A missing chain stays unread. No contract is invented. Kill switch and the breaker block new option buys. A credit-spread close is not blocked by the kill file in the same way as a new buy. Terminal live broker stays locked.

## 6. How to Use It Most Efficiently

Connect Schwab first. Scan the desk, then load the chain. Check Confirm before Buy or Sell. Use Options Auto only after Confirm is checked. Use the tools pane for an entered-number payoff. Do not treat a GREEN desk row as a stock Edge Fire.

## New in 2.2.0-AI

HMM volatility state and the 10-bar expected move appear on the options desk and Best Contract. They stay AI UNREAD without a Schwab chain.

# 8. Study

## 1. Purpose & Core Logic

Study installs a formula on the quotes already on the page. It plots the result. It cannot place a broker order, open a connection, or read files.

## 2. Exact Math, Formulas & Thresholds

Allowed series are open, high, low, close, volume, hl2, hlc3, and ohlc4. Window length is 1 to 200. A run is capped at 2,000,000 steps and 8 plots. EMA alpha is 2 / (n + 1), seeded with the SMA of the first n bars. RSI here is a simple average of gains and losses, not Wilder. ATR is a simple average of true range. Crosses compare the prior bar and the current bar.

Blocked tokens include network and script words. AddOrder is stored as a plot. The install text says no broker order was sent.

The default study, Desk EMA Fire, is reinstalled on restore. It uses EMA 5, 14, 50, and 200. Buy when EMA 5 crosses above EMA 14 and close is above EMA 50. Sell when EMA 5 crosses below EMA 14 or close is below EMA 200.

## 3. Every Metric, Label & Visual Element

Name, formula, installed list, and study status. Name max is 40 characters. Formula max is 12000 characters.

## 4. Buttons & Interactive Controls

Install study saves and runs the formula. Remove deletes the selected study. The installed-name select chooses which study is active. An empty formula says write a study before installing it.

## 5. Paper vs Live & Data Dependencies

Study uses the chart bars when the chart is not on the daily frame. Otherwise it uses the daily market bars. It cannot trade.

## 6. How to Use It Most Efficiently

Install a study only to plot it. Compare it with Edge on Trade. Do not expect Study to buy.

## New in 2.2.0-AI

Read-only daily series: `ai_prob` (0 to 100), `ai_regime` (-1 bear, 0 chop, 1 bull), and `ai_meta` (0 or 1). Blocked tokens are unchanged.

# 9. Strategies

## 1. Purpose & Core Logic

Strategies replays each built-in rule on the open market's daily bars and shows the current call, trade count, and health. It is a research and Auto-follow page. A paper buy still needs Yes.

## 2. Exact Math, Formulas & Thresholds

A row is ranked when it is ready and has at least 5 trades. Rank is total result, high to low. Factor is gross win divided by gross loss. Health: Unread if not ready, Incubate if trades are under 5, Soft if the recent 8-trade window is weak, otherwise Desk. Soft holds Auto.

Fills are the next open. A stop fills if the low trades through the stop. Strategy trade percent is exit / entry - 1, with no fee. The Edge record is separate and uses 10 basis points.

Ready bars and entries:

- Edge: 52 bars, seven-check flip. On this board the VIX series is not passed, so Fire cannot print.
- Squeeze: 60 bars. Enter when squeeze turns off after being on, momentum above 0 and rising. Exit after two falling momentum bars.
- Quad: 260 bars. Fire, rising momentum, TMO main above signal, big4 ok, SMA 5 above 9 above 14 above 50, and weekly and monthly trend ok.
- CCI zoom: CCI 50 crosses above +100. Exit on a cross back below +100.
- CCI snap: CCI 50 above 100 and the CCI 50 minus CCI 5 gap snaps back from above 150.
- Donchian: close above the prior 20 highs. Exit below the prior 10 lows.
- RSI2: close above SMA 200 and Wilder RSI 2 below 10. Exit above SMA 5.
- Golden: SMA 50 crosses above SMA 200.
- Dual EMA: EMA 20 crosses above EMA 50.
- MACD: MACD 12/26 crosses above signal 9.
- Bollinger reversion: close above SMA 200 and below the lower band. Exit at the middle band.
- ATR trail: EMA 20 cross above EMA 50. Exit under best high minus 2.5 ATR.
- Seat Trail: volume present, seat mid or high, close above EMA 50, ATR above its 20-bar average, volume at least 1.8 times the 20-bar average, close above the prior 20-bar high.
- Lean Book: armed Lean Book. Exit on trail, Coil Spark fade, or 25 bars.
- Latch Desk: a latched coil, twin, box, flip, or pop. Exit on 2 ATR trail or 30 bars.
- Pulse Band: direction flips bull.
- Range Flip: bull flip.
- Anchor VWAP: close crosses above 50-bar VWAP after 3 closes below, with volume at least 1.2 times average.
- Stretch pivot: close above SMA 200, close near the lower band, RSI 14 below 35 and above the RSI from 3 bars ago.
- Confirm gate: gate count crosses from under 2 to 2 or more.
- Week low: close above SMA 200 and close is the 7-bar low. Exit at the 7-bar high.

big4 ok means close above EMA 50, EMA 50 at least EMA 200, MACD line above signal, and RSI 14 strictly between 30 and 70.

Best setup blocks unless Edge is 7 of 7 BUY, timeframe longs are at least two thirds and greater than shorts, internals are Supportive or Mixed with score at least 55 and more good parts than bad, desk squeeze, TMO, big4, stack, and weekly and monthly agree, new buys today are under 2, the symbol is on today's picks or Fire 5, quote age is at most 120 seconds, mood is under 85, Tide is off, Lane is open, Confirm Lock passes, and the book is flat. Lean Book and Seat Trail are displayed and do not block Best setup.

Opening range uses 15-minute bars. Default open is 09:30 New York, or 00:00 UTC for crypto. Both sides on the same bar means stand aside.

## 3. Every Metric, Label & Visual Element

Columns: Strategy, Now, Trades, Wins, Factor, Result, Hold, Worst, Health. Now is BUY, SELL, HOLD, or WAIT. The best historical winner is named when one has five trades. Detail log shows entry, exit, result, and why. Not-ready rows say how many bars they need.

## 4. Buttons & Interactive Controls

Buy and Sell ask Yes. Auto follows chooses a strategy. Let Auto place paper trades is off by default. Best setup Auto toggles the strict gate. Desk trigger checkboxes choose which triggers Auto may use. Sweep runs the board on a list. Opening range loads 15-minute bars and arms paper stops after Confirm and arm. A row click opens the trade log.

## 5. Paper vs Live & Data Dependencies

Paper only. Buy and Sell stay disabled unless the session is paper. Missing bars leave the row not ready. Best setup still asks Yes.

## 6. How to Use It Most Efficiently

Read Health before Auto. Incubate and Soft are holds. Use Trade Edge for the VIX check, because the Strategies Edge row does not receive VIX. Turn Best setup on only when you want the strictest paper path.

## New in 2.2.0-AI

Edge on this board now uses real ^VIX bars. AI Ensemble Meta replays stored AI rows: enter at the next open after Edge Fire, non-bear, 58 percent, and meta PASS, and exit at a 1.5 ATR stop, 3 ATR target, bear regime, or 10 bars, without fees. AI Win Prob and Meta Filter summarize the AI read before each strategy's entries. Rung Desk is a new row.

# 10. Product Scan

## 1. Purpose & Core Logic

Product Scan ranks the top 20 stocks, ETFs, futures, and crypto on closed-bar lesson scores, then names the best strategy per type. It is a scan. Use winners changes the Strategies pick. Edge, Best setup, and Yes still gate a buy.

## 2. Exact Math, Formulas & Thresholds

Pools are capped at 120 stocks, 80 ETFs, 40 futures, and 80 crypto. The lesson races true-momentum variants, squeeze lengths, and average lengths, with and without a same-direction candle. A rule counts only with at least 8 samples and a hit rate above 50 percent. If none qualify, the default rule is true momentum 5/3 with the candle. Rate is matched / seen, rounded to a percent.

The board keeps a name with at least 20 samples and rate at least 60, sorts by rate, then samples, then symbol, and keeps 20. Strategy rows with fewer than 5 trades are ignored. The type winner is the highest mean result across markets. Fire is stored and is not the rank key.

Opening the page with no prior scan warms up to 12 names per type.

## 3. Every Metric, Label & Visual Element

Four top-20 lists, CoinGecko follow, and Best strategy per type: type, winner, mean result, markets, now. A pin shows symbol, lesson rate, and FIRE or the Edge call when present.

## 4. Buttons & Interactive Controls

Scan top 20, Stop, Use winners, Pick winner for this market, and Refresh CoinGecko board. A pin opens that symbol. Best setup on blocks the winner pick and says to turn Best setup off.

## 5. Paper vs Live & Data Dependencies

Daily bars. CoinGecko needs the computer API and the follow key. Offline, CoinGecko stays unavailable. Live stays locked.

## 6. How to Use It Most Efficiently

Press Scan top 20 and wait. Read the type winner. Keep Use winners off until you want Strategies to follow that winner. Still confirm Edge on Trade.

## New in 2.2.0-AI

Each chip adds AI Score and regime.

# 11. Squeeze scan

## 1. Purpose & Core Logic

Squeeze scan finds markets whose Bollinger Bands are inside the Keltner channel, or that just fired. It ranks them. Opening a row only changes the chart.

## 2. Exact Math, Formulas & Thresholds

The scan needs 60 closed daily bars. Weekly squeeze needs 30 weekly bars built from those dailies.

Compression uses SMA 20 and 2 population standard deviations for the bands, and the SMA of true range for the channel. Level 1 is bands strictly inside the 1.5 channel. Level 2 is also inside the 1.0 channel. The function returns 0, 1, or 2. The intro text that says three levels is not what this scan returns.

ON means last level is at least 1. FIRED means the squeeze is off now and was on within the prior 3 bars. Other names are dropped.

Score, capped at 100: ON +30 or just fired +25; dots up to 8 contribute up to 10; High +10 or On +5; averages aligned with momentum +20; clean +10; momentum building +15; weekly +5; triple +10 when the name, its sector fund, and its index fund are all on; Edge Fire +25. Edge Fire requires the seven-check Fire, including VIX. Sort puts Edge Fire first, then score, then dots. The table shows the first 25 after the bull, bear, or both filter.

## 3. Every Metric, Label & Visual Element

Columns: rank, Market, State, Level, Dots, Averages, Momentum, Weekly, Triple, Edge, Score. State is On or Fired now or Fired N bars ago. Level is High, On, or Off. Edge shows FIRE, READY, AIM, or the call. Score paints green at 70 or on Edge Fire. Circles 1 to 3 mark the top of the filtered list. The why line explains the top score. Skipped names are listed.

## 4. Buttons & Interactive Controls

Scan now, Stop, List, custom symbols, and Show bullish, bearish, or both. Open jumps to the chart. Custom is capped at 80 symbols.

## 5. Paper vs Live & Data Dependencies

Daily bars and the VIX series for Edge. Under 60 bars the name is skipped. The table stays empty until Scan now. Bearish rows are view only. The desk does not short.

## 6. How to Use It Most Efficiently

Scan the list you trade. Prefer Edge Fire with a high score and aligned averages. Open the chart. Buy only from Trade after the gates and Yes.

## New in 2.2.0-AI

Order is Edge Fire first, then LSTM breakout probability (60 or more, 40 to 59 or unread, under 40), then score.

# 12. Rank Board

## 1. Purpose & Core Logic

Rank Board ranks indexes and sectors, lists Coil A+ squeezes, and sets the day bias and Tide Alert. It is a market-context page.

## 2. Exact Math, Formulas & Thresholds

Indexes: SPY, QQQ, IWM, DIA, ES, NQ. Sectors: XLK, SMH, XLF, XLE, XLV, XLI, XLY, XLP, XLU, XLB. Strength needs 50 closed bars: +35 if close is above EMA 21, +25 if EMA 21 is above EMA 50, +15 if close is above EMA 50, plus the 5-day return scaled by 500 and capped at 25. Score cap 100. Stacked means close above EMA 21 and EMA 21 above EMA 50.

Coil A+ is a bull squeeze with score at least 80, rising momentum, positive stack, level at least 2 or dots at least 5, and clean or score at least 90 or triple.

Day bias is Stay flat if internals are not ready, Defensive, or score under 40. Swing trades if Supportive, score at least 65, and at least half the ranked indexes are stacked. Otherwise Day trades.

Sector Drain needs at least 6 sector rows and zero sectors that are stacked with score at least 55. Index Soft needs at least 3 indexes and at least half with score under 50 or not stacked. Weekly Tide needs 120 daily bars and 30 weekly bars, a weekly squeeze condition, and soft structure. Tide turns on only when drain and either weekly tide or index soft are present. Missing boards fail closed. Tide changes day bias to Stay flat · Tide Alert.

## 3. Every Metric, Label & Visual Element

Day bias, Tide Alert, strongest indexes, strongest sectors with score, 5-day return, and stack, and Coil A+ with state, dots, level, triple, Edge, and score. The Markets card mirrors the bias line. Opening the page runs the scorecard if no result exists yet.

## 4. Buttons & Interactive Controls

Run scorecard, Stop, and Open on a row. There is no separate Tide switch. Tide is computed by the same run.

## 5. Paper vs Live & Data Dependencies

Daily bars and internals. If internals are unread, day bias stays Stay flat. An empty Coil A+ list is a normal answer.

## 6. How to Use It Most Efficiently

Run Rank Board before the session. If Tide is on, do not look for new Edge longs. Use the strongest stacked index as context, then return to the open market chart.

## New in 2.2.0-AI

HMM alignment for SPY. Bear turns a swing or day bias flat, and chop turns swing into day trades. AI caution on Tide is advisory and never relaxes a read.

# 13. Scout Sheet

## 1. Purpose & Core Logic

Scout Sheet turns the Rank Board stance into a night rule, sector leaders and laggards, and average-pin reads for SPY, QQQ, SMH, NVDA, IWM, and DIA. It is a review sheet.

## 2. Exact Math, Formulas & Thresholds

Leaders are the top 5 sectors with a positive 5-day return or a stacked read, ranked by score. Laggards are the worst 5 sectors with a negative 5-day return. Pins need 30 closed bars. The 200 EMA prints only with at least 200 closed bars. Night Rule is Stay flat overnight if Tide is on, or the stance is flat or defensive. Otherwise overnight holds are OK if Edge and Auto agree. Coil A+ uses the same rule as Rank Board.

## 3. Every Metric, Label & Visual Element

Desk Stance, Night Rule, Tide Alert, leaders, laggards, Average Pins with close, 21 EMA, versus 21, 200 EMA, and versus 200, and Coil A+. Before a run the labels say waiting.

## 4. Buttons & Interactive Controls

Run Scout Sheet, Stop, and Open. A finished Scout can also write the Rank Board result when squeezes were scored.

## 5. Paper vs Live & Data Dependencies

Daily bars. Missing quotes are omitted. No order button is on this page.

## 6. How to Use It Most Efficiently

Run Scout after Rank Board. Read the Night Rule before leaving a paper position. Open a pin and check the chart. Do not buy from this sheet alone.

## New in 2.2.0-AI

The same HMM alignment applies. Night Rule goes flat unless SPY is in BULL_TREND.

# 14. Fibs

## 1. Purpose & Core Logic

Fibs Lab draws retracements and extensions on 10 timeframes and scores a closed-bar touch. BUY or SELL appears only on a tight touch aligned with the swing. It is a level tool.

## 2. Exact Math, Formulas & Thresholds

Retracements: 0, 23.6, 38.2, 50, 61.8, 78.6, 100. Price = high - span * percent / 100 on an up-to-down measure from the swing high. Extensions: 1.272, 1.618, 2.0, 2.618. Defaults turn all retracements on and only the 127.2 extensions on.

Pivot width is 5 on 1m and 5m, 4 on 15m and 30m, 2 on 1M and 1Q, and 3 otherwise. Minimum bars: 16 on monthly and quarterly, 20 on weekly, 40 on 1m and 5m, otherwise 24. The window is 80, 240, or 160 bars by frame.

The confluence band is the larger of 0.18 ATR and 0.0025 of the span. Entry points: 61.8 scores 42, 50 scores 28, 38.2 scores 22, 78.6 scores 16, 23.6 scores 8, otherwise 6. Bounce adds 18. Touch adds 12. Close within 0.45 of the band adds 8. Golden adds 10. The 50 level adds 4. Frame weights run from 0.72 on 1m to 1.18 on 1W. BUY or SELL requires a bounce or touch and level points of at least 16. WAIT caps the score at 34. Score is 0 to 100. Forming bars are ignored.

## 3. Every Metric, Label & Visual Element

Signal strip with GREEN or RED, BUY SELL or WAIT, frame, level, price, and score. WAIT is RED. Process strip of 9 checks. Banner with swing, last, 61.8, 127.2, near level, and call. Levels table with a star on the near level. Entry table by timeframe. Candle colors mark fire, bull, bear, and chop. Empty text asks you to scan.

## 4. Buttons & Interactive Controls

Draw Fibs, Scan all TF · best entry, Use open market, Auto pivot or Manual click, timeframe buttons, retrace and extension toggles, zoom in and out, and wheel zoom. Manual mode takes two chart clicks for the anchors. Enter in the symbol box draws.

## 5. Paper vs Live & Data Dependencies

Closed bars only. Missing history says the bars could not load. No order is placed.

## 6. How to Use It Most Efficiently

Draw the open market, then Scan all TF for the best entry. Use Manual only when you want your own two anchors. A Fib BUY is a chart review. Edge and Trade still gate the stock buy.

## New in 2.2.0-AI

Meta-label confirmation appears beside the Fib reads.

# 15. Cycle Desk

## 1. Purpose & Core Logic

Cycle Desk marks the stage of a market versus its 100-bar average and lists Defensive Shield or Risk Rebound names. It is a regime read.

## 2. Exact Math, Formulas & Thresholds

The map needs about 125 closed daily bars. Mean length is 100. Lookback is 80. Stretch is (close - mean) / mean. Near high means close is at least 98.5 percent of the 80-bar high. Near low means close is at most 101.5 percent of the 80-bar low. Mania stretch is 0.08. Despair stretch is -0.06.

Stage priority runs from despair and capitulation through fear, bull trap, denial, greed, mania, bear trap, takeoff, return to mean, cycle done, enthusiasm, and steady. Signals include cycle finished, bottom in, buy before mania, sell into greed, top in, and bottom watch.

SPY tank is a 20-day return of -8 percent, a 5-day return of -4.5 percent, or cycle fear, capitulation, or despair. Soft is a 5-day return of -2 percent, a 20-day return of -4 percent, or a market that is not stacked.

Defensive Shield names are XLU, XLP, XLV, TLT, GLD, SCHD, HDV, and DGRO. Risk Rebound names are the risk list including QQQ, XLK, SMH, NVDA, and peers. Risk Rebound stays empty unless the market tanks. The chosen list publishes the top 40.

## 3. Every Metric, Label & Visual Element

Open bias is GREEN only for buy before mania or bottom in. Market mode is calm, soft, or tank. The graph labels the cycle stages. Tables show rank, market, stage, signal, and score. Marks show whether a stage mark hit. Empty text says Defensive Shield is quiet or Risk Rebound waits for a tank.

## 4. Buttons & Interactive Controls

List, custom box, Run Cycle Desk, Stop, and Open. Opening the page runs it if it has not run. Custom lists are capped at 80 symbols.

## 5. Paper vs Live & Data Dependencies

Daily bars. If SPY is unread, the shield and rebound lists wait. Short history says about 125 closed daily bars are needed.

## 6. How to Use It Most Efficiently

Run Cycle Desk and read the SPY mode first. Use Defensive Shield when the market is soft or in a tank. Use Risk Rebound only after a tank. A cycle buy mark is a review, not a fill.

## New in 2.2.0-AI

The cycle stage is paired with the regime and next-bar transition probabilities.

# 16. Quants & Volume Spikes

## 1. Purpose & Core Logic

This page reads closed-bar relative volume, volume z-score, squeeze, VWAP, and cumulative volume delta, and locks BUY or SELL arrows on the close. A forming bar may pulse and does not lock.

## 2. Exact Math, Formulas & Thresholds

Relative volume length 20, trigger 2.2. Volume z trigger 2.0. Both use the prior 20 bars and exclude the current bar. Squeeze lookback 50, percentile 0.25. Acceleration multiple 1.5. Bollinger 20 and 2. ATR 14. EMA 9 and 21. VWAP length 20. Cooldown 3 bars, overridden when z is above 3.5. Minimum average dollar volume 25000. ADX trend 22. ADX chop 18.

BUY locks on a closed bar when z is at least 2 or relative volume is at least 2.2, cumulative volume delta slope is positive, close is above VWAP, the bar broke the prior upper band or a squeeze breakout condition is met, EMA 9 is above EMA 21, the regime is not illiquid or high-vol chop, and cooldown has passed unless z is above 3.5. SELL is the mirror.

Readiness = 100 * (0.45 * tightness + 0.40 * min(1, z/3) + a delta or pre-spike term). Replay starts from desk cash or 10000, long only, 5 basis points slip and 5 basis points fee. Scan reads at most 12 watched names.

## 3. Every Metric, Label & Visual Element

Market, Regime, relative volume, volume z, and Liquidity. Liquidity says No L2 feed and spread unread. Alert text says either no forming alert or a live forming alert that is not locked. Mode text says Paper Mode, Live locked, Auto-trade OFF. The chart shows candles, squeeze fill, bands, VWAP, range, diamonds, volume colors, and the delta line. Audit lists confirmed arrows. Empty audit says no confirmed arrows.

## 4. Buttons & Interactive Controls

Paper Mode has no action. Live locked is disabled. Paper auto-trade only changes the note and still needs Trade Yes. Max position default 1000. Daily loss percent default 5, range 0.5 to 20. Load open market, Scan watched markets, Run Backtest Replay, zoom in and out.

## 5. Paper vs Live & Data Dependencies

Daily bars. A failed quote is omitted. Spread is never invented. Auto on this page does not place an order by itself. The daily loss percent is saved to the risk loss setting used by the breaker trip.

## 6. How to Use It Most Efficiently

Load the open market, read regime and relative volume, then scan watched names. Treat a locked arrow as a closed-bar event. Set the daily loss percent with care, because that percent can tighten the 5 percent breaker trip.

## New in 2.2.0-AI

Shows the RVOL, Volume Z, and CVD slope values the AI models receive.

# 17. Range Print

## 1. Purpose & Core Logic

Range Print measures how far a ticker has actually moved on closed daily bars and checks the latest closed move against that range. The range is not a direction and not a forecast. A forming bar can be noted and does not lock.

## 2. Exact Math, Formulas & Thresholds

Horizon 5. Short lookback 20. Long lookback 60. Stretch 0.85. Coil 0.80. Expand 1.25. Volume lookback 20. Volume confirm 1.5. Minimum bars 66.

The anchor is 5 bars before the bar being scored. Short and long volatility are the sample standard deviation of log returns, times the square root of 252. Range = anchor close * short volatility * square root of 5/252. Upper and lower bands are anchor close plus or minus that range.

Used = absolute move from the anchor close, divided by the range. Breach if the close is outside the band. Stretched if used is at least 85 percent and the close is still inside. Otherwise inside.

Coil ratio = short volatility / long volatility. At or below 0.80 is coiled. At or above 1.25 is expanding. Otherwise steady.

Score starts at 35. Coiled adds 25. Expanding adds 8. Stretched adds 12. Breach adds 18. A breach with relative volume at least 1.5 adds 15. Used of at least 140 percent adds 5. Score is clamped to 0 through 100.

Example: a 5-bar closed move of 146.31 points out of a 272.18 locked range is Used 54 percent and State inside. Expanding adds 8 to the base 35, so Score is 43.

Implied range is computed only when an implied volatility between 0 and 5 is supplied. This page does not pass one, so the row stays No implied feed.

## 3. Every Metric, Label & Visual Element

Market, State, Regime, Range, Used, Score. Used is an integer percent. The chart band is the locked closed-bar range. Green dots are closed bars that finished above the band. Red dots finished below it. Scan columns are rank, Market, Score, State, Regime, Used. Circles 1 to 3 mark the top scores. The scan table stays empty until Scan watched markets.

## 4. Buttons & Interactive Controls

Load open market rereads the open ticker. Scan watched markets ranks the pins plus the open symbol. A row click opens that ticker. Opening the page loads the open market.

## 5. Paper vs Live & Data Dependencies

Daily bars. Under 66 closed bars the read stays unread. A failed quote says no price was invented. Paper only. Live locked.

## 6. How to Use It Most Efficiently

Open the page and read State, Used, and Score on closed bars. If the note says the forming bar is outside the locked range, wait for the close before treating State as changed. Press Scan watched markets to fill the table. A breach with high relative volume is a range event, not an automatic buy.

## New in 2.2.0-AI

Shows regime, coil state, and the PPO stop multiple.

# 18. Forecaster

## 1. Purpose & Core Logic

Forecaster makes one closed-bar price call for the open market: support, resistance, invalidate, and base, bull, and bear paths, plus a confidence and a risk desk. It complements Outlook. It is not a guarantee.

## 2. Exact Math, Formulas & Thresholds

The read needs 80 closed daily bars. Near horizon uses about 63 days. Far horizon uses about 252 days. Near base starts from the 63-day return and the 5-day return, clamped to plus or minus 12 percent, then adjusts for stack, cycle stage, and season. Bull and bear widen by volatility and are capped. Bull can snap to the next resistance. Bear can snap to the next support. Base blends EMA 50 and the close when EMA 50 sits between bear and bull.

Swing Guard stop fraction is 2 times 21-day volatility, clamped from 3 percent to 22 percent. Annual volatility bands: Hot at 0.45, Warm at 0.28, Steady at 0.16, otherwise Calm.

Confidence starts at 28 and adds Edge, squeeze, cycle, stack, seat, lane, pivots, guard, relative move versus SPY, and season. Confidence is clamped from 5 to 92. Desk tone is Constructive at 65 or higher, Cautious at 40 or lower, otherwise Mixed.

Risk Seat uses 1 percent of cash or equity, default 10000 if unread, divided by the stop fraction. Book Heat is Hot when hot names are at least 40 percent of the board, Warm when hot plus warm is at least 55 percent, otherwise Calm. The rank board keeps 12 to 24 names, sorted by confidence then desk score.

## 3. Every Metric, Label & Visual Element

Bias line with last, confidence, and tone. GREEN when the tone is bullish, or confidence is at least 65 and the tone is not bearish or cautious. Price levels: last, support, resistance, invalidate, mid average. Risk: Swing Guard, Name Pulse, Risk Seat, Reclaim Cue. Horizon base, bull, and bear. Rank table with confidence colored up at 65 or higher and down at 40 or lower. Empty rank says run Forecaster.

## 4. Buttons & Interactive Controls

List, custom symbols, Run Forecaster, Refresh, Stop, and Open on a rank row. Opening the page runs it once. Custom lists are capped at 80.

## 5. Paper vs Live & Data Dependencies

Closed daily bars. Under 80 bars the name is not ready. Missing quotes are skipped. VIX is optional for this page. Edge still gates buys. Live locked.

## 6. How to Use It Most Efficiently

Run Forecaster on the list you watch. Read invalidate before the bull path. Use confidence as a watch rank. Do not buy from Forecaster alone.

## New in 2.2.0-AI

LSTM / 100 x 3 points shifts the 63-day bands and x 1.5 points shifts the 252-day bands. Confidence moves up to 8 points either way and stays between 5 and 92.

# 19. Internals

## 1. Purpose & Core Logic

Internals scores fear gauges, index trend, sector participation, size, credit, rates, and the dollar, then labels the market Supportive, Mixed, or Defensive. For the open market it also scores desk studies. When Respect internals is on, Auto skips new stock, ETF, and futures buys while the label is Defensive. Sells are not blocked.

## 2. Exact Math, Formulas & Thresholds

Each gauge needs 30 closed bars. Good earns the full weight, neutral half, bad zero. Missing gauges are excluded. Score = round(earned / available * 100). The read is ready only when available weight is at least 60. Supportive is 65 or higher. Mixed is 40 or higher. Otherwise Defensive. Under 60 weight the label is Unknown.

Weights: VIX 15, VIX9D/VIX 10, VXN 5, SPY and QQQ trend 20, sector participation 15, RSP/SPY 5, IWM/SPY 5, HYG/IEF 10, offense 10, rates and dollar 5.

VIX is bad at 25 or higher, or above 1.25 times its 20-day average. VIX is good at 20 or lower and at most 1.05 times that average. Sector participation is good when at least 70 percent of at least 7 funds are above EMA 21, and bad at 40 percent or lower.

Desk internals need 60 bars on the open market. Weights: Squeeze 20, TMO 20, big4 20, SMA stack 20, weekly 10, monthly 10. Weekly and monthly need 260 daily bars.

The cache lasts 600 seconds unless Refresh is pressed.

## 3. Every Metric, Label & Visual Element

Table columns: Internal, Says, Points, Reading. Says is Good, Neutral, or Bad. The header line shows the market label, score, and desk legs. The Trade pill shows Supportive, Mixed, or Defensive and the score. The footnote explains Chart boxes. This table itself does not paint TICK, ADD, TRIN, or VOLD. Those chips live on Chart.

## 4. Buttons & Interactive Controls

Refresh internals reloads the gauges. Respect internals is checked by default and is remembered. Back returns to Tools.

## 5. Paper vs Live & Data Dependencies

Gauges use real daily bars. TICK, ADD, TRIN, and VOLD stay No feed until Schwab returns them. VIX paints from ^VIX. The gate affects paper Auto buys. Live stays locked.

## 6. How to Use It Most Efficiently

Refresh Internals before Best setup or Auto. If the label is Defensive and the gate is on, expect stock buys to wait. Read the missing list. A short coverage score means stand aside.

## New in 2.2.0-AI

HMM Broad Market Regime weighs 10 (bull 10, chop 5, bear 0) and is normalized into the 100-point total. It is left out when unread.

# 20. Timeframes

## 1. Purpose & Core Logic

Timeframes reads the open market on the desk frames and shows bias plus an Edge row for each frame. It is a multi-timeframe review. Auto and strategies still trade from daily bars.

## 2. Exact Math, Formulas & Thresholds

The side list uses the 10 original frames. Chart also has the Carter frames 39m, 78m, and 195m. Daily, weekly, monthly, and quarterly rows can be built from the daily series, limited to 160 bars. Intraday rows stay flat until that frame loads.

A frame is up when the last close is above the last-8-bar average times 1.001, down when below times 0.999, otherwise flat. Change is last close versus the prior close.

Edge on each frame uses that frame's own bars and the daily VIX series. Edge needs 52 bars. Best setup majority counts BUY or HOLD as long and SELL as short, and needs at least two thirds long and more longs than shorts.

Zoom stops match the chart: 30 through 700, default index for 180 bars on the main chart path.

## 3. Every Metric, Label & Visual Element

Side list with bias and last-bar percent, brief lead, preview, and Edge table: timeframe, Edge, checks, stop, past trades, won, result. Unread rows show a reading mark. The Edge note says Auto and strategies still read daily bars only.

## 4. Buttons & Interactive Controls

Open all 10 windows, Open brief, Zoom in, Zoom out, Read all timeframes now, and row clicks to preview. If a popup is blocked, the frame stays in the panel. The separate frame window is frame.html.

## 5. Paper vs Live & Data Dependencies

Each intraday frame needs its own bar history. A missing frame stays unread. No order is placed from this page.

## 6. How to Use It Most Efficiently

Press Read all timeframes now. Use the majority as context. Return to the daily Chart and Trade for the actual paper gate. Do not expect a 5-minute Edge row to change the daily Auto rule.

## New in 2.2.0-AI

LSTM Seq scores for 39m, 78m, 195m, 1D, and 1W.

# 21. big4indicator

## 1. Purpose & Core Logic

The big4indicator Tools page is a readings sheet for the open market. It lists candle, squeeze, momentum, averages, lesson, fear and greed, Edge, and tape proxies. It places no orders. The chart layer named big4indicator is a separate candle paint.

## 2. Exact Math, Formulas & Thresholds

The Market row uses the desk clear read: Bullish when close is at least EMA 50 and EMA 50 is at least EMA 200, Bearish on the inverse, otherwise Mixed. The Tools box is GREEN only when that bias is Bullish.

Python squeeze on this page uses three levels: bands inside 2.0 ATR, 1.5 ATR, and 1.0 ATR. On means level 1. High means level 2 or higher. The Squeeze scan JavaScript path returns only 0, 1, or 2.

Fear and greed uses the same 20-bar formula as the header. Pro reads use EMA 200 and 50, RSI 14, Bollinger 20 and 2, MACD 12/26/9, ATR 14, VWAP 20, and a 120-bar volume profile in 24 buckets. Volatility rank under 0.2 is Quiet, under 0.6 Normal, under 0.9 High, otherwise Extreme.

Tape needs 21 bars. Relative volume is versus the prior 20 closed days. Absorption is relative volume at least 1.5 and range/ATR at most 0.7. Initiative is relative volume at least 1.5 and range/ATR at least 1.4. Quiet is relative volume under 0.7.

Risk size hint is 1 percent of equity divided by a 2.5 ATR stop distance, capped at cash.

The strategy function big4Indicator, used by Edge precision and Best setup, is the EMA, MACD, and RSI read. ok requires the bull bias, MACD above signal, and RSI strictly between 30 and 70.

## 3. Every Metric, Label & Visual Element

Rows include Market, Candle, Squeeze, Momentum, Price, RSI, Averages, Resistance, Support, True momentum, Lesson, Fear and greed, Edge, 200 EMA, 50 EMA, VWAP 20, POC, value area, MACD, RSI 14, Bollinger, volatility, band width, ATR 14, risk size, hidden tape, relative volume, absorption, tape pressure, visible book, and after hours. Missing values show a dash or Waiting. No volume says so. No bid or ask says the feed does not publish one.

## 4. Buttons & Interactive Controls

This dock page has no buttons. Open it from Tools. The chart layer toggle is on Chart, not on this page.

## 5. Paper vs Live & Data Dependencies

Daily market payload. Dark-pool books stay private. Tape proxies use public volume. Live locked.

## 6. How to Use It Most Efficiently

Open the page after the chart has loaded. Read Market bias and Edge together. Use tape rows only when volume is present. Do not treat a bullish readings row as a fill.

## New in 2.2.0-AI

New rows: AI Meta-Label and PPO Risk Size Hint.

# 22. Desk Pool

## 1. Purpose & Core Logic

Desk Pool scans public-tape Big Prints and an Iceberg Proxy, and shows Form 4, Civic Trades, and Fund Seat lists. True pool books, resting icebergs, and institutional blotters stay No feed. The desk does not invent them.

## 2. Exact Math, Formulas & Thresholds

The tape needs 21 closed bars and at least 5 positive prior volumes in the prior 20. Iceberg Proxy: relative volume at least 1.5 and range/ATR at most 0.7. Big Print: relative volume at least 1.5 and range/ATR at least 1.4. Quiet: relative volume under 0.7.

Score: relative volume at least 2.5 adds 40, at least 1.8 adds 28, at least 1.5 adds 18, at least 1.2 adds 8. Absorption adds 35. Initiative adds 30. Elevated normal adds 12. Buyer or seller effort adds 10. After-hours volume above 15 percent of the session adds 5. Cap 100. The scan keeps score 40 or higher and shows the top 25. A row is marked go at 55 or higher.

## 3. Every Metric, Label & Visual Element

Tape read, Big Print table, Form Prints, Civic Trades, Fund Seat, and the No feed notes for private books. Empty scan text says a quiet list is a normal answer.

## 4. Buttons & Interactive Controls

Scan Big Prints, Scan Civic · Fund Seat, Stop, Refresh Form · Civic, and Open. Opening the page renders the pool and refreshes feeds.

## 5. Paper vs Live & Data Dependencies

Computer Form Prints and Civic load from the desk API. Phone Form Prints stay No feed. Fund Seat is a desk list. No order button. Live locked.

## 6. How to Use It Most Efficiently

Scan Big Prints on the open market after the daily bars are loaded. Treat a high score as a public-volume event. Do not wait for Pool Book to fill. That row stays No feed on purpose.

## New in 2.2.0-AI

Shows the Big Print and Iceberg Proxy values fed to the AI models.

# 23. Lean Book

## 1. Purpose & Core Logic

Lean Book scores a small-book setup on closed bars: Coil Spark, Stack Climb, Seat High, and Book Sync, plus Cash Guard. It is a setup filter. The page itself does not buy.

## 2. Exact Math, Formulas & Thresholds

Needs 80 closed bars. ATR 14. Stop hint is close minus 2 ATR. Max hold 25 bars. Max open names 5. Risk hint 2 percent. Cash floor 70 percent.

Coil Spark: momentum above 0, and squeeze on or fired within the last 3 bars. Stack Climb: EMA 8 above EMA 21 above EMA 34, and close above EMA 34. Seat High: Range Seat is high or mid. Seat high starts at 55 percent of the window range. Seat mid starts at 30 percent. Book Sync: at least 30 weekly bars, and weekly squeeze on or weekly close above weekly EMA 20.

Armed means Coil Spark, Stack Climb, and Seat High. Book Sync is not required for Armed. Prime means Armed and Book Sync. Call is BUY only when armed, otherwise WAIT.

Cash Guard is lean when open count is at most 5, cash is at least 70 percent of the book, and stop risk is not above 3 percent. Cash Guard is a display. It does not refuse a paper buy.

The Tools box is GREEN when Lean Book is ready and Armed or Prime.

## 3. Every Metric, Label & Visual Element

Open bias, Cash Guard, category table with On and Detail, ranked pins, and scan table with call, hits, and categories. Before a run the bias says waiting.

## 4. Buttons & Interactive Controls

List, custom symbols, Scan Lean Book, Refresh open, Stop. A pin opens the chart. No Buy button is on this page.

## 5. Paper vs Live & Data Dependencies

Daily closed bars. Under 80 bars stays WAIT. Weekly sync stays off under 30 weekly bars. Strategies Auto can follow Lean Book, and that buy still has to pass Edge, Yes, and the breaker.

## 6. How to Use It Most Efficiently

Refresh the open market, then scan the list. Prefer Prime when you want weekly sync. Read Cash Guard as a book check. Still confirm Edge on Trade.

## New in 2.2.0-AI

An AI read line for the selected market.

# 24. Latch Desk

## 1. Purpose & Core Logic

Latch Desk watches closed-bar entry latches and Desk Manage templates. Manual Arm paints only. Semi Latch marks the ticket and asks you to confirm. Full Latch can buy only when Auto is on and you press Yes.

## 2. Exact Math, Formulas & Thresholds

Needs 80 closed bars. ATR 14. Stop 2 ATR. Max hold 30. Default target 1.5 ATR. Latched means any selected mode is on. Best latch is the highest precision.

- Edge Latch: Edge call BUY and stage Fire. Precision 100 when on.
- Coil Latch: Lean Book armed.
- Twin Rail: EMA 20 crosses above EMA 50 on this closed bar. Precision 92.
- Long Rail: SMA 50 crosses above SMA 200. Precision 88. Off by default.
- Coil Pop: squeeze was on last bar and off now, momentum above 0 and rising. Stop is the bar low. Precision 90.
- Box Break: prior bar is an inside bar and this close is above the prior high. Precision 94.
- Flip Snap: true momentum main crosses above signal, and squeeze momentum is above 0. Precision 91.

Desk Manage templates: Trail One uses a 2 ATR trail and one target. Split Twin takes half at 1.5 ATR and trails the rest at 2 ATR. Edge Exit uses momentum under zero or a 2.5 ATR trail. Lean Guard uses a 2 ATR trail and a 25-bar max hold. These templates are guidance numbers on the page.

Full Latch also requires the paper buy gates: breaker clear, Tide clear, lane clear, scanner finished, buy room, and the name on today's best or Fire 5. The server can still refuse a buy that is not in today's best picks.

## 3. Every Metric, Label & Visual Element

Arm note, open bias, Desk Manage bias, mode table with On, Precision, and Detail, ranked pins, and scan table. The Tools box is GREEN when ready and latched.

## 4. Buttons & Interactive Controls

Latch Arm, run mode Semi, Full, or Manual, Desk Manage select, seven mode checkboxes, list, Scan Latch Desk, Refresh open, Stop. Defaults: Semi, Trail One, Long Rail unchecked, Arm off.

## 5. Paper vs Live & Data Dependencies

Daily bars. Edge Latch needs the VIX series for Edge Fire. A tripped breaker makes Full Latch skip the buy. The page does not cancel orders and does not reset the Kill switch. Page copy says paper only and live locked. If Live Trading is armed, a confirmed Latch buy can follow the live trade path because that buy is not marked as Auto. Leave Live off.

## 6. How to Use It Most Efficiently

Leave Arm off until the modes and manage template are set. Use Manual to paint. Use Semi when you want the ticket. Use Full only with Auto on and a Yes you intend to give. If the breaker is tripped, Latch will not buy.

## New in 2.2.0-AI

AI Meta Latch, off by default, needs Edge Fire, BULL_TREND, 65 percent, meta PASS, and the other gates. Semi uses the buy button and Yes. Full with Latch Arm and Auto opens the Yes sheet. While it is on, automatic latch buys use only this path.

# 25. Journal

## 1. Purpose & Core Logic

Journal, titled Today's check, is the day review. It lists buy signals, sell signals, fills, open positions, working orders, and closed trades. Hotkey J opens it.

## 2. Exact Math, Formulas & Thresholds

Buy pins come from Fire 5, today's best, and Seat Trail, and are held back while Tide Alert is on. Circle 1 is the best signal on that list. Sell pins are open paper longs with an Edge exit or a Seat Trail exit. Week Board keeps up to 12 Fire names for the Denver week.

Journal Auto requires Auto on, Journal Auto on, paper, breaker clear, a top row, the chart on that symbol, a flat book, a ready strategy, and Strat Health that allows Auto. A FIRE top signal also requires Fire 5 Auto. Buy top signal requires Auto, paper, breaker clear, and Yes. That buy stays on the paper path.

## 3. Every Metric, Label & Visual Element

Week Board, buy pins, sell pins, filled today, day strip, open positions with shares, entry, last, open profit, and opened by, working orders, every fill in Denver time, and closed trades. Empty lists say there are no signals, fills, positions, or orders yet.

## 4. Buttons & Interactive Controls

Fire 5 Auto, Best setup Auto, Journal Auto buy, and Buy top signal appear when Auto is on. Push book and Pull book use the computer link token. Share, Copy, and Load move the paper book as a file. Cancel removes one working order. Open on a position jumps to the chart.

## 5. Paper vs Live & Data Dependencies

Journal lists paper stock fills and paper option buys. A sell scan skips a name whose daily bars fail. Book sync needs the sync token. Journal does not trip or reset the Kill switch.

## 6. How to Use It Most Efficiently

Open Journal after the scan finishes. Review Circle 1 buys on the chart. Check sell pins against open positions. Use Cancel for one working order. Use the Kill switch only when you want the day halt.

## New in 2.2.0-AI

Fills and closed trades carry regime, win probability, meta confidence, PPO size, and feature hash. Tabs split Fills, Working Orders, Positions, and the Blocked / Refused Log.

# 26. Backtest

## 1. Purpose & Core Logic

Backtest, titled Market history, replays the loaded history with the session settings. The live paper session stays on the latest quote. The replay is a history read.

## 2. Exact Math, Formulas & Thresholds

The replay is long only. The signal is on a completed bar. The fill is the next open. Default engine settings are fast 10, slow 30, RSI 14, buy max 70, sell min 75, cash 10000, fee 5 basis points, stop 8 percent. The Trade settings fields can change fast, slow, RSI, cash, fee, and stop for a later reset. Halt days cancel a pending buy. The summary prints return, max drawdown, trade count, win rate, and profit factor.

## 3. Every Metric, Label & Visual Element

Summary line and a closed-trade table. Before a run the summary says the replay uses loaded history and leaves the paper session on the latest quote. An empty table says no closed trades yet.

## 4. Buttons & Interactive Controls

Opening the dock runs the report unless a skip flag is set. Run full backtest on Trade also runs it.

## 5. Paper vs Live & Data Dependencies

Needs quote history and the computer backtest API. The phone copy does not show the trade table. The replay does not change the paper session and does not trip the breaker.

## 6. How to Use It Most Efficiently

Run Backtest after the close on the market you traded. Compare the replay with Journal fills. Do not reset the session just to read history.

## New in 2.2.0-AI

AI Walk-Forward Comparison. See chapter 30.

# 27. Signals and Booster

## 1. Purpose & Core Logic

Signals and Booster shows the desk signal list, the scan pace, the 20 Tools matrix, and the 20 process checks. It is an operations check. It does not place orders.

## 2. Exact Math, Formulas & Thresholds

Booster profiles set quote wait, gap, learn wait, batch, and lanes. Safe is the slowest. Max is the fastest. Auto picks Safe when the page is hidden, Auto is on, a soft hold is active, or two scanners are busy. A stale quote picks Boost. One busy scanner picks Balanced. A warm feed during regular hours can pick Max.

The seven Tools boxes use the same GREEN rules as Tools home. DESK GREEN requires Safe ok, tools scan ok, and the process checks ok. Process 1 is GREEN when paper is on. Process 2 is GREEN when the circuit breaker check is not failed.

Booster never unlocks live trading.

## 3. Every Metric, Label & Visual Element

Seven ticker boxes, booster note, Tools matrix, process matrix, desk green line, telemetry, and the full signal list. Before a scan the matrices say waiting.

## 4. Buttons & Interactive Controls

Safe, Balanced, Boost, Max, Auto, Apply booster, and Scan · test entire desk. The scan walks Safe, signals, tools, and processes with gaps between steps.

## 5. Paper vs Live & Data Dependencies

Computer signals come from the desk checks. Offline, the phone paints a shorter local list. Entropy and sizer stay unread without equity and price. A waiting quote does not invent a price.

## 6. How to Use It Most Efficiently

Press Scan · test entire desk after startup and again after a feed problem. Read any RED process before Auto. Use Safe pace when scans are busy.

## New in 2.2.0-AI

AI Model Health, Latency & PSI Drift checks model state, latency under 50 ms, PSI at or below 0.25, walk-forward AUC above 0.5, training data, and features.

# 28. Notifications & Alerts

## 1. Purpose & Core Logic

Notifications & Alerts shows the local alert queue. A queued alert never places an order. Kill, risk, and buy-refused events can land here.

## 2. Exact Math, Formulas & Thresholds

Discord sends only when a webhook URL is set. Telegram sends only when the bot token and chat id are set. A generic webhook sends only when its URL is set. The recent list keeps the last 20 in memory. Delivery timeout is 4 seconds. Missing keys stay off.

## 3. Every Metric, Label & Visual Element

Channel line, note, and a table of event, title, and text. Before a refresh the channel line says channels unread and shadow paper default. An empty log stays blank. If the desk does not answer, the note says alerts stay on this computer.

## 4. Buttons & Interactive Controls

Send Test Alert, Refresh alerts, and the ebook and Schwab manual downloads. The Kill switch is not a button on this page. Opening the page refreshes the log.

## 5. Paper vs Live & Data Dependencies

The test does not trade. Phone or offline fetch can fail and leaves the local note. This page cannot reset the breaker.

## 6. How to Use It Most Efficiently

Send a test alert after startup if you use Discord or Telegram. Read the log after a refused buy or a Kill switch. Do not expect an alert to flatten the book.

## New in 2.2.0-AI

Regime shifts and drift warnings arrive here and go to Discord or Telegram when configured.

# 29. AI engine

## 1. Purpose & Core Logic

The AI engine reads closed daily bars with five models and approves a paper buy only when every gate agrees. It is a filter on top of the existing desk rules. On every other page its reads are context.

## 2. Exact Math, Formulas & Thresholds

- Minimum data: 80 closed bars to read and 120 to train. Models retrain every 7 days or on request. Validation uses expanding walk-forward folds with a 10-bar gap between training and test rows.
- Regime (hidden Markov model): three states, BEAR_LIQUIDATION, HIGH_VOL_CHOP, and BULL_TREND, ordered by mean trend. Inputs are the 20-bar trend scaled by volatility, 20-bar volatility, and the coil ratio of 20-bar to 60-bar volatility. Only past bars are used. Bear blocks longs.
- Win probability (gradient boosting): the chance that price reaches +3 ATR before -1.5 ATR within 10 bars. It uses up to 19 features from Edge, Range Print, Squeeze, Quants, big4indicator, internals, and Desk Pool. Features that do not help out of sample are dropped.
- Meta-label: a random forest and a logistic regression, combined by a second logistic model. It estimates whether an active desk setup (SMA 10 above SMA 30, a squeeze release, or Edge 4 or more) ends positive after costs within 10 bars. PASS needs 58 percent and a non-bear regime.
- LSTM: a two-layer network reads the last 15 bars and scores the next 5 from -100 to +100.
- PPO sizing: 0.75x to 1.00x in bull, 0.35x in chop, and 0 when blocked. Stop is 1.5 to 2.0 ATR, wider as the coil ratio rises. Target is 3.0 to 3.5 ATR. Shares = min(equity x 1% / (ATR x stop), equity x 18% / price) x size.
- AI score = 0.35 x win probability + 0.30 x meta confidence + 0.20 x bull probability + 0.15 x (50 + LSTM / 2).
- Expected move = close x daily volatility x square root of 10.
- Consensus needs all seven gates: regime not bear, win probability 58 or more, meta PASS, Edge Fire, Tide clear, risk clear, and breaker clear. AI Meta Latch also needs BULL_TREND and 65 percent.
- Drift: PSI compares the last 60 bars with training data, after subtracting the PSI that normally appears inside the training data. The median over the monitored features is used. Above 0.25 the model becomes SHADOW_ADVISORY_ONLY and cannot approve buys.

## 3. Every Metric, Label & Visual Element

The AI DESK pill shows regime, model state, and latency. Model state is READY, TRAINING, SHADOW_ADVISORY_ONLY, UNTRAINED, or UNREAD. Forming Bar Preview — Not Locked is display only. Each tab chapter lists its own AI fields.

## 4. Buttons & Interactive Controls

- Train / Verify AI retrains the open market in the background.
- AI buy on Trade opens the Yes sheet when consensus holds.
- AI Auto opens that Yes sheet once per market per closed bar. It never buys without Yes.

## 5. Paper vs Live & Data Dependencies

AI buys are paper only. The server rechecks every gate, then applies the session, risk, duplicate, and sizing rules. AI buys count open positions across all markets against the limit of 5. A read is UNREAD with too few bars, missing volume, missing or stale ^VIX, a quote older than 120 seconds in cash hours (15 minutes for delayed futures quotes), or no Schwab chain on an options read.

The bundled Windows runtime uses built-in pure-Python models. Installing `requirements-ai.txt` in a separate Python lets LightGBM, hmmlearn, scikit-learn, and PyTorch do the fitting. Models are saved in `desk_state/ai_models`. Each new decision is appended to the hash-chained log `desk_state/logs/ai_decision_audit.jsonl`. `pytest tests/test_desk_invariants.py` checks the safety rules.

## 6. How to Use It Most Efficiently

Expect consensus to be rare. Reaching +3 ATR before -1.5 ATR within 10 bars usually happens far less than 58 percent of the time, and Edge Fire is uncommon too. Check walk-forward AUC on Signals and Booster before trusting a model. A value near 0.5 is chance.

# 30. AI walk-forward backtest

## 1. Purpose & Core Logic

The walk-forward backtest compares the desk's original rules with the AI filter and with simpler rule changes. Models only ever learn from bars before the period they trade.

## 2. Exact Math, Formulas & Thresholds

- Refit every 20 bars on up to 750 earlier bars, with a 10-bar purge gap. Only blocks that contain an entry signal are refit. The LSTM is skipped because it is not an entry gate.
- Fills at the next open with 5 basis points of slippage and 5 basis points of fee per side. Size risks 1 percent of equity per ATR stop, capped at 18 percent notional. Start cash is 10,000.
- Original entries: SMA 10 crosses above SMA 30 with RSI 14 below 70, or a squeeze releases upward with rising positive momentum.
- Original exits: `stop` at 8 percent below entry, filled at the open on a gap through it. `signal` when SMA 10 crosses below SMA 30 or RSI reaches 75. `squeeze` when momentum crosses below zero or a squeeze releases downward. The original code has no time limit.
- AI mode: regime not bear, win probability 58 percent or more, meta PASS, PSI 0.25 or less, then PPO size, stop, and target. Edge Fire is not required in the backtest. Each blocked signal is counted once, at the first failing gate.
- Variants: trend needs a close above SMA 50 and SMA 200. ATR stop is 2 ATR. Trailing stop follows 2 ATR below the highest close once up 5 percent. Timeout exits after 5 bars if the gain is under 0.5 ATR.
- A stop and target in the same bar count as a stop. Sharpe uses daily equity changes, annualized over 365 days for crypto and 252 otherwise.

### Saved XRP-USD audit, 2025-01-01 to 2026-12-01

Buy and hold over the window was -54.5 percent.

| Mode | Trades | Win rate | Net P&L | Max drawdown | Profit factor | Sharpe | Blocked HMM | Blocked GBM | Blocked meta |
|---|---|---|---|---|---|---|---|---|---|
| Original run_backtest (exact) | 13 | 7.7% | $-766.94 | 8.04% | 0.29 | -1.62 | 0 | 0 | 0 |
| Baseline (desk rules) | 14 | 14.3% | $-370.14 | 7.89% | 0.65 | -0.63 | 0 | 0 | 0 |
| AI filter + PPO exits | 0 | - | $0.00 | 0.00% | - | 0.00 | 1 | 18 | 0 |
| AI without the 58% GBM gate (study only) | 0 | - | $0.00 | 0.00% | - | 0.00 | 1 | 0 | 18 |
| Trend filter (above 50 & 200 MA) | 7 | 28.6% | $50.78 | 3.37% | 1.12 | 0.12 | 0 | 0 | 0 |
| ATR stop (2x) | 14 | 14.3% | $-449.46 | 8.30% | 0.61 | -0.77 | 0 | 0 | 0 |
| Trailing stop after +5% | 14 | 14.3% | $-370.14 | 7.89% | 0.65 | -0.63 | 0 | 0 | 0 |
| 5-bar stagnant timeout | 16 | 25.0% | $-189.46 | 5.62% | 0.73 | -0.34 | 0 | 0 | 0 |
| Combined rules | 8 | 37.5% | $163.11 | 2.29% | 1.48 | 0.38 | 0 | 0 | 0 |

The original row is the untouched backtester on the window alone. It reproduces 13 of the 14 trades seen in 2.1.60. The January 12, 2025 trade falls inside its warmup. The baseline row warms indicators up on earlier bars and adds slippage, which produces one extra winning trade in January 2025.

The AI row took no trades. Reaching +3 ATR before -1.5 ATR within 10 bars happened about 18 percent of the time in training, and the highest probability on any signal was 38.7 percent. The 12 losses prevented only reflect that nothing was traded. These samples are too small to show that any variant has an edge.

## 3. Every Metric, Label & Visual Element

A comparison table with trades, win rate, net P&L, max drawdown, profit factor, Sharpe, latency, losses prevented, and blocked counts, plus equity curves and method notes.

## 4. Buttons & Interactive Controls

On the Backtest tab, run the comparison for the open symbol or run the XRP-USD 2025-2026 audit. The same run is available through `POST /api/ai/backtest` or `python -m paper_trader.ai_backtest --symbol SPY`.

## 5. Paper vs Live & Data Dependencies

Simulation only. It needs daily Yahoo history. The saved report is `docs/ai_audit_xrp_usd.json`.

## 6. How to Use It Most Efficiently

Compare several symbols and date ranges. Ignore differences built on a handful of trades, and do not pick thresholds from the same window you judge them on.

# 31. Execution guards and market calendar

## 1. Purpose & Core Logic

Every order passes through one set of execution rules. Fills, working orders, and refusals are kept apart. A refused order never appears as a fill or a position. Exchange hours are computed in each exchange's own time zone and shown in Denver time.

## 2. Exact Math, Formulas & Thresholds

- Duplicate guard: an automated buy (Auto, Latch Desk, AI, option auto) claims the key `Denver date|MODE|SYMBOL|SIDE|STRATEGY` in `desk_state/execution.json`. A second automated buy with the same key on the same Denver day is refused. Manual tickets are not limited by this key, but an identical working order is refused.
- Kill preflight: automated buys check `breaker.json` and `risk_kill.json` before an order is built.
- Whole units: stock, ETF, and futures buys round down with `floor(quantity)`. Under 1 unit the buy is refused. Crypto stays fractional. Positions opened before 2.2.0 keep their size.
- OCC symbol: 21 characters, root padded to 6, YYMMDD, C or P, strike times 1000 in 8 digits.
- Loss streak: 3 consecutive losses block new buys in that market until 7 days after the last exit.
- Quote age for paper buys: 120 seconds in the cash session. Delayed futures quotes are accepted up to 15 minutes.
- Resting orders: limit, stop, and stop-limit orders can be placed at any hour. They fill only while the session is open and a real price crosses the level. The desk checks every market's working orders about every 15 seconds. A DAY order placed after the close lasts through the next session.

| Market | Native zone | Hours |
|---|---|---|
| US stocks and single-stock options | America/New_York | Mon-Fri 09:30-16:00 |
| Broad ETF options | America/New_York | Mon-Fri 09:30-16:15 |
| CME futures | America/Chicago | Sun 17:00 to Fri 16:00, halt 16:00-17:00 daily |
| Forex | America/New_York | Sun 17:00 to Fri 17:00, pause 16:55-17:15 |
| Crypto | UTC | Always open |
| London | Europe/London | 08:00-16:30 |
| Xetra | Europe/Berlin | 09:00-17:30 |
| Tokyo | Asia/Tokyo | 09:00-15:30, lunch 11:30-12:30 |
| Hong Kong | Asia/Hong_Kong | 09:30-16:00, lunch 12:00-13:00 |
| Shanghai | Asia/Shanghai | 09:30-15:00, lunch 11:30-13:00 |
| Singapore | Asia/Singapore | 09:00-17:00 |
| Sydney | Australia/Sydney | 10:00-16:00 |

NYSE holidays and 13:00 early closes (13:15 for ETF options) are computed for every year. Holidays of exchanges outside the US are not listed. Automated stock buys and live buys wait 5 minutes after the open and stop 5 minutes before the close. Options Auto buy follows the hours in chapter 35.

## 3. Every Metric, Label & Visual Element

- Exchange session badge in the Home command bar, with Denver time.
- Session line and result line on the ticket.
- Each working order shows why it waits, such as Queued or Waiting for price.
- Journal tabs: All, Fills, Working Orders, Positions, Blocked / Refused Log.
- Blocked / Refused Log columns: Time (Denver), Market, Side, From, Times, Why.
- Schwab live account, live working orders, and live fills appear in Journal once live trading has been used.

## 4. Buttons & Interactive Controls

- Whole units for stocks, ETFs, and futures turns rounding on or off for paper buys.
- Clear log empties the refusal log.
- Exchange sessions (Denver time) opens the table of every exchange.

## 5. Paper vs Live & Data Dependencies

Live orders need `TRADING_MODE=LIVE` in `.env` and the Live Trading switch on the desk. A restart turns the switch off. Settings in `.env`:

| Setting | Default | Meaning |
|---|---|---|
| TRADING_MODE | PAPER | LIVE allows the Live Trading switch |
| LIVE_OPTIONS | 0 | 1 allows guarded live single-leg option orders through `POST /api/exec/live-option` |
| MAX_SINGLE_TRADE_USD | 2500 | Largest live opening order |
| MAX_OPEN_POSITIONS | 5 | Most live positions |
| MAX_DAILY_LOSS_USD | 1000 | Daily loss that trips the kill switch |
| MAX_QUOTE_AGE_SEC | 5 | Oldest live quote accepted |
| MAX_OPTION_SPREAD_PCT | 12 | Widest option spread, (ask - bid) / ask |
| OPEN_BUFFER_MIN, CLOSE_BUFFER_MIN | 5, 5 | Minutes avoided around the open and close |
| WHOLE_UNITS | 1 | Default for whole-unit rounding |

Live option orders must be limit orders no worse than the ask on a buy or the bid on a sell. Same-day expiry live entries are blocked. Expiring options are closed 30 minutes before the close when a real bid exists. Three broker errors in a row trip the kill switch. Each live order is polled until Schwab reports a final state, and positions are reconciled every 60 seconds. The desk warns when the Schwab refresh token reaches six days of age. An order whose outcome is unknown is never resent automatically.

## 6. How to Use It Most Efficiently

When an order does nothing, read the result line under the ticket and then the Blocked / Refused Log. If a whole unit of an expensive future is refused, raise the paper cash in Strategy settings or turn whole units off for paper.

# 32. Order blocks and Rung Desk

## 1. Purpose & Core Logic

Order blocks mark the last opposite candle before a run of candles in one direction. Rung Desk is a multi-timeframe ATR trailing strategy that reads the same trail on ten timeframes: 1m, 5m, 15m, 30m, 1h, 4h, 1D, 1W, 1M, and 1Q.

## 2. Exact Math, Formulas & Thresholds

Order blocks, defaults 5 periods and 0 percent threshold:

- Bullish block: a down candle followed by exactly `periods` up candles. Range is open to low, or high to low with wicks.
- Bearish block: an up candle followed by `periods` down candles. Range is high to open, or high to low with wicks.
- Move = |close of the block - close of the last candle in the run| / close of the block x 100. The move must reach the threshold.
- Equilibrium = (high + low) / 2. A block is confirmed on the close of the last candle in the run, and its channel starts there.

Rung Desk, defaults ATR period 28 and factor 5 on every timeframe:

- Modified true range = max of three terms. HiLo = min(high - low, 1.5 x average range). HRef = high - prior close, less half of an upward gap. LRef = prior close - low, less half of a downward gap. Unmodified uses the ordinary true range.
- Distance = factor x Wilder average of true range.
- Long trail = max(prior trail, close - distance). A close at or below the prior trail flips short at close + distance. Short is the mirror.
- Extreme = highest high since the long flip, or lowest low since the short flip. Zone lines sit 61.8, 78.6, and 88.6 percent of the way from the extreme to the trail, splitting the span into ZONE 1 to ZONE 4.
- Live call: at least 6 of the 10 timeframes must be ready. BUY when 60 percent or more trail long and the daily trail is long in ZONE 1 or 2. SELL when the daily trail is short or in ZONE 3 or 4, or fewer than 40 percent trail long.
- History: intraday history is too short for a two-year test, so the backtested record votes across five rungs built from the daily bars, with 1 to 5 bars per rung bar. At least 3 rungs must be ready. The same 60 and 40 percent rules apply. Fills are at the next open.

## 3. Every Metric, Label & Visual Element

Block markers and lines on the block candle, dashed channel edges, a solid equilibrium line, and a shaded cloud. The Rung Desk trail is green when long and red when short, with shaded zones. Ten labels above the chart read like `1h: ZONE 2`. A line under them gives the strategy call and how many timeframes are long.

## 4. Buttons & Interactive Controls

- Layers: Order blocks, and Rung Desk trail + zones.
- Click a timeframe label to open that timeframe.
- Order block and Rung Desk settings: periods, threshold, wicks, cloud, bull and bear channels, alert on new block, also send to Alerts, ATR period, ATR factor, trail type, first trade, zone levels, and Reset.

## 5. Paper vs Live & Data Dependencies

Both use closed bars only. The strategy call always uses the default 28 / 5 settings. Custom settings change the chart and labels. Rung Desk is long only on paper and still needs Yes. Labels are hidden during replay.

## 6. How to Use It Most Efficiently

Raise the threshold on daily charts to keep only stronger blocks. Look for agreement between the daily and weekly labels before trusting a short timeframe.

# 33. Self-Healing and watchdog

## 1. Purpose & Core Logic

Self-Healing checks the desk, repairs common problems, and reports each step. The watchdog is a separate background program that keeps the desk running. Neither one can change trading, risk, or broker code.

## 2. Exact Math, Formulas & Thresholds

- Warnings: desk response over 0.5 seconds, page lag over 0.25 seconds, memory over 80 percent, free disk under 0.5 GB.
- Memory use = (total - available) / total x 100.
- The watchdog checks every 30 seconds and runs self-tests every 60 minutes. It restarts the desk after a crash, after 3 missed checks, or above 80 percent memory, at most once per 30 minutes for memory.
- Each distinct error and each run of restarts gets 3 tries. The restart count resets after 10 healthy minutes. Other counts reset after 24 hours.
- AI suggestions are limited to 120 changed lines in `web/app.css`, `web/study.js`, `web/range_print_engine.js`, or `web/range_print_ui.js`.

## 3. Every Metric, Label & Visual Element

Green means fine or fixed, yellow is a warning, and red needs attention. Health signals lists watchdog events, also saved in `logs\health_signals.log`. Unexpected server errors go to `logs\bot_errors.log`.

## 4. Buttons & Interactive Controls

- Tools, Self-Healing. If Tools will not open, go to `http://127.0.0.1:8765/ext_heal.html`.
- Fix & Verify runs the checks for the problem you describe.
- Approve & apply installs a reviewed AI suggestion. Reject discards it.
- Stop watchdog closes the watchdog and the desk it started.
- `run_watchdog.bat` starts the watchdog. `run_watchdog.bat --stop` stops it. `start_silent.vbs` starts it with no window.

## 5. Paper vs Live & Data Dependencies

Built-in repairs clear caches, reset damaged scan and watch files after a backup in `backups`, restore missing Tools entries, and repair chart layer settings. Accounts, orders, and risk files are never reset. AI suggestions need `HEALER_API_KEY` in `.env` and send your description and one file to that service. Nothing is applied without approval. A failed check restores the backup. A desk restart turns Live trading off.

## 6. How to Use It Most Efficiently

Restart the desk after applying a suggestion. Stop the watchdog before upgrading. To start it with Windows, press Win+R, open `shell:startup`, and put a shortcut to `start_silent.vbs` there.

# 34. Journal paging and tab speed

## 1. Purpose & Core Logic

Journal draws only while it is open and shows 50 rows at a time. The exit check on open positions runs one market at a time and reuses its result for 60 seconds. Clicking a Tools tab shows that page at once with its last content, then refreshes it.

## 2. Exact Math, Formulas & Thresholds

- `GET /api/journal` takes `limit` (default 50, maximum 200), `offset`, `filter` (`all`, `fills`, `refused`), and `q` for search. Reads use a snapshot and never wait for the desk lock.
- Win rate is winning closed trades divided by all closed trades. Net P&L sums closed results. Profit factor is total gains divided by total losses.
- Avg R is the mean of result divided by the dollars at risk when the trade opened. Risk is shares times the initial stop distance. It is recorded for buys from the AI desk build on, so older and option trades are left out.
- A refusal with the same market, Denver date, and reason is written once to `desk_state/logs/ai_decision_audit.jsonl`. The refused log keeps one row and counts repeats.
- On the first start, duplicate refusal rows are merged and unfilled refusal rows are removed from fill lists. Each changed file is copied to a `.bak` file first.
- AI reads are served from memory by market and bar date for 5 seconds, or 15 seconds for scans. A change to `breaker.json` or `risk_kill.json` clears them at once. Orders always use a fresh read.

## 3. Every Metric, Label & Visual Element

Four boxes above Every fill show Win rate, Net P&L, Profit factor, and Avg R for closed fills in every market. The pager shows which rows are on screen.

## 4. Buttons & Interactive Controls

Search matches market, side, reason, and regime 300 ms after typing stops. The filter shows fills, refusals, or both. Prev and Next move 50 rows. Clear log, above the Blocked / Refused Log, removes every refusal and leaves fills and positions alone.

## 5. Paper vs Live & Data Dependencies

These figures cover paper fills. Display polling pauses while the window is hidden. Auto trading, alerts, and the VIX feed keep running. Leaving Desk Pool, Product Scan, or Journal cancels that page's own pending reads. Shared price reads and orders continue. The phone desk pages its own fills without the summary boxes.

## 6. How to Use It Most Efficiently

Search a ticker to review one market, then switch the filter to Refused to see why its orders stopped.

# 35. Master Kill Switch and monthly update

## 1. Purpose & Core Logic

The Master Kill Switch halts every new buy until you turn it off. It survives restarts, upgrades, and new Denver days. The daily Kill switch still resets on the next Denver day.

## 2. Exact Math, Formulas & Thresholds

- Options Auto buy reads signals and sends entries only Monday to Friday, 7:30 AM up to 2:00 PM Denver time. US market holidays are closed and early-close days end at 11:00 AM. The check runs again just before each order.
- An option refusal for a kill switch, the breaker, or closed hours is logged once per ticker per Denver day. The record resets on the next Denver day or when you clear the log.
- The monthly update can run once every 28 days. It refits each watchlist market's strategy and its average, squeeze, and momentum settings on fresh closed bars, re-ranks the built-in options watchlist by past match rate, and queues up to 6 AI models for retraining.
- If fewer than half the markets have fresh quotes, the update is not recorded and can be retried.
- State is saved in `desk_state/bot_state.json`. If that file cannot be read, buys stay halted until you set the switch again.

## 3. Every Metric, Label & Visual Element

The switch reads ON in red or OFF. The panel shows whether Options Auto buy hours are open, the last and next update dates, and a summary of the last update.

## 4. Buttons & Interactive Controls

Master Kill Switch is on Home, in the top bar, and on the Options page. Turning it on takes one press. Turning it off asks for confirmation. Update Once a Month starts the refresh. Inside 28 days it explains when the next run is due and offers Force update now.

## 5. Paper vs Live & Data Dependencies

Turning the switch on cancels waiting buy orders, turns off AI Auto and Live Trading, and keeps open positions. Sells and protective stops still work. A watchlist you typed yourself on the Options page is not reordered.

## 6. How to Use It Most Efficiently

Use the Master Kill Switch before time away from the desk. Run the monthly update after the close, then review which markets changed strategy.

# Additional surfaces

## Tools home

Tools opens on the Tools index, not on a chart. Seven boxes follow the ticker you click: Lean Book, Latch Desk, Cycle Desk, Forecaster, Fibs, big4indicator, and Timeframes. GREEN is a closed-bar bullish read. RED is wait, mixed, bearish, or unread.

- Lean Book GREEN: ready and Armed or Prime.
- Latch Desk GREEN: ready and latched.
- Cycle GREEN: buy before mania or bottom in.
- Forecaster GREEN: bull tone, or confidence at least 65, and tone not bear or cautious.
- Fibs GREEN: the Fibs call is BUY.
- big4indicator GREEN: desk bias Bullish.
- Timeframes GREEN: at least 7 of 10 frames long, or at least 7 frames up if the Edge windows are not ready.

The index buttons open every Tools page listed in this manual.

## Other windows and copies

- frame.html opens one timeframe in its own window.
- schwab-wait.html is the Schwab connect wait page.
- The Options page embeds the options terminal at /terminal/.
- The phone copy uses the same Tools pages, with a bottom bar for Home, Markets, Chart, Trade, and Tools. Phone Form Prints stay No feed. Phone backtest does not show the trade table.
- Command Center is a separate local app on port 8787. Its kill control is not the desk Kill switch.
- Download Operator Ebook on Home opens this manual. The PDF seal is 2.1.64-AI.

# Master daily workflow

## Pre-market routine

1. Open Home. Confirm the seal is 2.1.64-AI, the quote is current, and the breaker note says armed.
2. Press Connect, then Test, if you need Schwab chains or NYSE breadth.
3. Open Internals and press Refresh internals. If the label is Defensive, expect new stock buys to wait.
4. Open Rank Board and Scout Sheet. Read day bias, Tide, and the night rule.
5. Open Markets and wait for the daily scan. Pin the names you will watch.
6. Open Squeeze scan and Product Scan if those lists are part of the day.
7. Open Chart on 1D for the first name. Read Edge, Chart boxes, and Desk boxes.
8. Leave Auto off until the lists have finished.

## Intraday routine

Locked reads stay on the last closed bar: Edge Fire, Range Print State, Range, Used, and Score, Lean Book, Latch Desk, Cycle stage, Fibs, and confirmed Quants arrows.

Live or forming reads can move: the quote, session price, forming candle, Range Print forming-bar note, Quants forming alert, and working-order status.

During the session:

1. Watch Trade for Edge Ready, Aim, and Fire.
2. Use Chart zoom and timeframes for the review. Return to 1D before an Auto decision.
3. Check Journal buy pins after Fire 5 updates.
4. Use the ticket or Trade, then press Yes.
5. If equity is down and the breaker note changes, stop buying. Sells still work.

## Post-market routine

1. After the daily bar closes, reload Range Print, Cycle Desk, Forecaster, and the scans. Forming notes can become locked reads.
2. Open Journal. Review fills, open positions, working orders, and closed trades.
3. Open Backtest on the market you traded. The paper session stays on the latest quote.
4. Cancel leftover DAY orders you do not want, or leave them if the ticket rules should keep working them.
5. Read Notifications if a buy was refused or the Kill switch ran.

## Safety and risk protocol

Lean Book is a setup and cash display. Cash Guard tight does not by itself block a buy. Use it as a book check: keep cash high, keep opens at 5 or fewer, and read the 2 ATR stop hint.

Latch Desk is the entry automation page. Keep Arm off until you choose modes. Semi still needs your confirm. Full needs Auto and Yes. A tripped breaker stops Latch buys.

Use the Kill switch when you need the current paper position sold and new buys stopped for the Denver day. The top-nav button does not ask Yes. Trade Sell all · Stop buys does ask Yes. After the halt, check Journal for shelf positions on other markets, because the halt closes the current journal and does not walk the shelf. There is no same-day reset. Buys stay stopped until the next Denver day. Sells still work.

The automatic breaker uses the same halt when paper equity falls by the trip percent from the Denver start. The default trip is 5 percent. The Quants daily loss percent can lower that trip. It cannot raise it above 5 percent.

Paper stays the default. Live orders stay locked until Schwab is connected, Live Trading is confirmed, and the order itself is confirmed. Restarting the desk returns it to paper.
