# Paper Trader Operator Ebook

Seal 2.1.38. Paper stays the default. Live Trading sends a real Schwab order only after you turn it on. This manual matches the computer desk in Documents/Paper Trader. It is not a forecast.

## Chapter 1: System Architecture and Institutional Edge

Paper Trader is a local desk. It listens on `127.0.0.1:8765`. Paper is the default. Live Trading can send a Schwab stock or ETF order only after Schwab Connect, Live Trading on, and Confirm.

A new paper buy now passes the risk firewall in `paper_trader/risk_manager.py` before `Desk.trade` or `Desk.place` records it. The firewall checks:

- Live stays locked.
- Kill switch for the current Denver day.
- Daily paper drawdown, default 2%.
- Weekly paper drawdown, default 5%.
- Consecutive closed paper losses, default 3.
- Open position cap, default 5.
- Single-asset cap 18% and the existing ATR sizing in `paper_trader/sizing.py`.
- Spread, only when both bid and ask are present. The computer quote path has no bid or ask, so the spread stays unread and is never invented.
- 20-bar dollar volume, only when `min_dollar_volume` is set above 0.

The older desk breaker still sells the open paper position and stops buys when paper equity falls 5% from the Denver-day start. Both guards stay on.

Smart routing to a broker is not part of this desk. Paper fills use the latest real trade, moved 5 basis points against the order, plus the fee. `paper_trader/order_lifecycle.py` remembers a `client_order_id` so a retry returns the first paper record instead of placing a second order. On startup, `Desk.snapshot` reconciles working orders and drops duplicate client ids.

The Quants regime classifier in `web/volume_spike_engine.js` labels Low-Vol Squeeze, Trending Bull, Trending Bear, High-Vol Chop, and Illiquid. High-Vol Chop and Illiquid bars do not lock a new arrow.

## Chapter 2: Quantitative Signals and Pre-Spike Volume Playbook

Quants and Volume Spikes reads closed bars only.

- Relative volume is current volume divided by the average of the prior 20 bars. The trigger is 2.2.
- Volume z-score is `(volume - mean) / stdev` over those same prior 20 bars. The trigger is 2.0.
- A squeeze is on when Bollinger Band width sits in the bottom 25th percentile of the last 50 widths.
- CVD uses taker buy volume minus sell volume when the bar has both. Otherwise it uses `(close - open) / (high - low) * volume`.
- A forming bar can pulse. It does not lock an arrow.
- BUY locks on a closed bar when volume hits, CVD slope is positive, close is above VWAP, EMA 9 is above EMA 21, and price breaks the compression. SELL is the mirror.
- Cooldown is 3 bars unless the z-score is above 3.5.
- The scanner score is the engine readiness value from 0 to 100. A score of 80 or higher is a pre-spike watch, not a fill.

Open Tools, then Quants and Volume Spikes. Press Load open market. Green BUY and red SELL marks lock on the close. Run Backtest Replay for paper fills, slippage, and simulated PnL.

## Chapter 3: Windows 11 Installation, .env Setup, and Alert Configuration

Use Windows 11 PowerShell or the desk batch files. Do not paste secrets into chat.

1. Close Edge tabs on `127.0.0.1`.
2. Extract `Paper-Trader-2.1.38.zip` to `Downloads\Paper-Trader-2138`.
3. Open that folder and run `.\INSTALL.bat`.
4. Start with `.\Start-Paper-Trader.bat` from `Documents\Paper Trader`.

From a source folder:

```powershell
Set-Location .\paper-trader
py -3 -m paper_trader serve
```

The desk opens `http://127.0.0.1:8765/`.

`.env.example` keys:

- `SCHWAB_APP_KEY`, `SCHWAB_APP_SECRET`, `SCHWAB_CALLBACK_URL`, `SCHWAB_APP_NAME` are for the optional Schwab market-data Connect link. Leave the placeholders until you have real keys. Connect uses `https://api.schwabapi.com/v1/oauth/authorize`. That is market data only. Live Trading stays locked.
- `COINGECKO_FOLLOW` and `COINGECKO_API_KEY` rank crypto for Product Scan. Chart candles still use the quote feeds.
- `DISCORD_WEBHOOK_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, and `ALERT_WEBHOOK_URL` are optional. Leave them blank to keep those channels off.

After editing `Documents\Paper Trader\.env`, restart the desk. Open Tools, Notifications and Alerts, then Send Test Alert. The local queue should record the test even when every channel is blank.

## Chapter 4: Step-by-Step Daily Operating Routine

1. Confirm the header seal is 2.1.38.
2. Press Paper. Leave Live locked. Leave Quants Paper auto-trade unchecked.
3. Wait for a real quote time. If the chart says the quote feed did not answer, reload that market. Do not type a price.
4. Replay the open market with Run full backtest, or Tools, Backtest.
5. On Quants and Volume Spikes, Load open market, then Run Backtest Replay. Read the signal audit.
6. Keep Strategy settings at Fast 10, Slow 30, RSI 14, cash 10000, fee 5 bps, stop 8%.
7. Keep Paper sizing at ATR x 1.5, 1% risk, and 18% notional.
8. Read Journal for fill price, slippage, and fee.
9. Read Notifications and Alerts for refused buys and test alerts.

## Chapter 5: Risk Management, Circuit Breakers, and Emergency Kill Switch

Position size uses account equity, risk per trade, and the ATR stop. The shipped cap is 1% of equity and 18% notional. Cash all-in stays banned.

Example: equity 10000, risk 1%, ATR 2, stop multiple 1.5. Stop distance is 3. Risk cash is 100. Raw shares are 100 / 3. The 18% notional cap can reduce that share count further.

New buys stop when daily drawdown reaches 2%, weekly drawdown reaches 5% from the Denver-week start equity, consecutive losses reach 3, the Quants daily loss percent is hit, or the quote is stale. Crypto and the cash session need a quote no older than 2 minutes. After the cash close, a stock paper buy may use that session close for up to 5 days. The Quants Daily loss circuit breaker defaults to 5% and can trip the desk stop sooner. Paper stays the default. Live Trading sends a real Schwab stock or ETF order only after you turn it on and Confirm. A restart turns Live off. Auto stays paper.

Emergency stop:

- Click KILL SWITCH in the header, or Sell all · Stop buys on Trade.
- That sells the open paper position at the latest quote, cancels working paper orders, and refuses new paper buys for the Denver day.
- If the desk was started from PowerShell, `Ctrl+C` stops that serve process.
- Closing Edge does not stop the background score.

There is no Live switch that sends real money. Real-money trading stays in the broker's own app.

## Chapter 6: Troubleshooting and Cloud Deployment Guide

1. Old seal or the desk will not open. Close Edge tabs on `127.0.0.1`, run `.\CHECK-SEAL.bat`, then `.\FORCE-UPGRADE.bat` from the 2.1.38 extract. Port 8765 must be free.
2. Quote feed did not answer. Wait and reload. Crypto exchange feeds and the stock quote feed can fail separately. A missing quote stays blank.
3. Schwab Connect fails. Paper quotes still work. Keep `SCHWAB_CALLBACK_URL=https://127.0.0.1`. Run `.\Doctor.bat` if the desk will not open.

The history file for a later rebuild is `docs/BOT_UPDATE_HISTORY.md`.

A later cloud copy can run the same Python desk, still bound to paper only. Keep `.env` off the archive. The packaged desk zip excludes `.env`, tokens, and runtime state files.

Download this manual from the desk: `/api/ebook.md` and `/api/ebook.pdf`.
