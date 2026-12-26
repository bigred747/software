# Options and multi-timeframe terminal

Paper trading stays the default. Live orders stay locked.

```bash
cd paper-trader/terminal
npm install
npm run build
node server.mjs
```

The terminal listens on http://127.0.0.1:8794/.

Charts come from Yahoo Finance. Equity and ETF option chains use the Yahoo chain after a cookie and crumb. BTC and ETH option chains come from the Deribit public book, with coin prices converted to USD. SOL options stay unread when Deribit lists no contracts.

Broker balance sync reads these environment variables and falls back to the paper sandbox when they are missing:

- `ALPACA_API_KEY`, `ALPACA_API_SECRET`
- `IBKR_GATEWAY_URL`
- `TRADIER_TOKEN`, `TRADIER_ACCOUNT_ID`
- `COINBASE_API_KEY`
