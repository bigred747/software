# AEGIS-9 V5.0 on Paper Trader

Green Signal telemetry across Paper, Learning, Canary, and Live **stages**.

## Hard desk invariants (do not weaken)

- **Paper only.** Live stays locked.
- **Never invent quotes**, funding, OI, spreads, or macro calendars.
- **Closed bars only** for structure / RVOL / ATR / ADX.
- **SIG-4 (Live Canary)** and **SIG-5 (Live Production)** always emit `🔴 RED VETO · LIVE_LOCKED`.
- **SIG-2D** (exchange live API trade keys) always `🔴 RED VETO · LIVE_API_LOCKED`.
- No auto-promote to real capital. Shield stays armed on paper.

## Modules

| Piece | Path |
| --- | --- |
| Monitor | `paper_trader/aegis9/telemetry_signals.py` |
| Strategist JSON | `paper_trader/aegis9/strategist.py` |
| Graduation view | `paper_trader/aegis9/graduation.py` |
| Browser mirror | `web/aegis9_green_signals.js` |
| API | `GET/POST /api/tools/aegis9` |

## Process map

1. **Execution (SIG-1A…1E)** — paper router may arm when risk/liquidity/regime/memory clear; strict master execution green needs all five including adversarial R:R.
2. **Paper learning (SIG-2A…2C)** — sample / expectancy / discipline from closed paper trades. **2D stays RED.**
3. **Self-learning (SIG-3)** — autopsy / lessons / prune (fail closed until trades exist).
4. **Canary (SIG-4)** — permanently RED · LIVE_LOCKED.
5. **Production (SIG-5)** — permanently RED · shield armed on paper.

## Verify

1. Install current Paper Trader zip.
2. Open Desk Tools → **AEGIS-9 Green Signals** card.
3. Confirm Canary/Production rows show Live locked RED VETO.
4. `GET /api/tools/aegis9` returns `live_locked: true`, `state: STATE_0_PAPER`.
