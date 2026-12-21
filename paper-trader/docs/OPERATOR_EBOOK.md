# Paper Trader Operator Ebook

Seal 2.1.52. Shadow paper is the default. Live Trading sends a real Schwab stock or ETF order only after Schwab Connect, Live on, and the second confirmation. A restart returns to shadow paper. Auto-trade stays off until you turn it on. This manual matches the computer desk in Documents/Paper Trader. It is not a forecast.

## Chapter 1: System Architecture and Schwab Connection

Paper Trader is a local desk. It listens on `127.0.0.1:8765`.

Charles Schwab does not give this desk a separate paper account. Paper and shadow fills stay on this computer. Live orders go to the connected Schwab account only after you arm Live.

Schwab OAuth uses the keys in `Documents\Paper Trader\.env`:

- `SCHWAB_APP_KEY`
- `SCHWAB_APP_SECRET`
- `SCHWAB_CALLBACK_URL` stays `https://127.0.0.1` unless the Schwab app is registered with another callback, such as `https://127.0.0.1:8182`
- `SCHWAB_TOKEN_PATH` is optional. Leave it blank to keep `schwab_tokens.json`. Set `./secrets/schwab_token.json` only when that is the file you Connect with.
- `SCHWAB_ACCOUNT_HASH` is optional. Leave it blank to use the first account hash Schwab returns.

The access token lasts about 30 minutes and renews itself. The refresh token lasts about 7 days. The command bar shows the remaining refresh time. At 24 hours and again at 6 hours the desk queues a re-auth alert. Press Connect and sign in again before the refresh token expires.

`paper_trader/schwab_client.py` reads quotes, price history, option chains, balances, positions, and working orders. Cancel and replace use the same account. Tokens are never printed.

A new paper buy still passes `paper_trader/risk_manager.py` before a fill is recorded. The firewall checks the kill switch, 2% daily drawdown, weekly drawdown from the Denver-week start, consecutive losses, open-position cap, single-asset cap, ATR size, and spread only when both bid and ask are present. A missing bid or ask stays unread.

Shadow fills use the Schwab bid and ask when Schwab is connected and both prices are real. A buy lifts the ask. A sell hits the bid. Then the paper slip is applied. When bid or ask is missing, the fill stays on the last trade plus 5 basis points. No spread is invented.

## Chapter 2: 23/5 Session Guard

`paper_trader/session_guard.py` follows the U.S. equity clock in America/New_York.

- Core, 9:30 a.m. to 4:00 p.m. Eastern on a weekday: market and limit orders are allowed.
- Extended and overnight, inside Sunday 9:00 p.m. through Friday 8:00 p.m.: limit orders only. Market orders are blocked. The spread cap is tightened when a real bid and ask exist.
- Monday through Thursday, 8:00 p.m. to 9:00 p.m.: maintenance. New equity orders are blocked.
- Friday 8:00 p.m. through Sunday 9:00 p.m.: market closed. New equity orders are blocked.
- Equity options trade from 9:30 a.m. to 4:00 p.m. SPY, QQQ, and IWM may trade until 4:15 p.m.
- Crypto stays outside this equity clock.

The command bar pill reads `CORE OPEN`, `23/5 OVERNIGHT LIMIT-ONLY`, `MAINTENANCE PAUSE`, or `MARKET CLOSED`.

## Chapter 3: Quantitative Signals and Pre-Spike Volume Playbook

Quants and Volume Spikes reads closed bars only.

- Relative volume is current volume divided by the average of the prior 20 bars. The trigger is 2.2.
- Volume z-score is `(volume - mean) / stdev` over those same prior 20 bars. The trigger is 2.0.
- A squeeze is on when Bollinger Band width sits in the bottom 25th percentile of the last 50 widths.
- CVD uses taker buy volume minus sell volume when the bar has both. Otherwise it uses `(close - open) / (high - low) * volume`.
- The regime label is Low-Vol Squeeze, Trending Bull, Trending Bear, High-Vol Chop, or Illiquid.
- A forming bar can pulse. It does not lock an arrow.
- BUY locks on a closed bar when volume hits, CVD slope is positive, close is above VWAP, EMA 9 is above EMA 21, and price breaks the compression. SELL is the mirror.
- Cooldown is 3 bars unless the z-score is above 3.5.

Open Tools, then Quants and Volume Spikes. Press Load open market. Green BUY and red SELL marks lock on the close.

## Chapter 4: Multi-Style Options and Options Tools

Open Options. The existing strike scanner stays. Below it, Best contract per product reads a Schwab chain only after Connect. A missing chain, greek, volume, or open interest stays unread. The desk does not invent an IV rank.

Styles:

- AUTO selects spreads when IV rank is above 50 or earnings fall inside the window, scalp when relative volume is at least 2.5 and a squeeze breaks, otherwise swing. If those inputs are unread, AUTO uses swing.
- Intraday scalp uses 1 to 5 DTE and 0.50 to 0.60 delta. Premium stop 25%. Targets 35% and 70%.
- Multi-day swing uses 14 to 30 DTE and 0.55 to 0.65 delta. Premium stop 35%. Targets 50% and 100%.
- Spreads use 14 to 45 DTE. Credit spreads target 0.25 to 0.30 short delta when IV rank is above 50. Otherwise the desk looks for a debit spread.

A contract is rejected before scoring when open interest is under 250, daily volume is under 50, bid or ask is missing, or the spread is wider than 8% of mid. Open interest of 1,000 or more is preferred in the depth score. The desk also reads volume divided by open interest so fresh activity can raise the score.

A passing contract with delta, gamma, theta, vega, and mid gets a Strike Quality Score from 0 to 100:

- Volume and open interest depth, 25%. Rewards open interest toward 1,000, daily volume toward 500, a tight spread inside 8%, and volume/open interest toward 0.25.
- Delta alignment, 25%. Scores how close absolute delta is to the style target: 0.55 for scalp, 0.60 for swing, and 0.275 for a credit-spread short leg.
- Gamma efficiency, 20%. Uses absolute gamma divided by mid, scaled against the best passing contract in that scan.
- Theta efficiency, 15%. Penalizes daily theta burn above 20% of mid and rewards a higher absolute delta divided by absolute theta.
- Vega and IV rank, 15%. When IV rank is unread, this part stays at a neutral 50 and the page says IV rank unread. When IV rank is under 35 and the style is not spreads, higher vega divided by mid scores higher. When IV rank is above 50, or the style is spreads, the spread score rises and a single-leg high-vega contract scores lower.

The desk keeps only strikes inside the style delta band, then picks the highest score. The matrix shows score, call or put or spread, expiration, DTE, strike, limit, volume, open interest, delta, gamma, theta, vega, 1-SD expected move, max contracts, stop, TP1, and TP2. Send Alert queues that breakdown. It does not place an order.

The limit is the mid. Expected move is `spot * IV * sqrt(DTE / 365)`. Max contracts use 1% of paper equity and the style stop. Confirm, then Buy or Sell on a scored call or put. That paper fill uses the Schwab ask to buy and the Schwab bid to sell, and Journal lists it. Scanner lists mark the best three products with circle 1, circle 2, and circle 3. That includes Daily scan, Product Scan, Squeeze scan, Rank Board, Scout Sheet, Quants, Range Print, Cycle Desk, Forecaster, Desk Pool, Lean Book, and Latch Desk.

The session price box sits under the quote. Outside regular hours it says AFTER HOURS and shows the best real after-hours price, refreshing while the desk is open. When Schwab publishes a bid and an ask, best buy is the ask and best sell is the bid. If those are unread, the best price is the last real print. When regular hours open, the box switches to REGULAR HOURS. A missing price stays unread.

AFTER HOURS on the command bar starts off and turns orange when it is on. Press it to allow paper stock and ETF trades from 4:00 PM to 8:00 PM Eastern, and paper futures while the futures night session is open. A futures buy waits for a GREEN closed-bar read. The night board ranks the best GREEN futures, and circle 1 is the best night trade. A missing print stays unread. Options stay on regular options hours. Live stays locked.

Working option orders keep one row per contract. A second buy while that order is already working does not add a copy. Opening the desk drops leftover duplicate working orders.

Circle 1 beside Buy or Sell is the best trade on that list. Circle 2 and circle 3 are next. Manual trades need Confirm, then the button. Options Auto buy opens the circle 1 structure. Options Auto sell closes a call or put at its stop or first target, and closes a credit spread after half the credit. A butterfly stays buy only. A missing chain stays unread. Live option orders stay locked. Broker balance reads the real paper equity, or Schwab and the other brokers when their keys are set. A missing key stays unread.

The Schwab chain viewer ranks the loaded contracts and highlights the highest score in gold on green. A contract that fails the liquidity gate, or that is missing a greek, shows score unread.

Options Tools use the numbers you type: payoff curve, sliders for underlying move, days forward, and IV shift, modeled delta, gamma, theta, vega, and option price, contract sizer, 1-SD and 2-SD cones, and a PoP estimate from the entered delta. Those tool results are not Schwab greeks. Schwab greeks stay on the chain viewer.

## Chapter 5: Windows 11 Installation, .env Setup, and Alerts

Use Windows 11 PowerShell. Do not paste secrets into chat.

1. Close Edge tabs on `127.0.0.1`.
2. Extract the computer zip to `Downloads\Paper-Trader-2149`.
3. Open that folder and run `.\INSTALL.bat`.
4. Start with `.\Start-Paper-Trader.bat` from `Documents\Paper Trader`.

From a source folder:

```powershell
Set-Location .\paper-trader
py -3 -m paper_trader serve
```

The desk opens `http://127.0.0.1:8765/`.

Optional alerts: `DISCORD_WEBHOOK_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, and `ALERT_WEBHOOK_URL`. Leave them blank to keep those channels off. Open Tools, Notifications and Alerts, then Send Test Alert.

## Chapter 6: Risk, Brackets, Kill Switch, and Go-Live

Position size uses equity, risk per trade, and the ATR stop. The shipped cap is 1% of equity and 18% notional.

A paper buy stores a hard stop, TP1, TP2, and an ATR trail. A later quote through the stop or TP2 sells that paper long. The kill switch sells the open paper position, cancels working paper orders, turns Live off, and tries to cancel working Schwab orders when Schwab is connected.

Go-live checklist:

1. Confirm the header seal is 2.1.52.
2. Leave the command bar on SHADOW PAPER.
3. Connect Schwab and confirm the token timer.
4. Validate paper fills, refusals, and the session pill.
5. Turn Live on only after the two confirmations. Confirm again before Send.
6. Keep the kill switch visible. A restart returns to shadow paper.

## Chapter 7: Troubleshooting

1. Old seal. Close Edge tabs on `127.0.0.1`, run `.\CHECK-SEAL.bat`, then `.\FORCE-UPGRADE.bat`.
2. Quote feed did not answer. Wait and reload. Do not type a price.
3. Schwab Connect fails. Paper quotes still work. Keep the callback URL identical to the Schwab app setting.
4. Option chain unread. Connect Schwab. A missing chain is not filled with sample greeks.
5. Market closed. The session pill is the reason a new equity order was refused.

Options Buy and Sell trade calls, put credit spreads, and call credit spreads. A butterfly is buy only. Each strategy uses the best expiration and strike on the real Schwab chain. A call or put Sell closes a long you hold.

Every filled paper stock, ETF, crypto, and option trade writes a lesson on closed bars. A refused order is not a trade. After two closed paper trades that lost more than they won, the next Auto buy waits for a closed-bar buy setup. Manual Buy stays available. The score keeps going while this computer is on and you are signed in. A phone tab pauses when you leave it.

Download this manual from the desk: `/api/ebook.md`, `/api/ebook.pdf`, and `/api/ebook-schwab.pdf`.
