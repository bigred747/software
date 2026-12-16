# Master Finance + Trading Bot Tools — Quick Reference

## Workbook tabs (Excel / Numbers)
Open `Master_401k_Workbook.xlsx`:
- `README_Install` — install & verification
- `Dashboard` — KPI roll-up (401k + Option Finder)
- `Master 401k` — Modules A–E + 6 Green Signals
- `Master Option Finder` — strike engine + GREEN/RED ladder

## Bot Tools (`paper-trader/tools/`)

| Tool | Module | CLI | Dock |
|------|--------|-----|------|
| Master 401k Planner | `master_401k_planner.py` | `python -m paper_trader master-401k` | Tools → **401(k)** |
| Master Option Finder | `master_option_finder.py` | `python -m paper_trader option-finder` | Tools → **Options Desk** |

List registry:
```bash
cd paper-trader
python -m paper_trader tools
```

JSON examples:
```bash
python -m paper_trader master-401k --age 50 --tax-year 2026 --json
python -m paper_trader option-finder --ticker SPY --price 450 --iv 0.18 --dte 35 --json
```

Smoke test:
```bash
python tools/test_finance_tools.py
```

## What the tools return
- **401k:** 2026/2027 IRS deferral + 415(c) limits, SECURE 2.0 $150k Roth catch-up gate, paycheck pacing, projection helpers, 6 GREEN/RED/AMBER signals.
- **Option Finder:** 1-SD expected move, recommended strike by strategy mode, 15-strike ladder with GREEN/RED liquidity·delta·earnings·size gates.

Paper guidance only. Live trading stays locked.
