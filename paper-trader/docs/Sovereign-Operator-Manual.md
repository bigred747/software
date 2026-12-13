# Sovereign Operator Manual (Phase 6) — Paper Trader 1.12.0

The desk boots **LOCKED**. Nothing leaves the OMS (paper or live) until you unlock.

## 1. Local session

Open `http://127.0.0.1:8765/`. The UI mints a rotating session (`X-Paper-Session` + `X-Paper-CSRF`). All unlock / arm / trade / kill / retrain POSTs require that session. Bind is loopback only.

## 2. Unlock paper (`PAPER_ACTIVE`)

1. Confirm Green Signal strip is not critically RED (or accept paper-only ops under AMBER).
2. Click **Unlock** (or `POST /api/system/unlock` with JSON `{"phrase":"UNLOCK PAPER DESK"}` + session headers).
3. Badge should show `PAPER_ACTIVE`. MatchingSimulator fills only — no broker transmits.

## 3. Authority (`MANUAL_ONLY` | `SEMI_AUTO` | `FULL_AUTO`)

Use the **Auth** dropdown (or `POST /api/system/authority` with `{"authority":"SEMI_AUTO"}`).

| Mode | Behavior |
|------|----------|
| `MANUAL_ONLY` | Signals + ATR tickets only; no auto transmit |
| `SEMI_AUTO` | Queued tickets need your Yes / Execute (acted stamps after success) |
| `FULL_AUTO` | Auto within RiskGate; kill-switch still instant |

Desk must be unlocked before authority can change.

## 4. Arm live (`LIVE_ARMED`) — two-factor ceremony

All required:

1. Environment: `ALLOW_LIVE_TRADING=true`
2. Schwab OAuth connected (`schwab_auth`)
3. All six Green Signals **GREEN** (`GET /api/system/green-signals` → `all_green: true`)
4. Exact phrase `ARM LIVE DESK` + valid session (`POST /api/system/arm-live`)

UI: **Arm Live**. Legacy `/api/paper/mode` live and Schwab “enable live” switches refuse and point here.

`SchwabAdapter` then routes limit / stop / stop-limit only (never unbounded market), with `client_order_id` idempotency and position sync on recover.

Any RED health light, RiskGate trip, kill-switch, or restart → back to **LOCKED**.

## 5. Emergency kill-switch

Click **KILL** or `POST /api/system/kill-switch` with `{"phrase":"KILL SWITCH","flatten":true|false}`.

- Cancels all working OMS orders
- Optional flatten vs freeze
- Forces `LOCKED`

## 6. Green Signals

Banner pills (fail-closed master):

1. Data Feed Integrity  
2. OMS & EventLog Sync (hash chain)  
3. RiskGate & Breakers  
4. Model & Process Drift  
5. Security & Lock Posture  
6. Master composite — **ALL SYSTEMS GO** only when none critical RED  

## 7. Monthly ML (offline capital)

`python3 -m paper_trader.ml_pipeline` / desk `POST /api/system/retrain` runs Champion vs Challenger under lockfile.

- **Data:** only real daily bars the desk has stored in `quote_history/` (written each time the quote feed loads) and fills in the hash-verified `event_log.jsonl`. Nothing is generated. Below 600 labelled rows the champion stays on rule-based settings and the run reports `insufficient_data`.
- **Validation:** point-in-time features, scalers and encoders fitted on each training fold only, purged and embargoed walk-forward folds, probabilities calibrated with Platt or isotonic.
- **Promotion:** champion and challenger are scored on the same out-of-sample folds by Calmar and max drawdown. The champion is re-scored every run; no baseline is seeded. A bad signature, a failed harness, too few trades, a worse drawdown or a lower Calmar never promotes.
- **Storage:** `models/champion.json` is JSON signed with an HMAC (`models/model.key`, or `PAPER_TRADER_MODEL_KEY`). No binary object file is ever loaded; an old `champion.pkl` is moved to `models/quarantine` unread. A tampered champion is refused and the desk uses default limits.
- **Live use:** the verified champion sets the regime cut-offs and the RiskGate volatility and slippage limits (bounded; it can never loosen drawdown, day-loss or concentration limits). Feature drift (PSI and KS against the training reference) feeds the Model & Process Drift signal.

## 8. Env secrets

Load Schwab keys/tokens only from environment (or OS keyring). Never paste into chat. Tokens are redacted from logs.

## Phrases (exact)

- Unlock paper: `UNLOCK PAPER DESK`
- Arm live: `ARM LIVE DESK`
- Kill: `KILL SWITCH`
