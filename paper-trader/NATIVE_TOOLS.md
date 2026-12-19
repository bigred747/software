# Native Tools (no Excel)

| Tool | Module | API | Tools dock |
|------|--------|-----|------------|
| Master 401k | `tools/master_401k_planner.py` (+ `master_401k.py`) | `POST /api/tools/master-401k` | **Master 401k** |
| Option Finder | `tools/master_option_finder.py` | `POST /api/tools/option-finder` | **Options** |

```bash
python -m paper_trader tools
python -m paper_trader master-401k --json
python -m paper_trader option-finder --ticker SPY --json
python tools/test_native_finance_e2e.py
```
