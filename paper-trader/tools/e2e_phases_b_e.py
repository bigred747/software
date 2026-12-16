#!/usr/bin/env python3
"""End-to-end paper simulation check for Phases B–E. Live must stay locked."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    errors: list[str] = []

    from paper_trader import __version__
    from paper_trader.schwab_auth import set_live_trading
    from paper_trader.schwab_shadow import shadow_snapshot
    from paper_trader.asset_sim import classify_symbol, simulate_fill, FUTURE_SPECS
    from paper_trader.sizing import get_sizing, set_sizing, size_buy
    from paper_trader.precision import PRECISION_FLOOR, score_setup, log_outcome, process_memory_summary
    from paper_trader.command_center import startup_banner, live_locked
    from paper_trader.doctor import run_doctor
    from paper_trader.schwab_vault import preflight_protect, save_credentials, load_credentials, vault_root

    print(f"VERSION={__version__}")

    # Zero-breakage vault
    protect = preflight_protect(reason="e2e")
    if not protect.get("ok") or not protect.get("live_locked"):
        errors.append(f"vault preflight fail: {protect}")
    else:
        print("PASS durable vault", vault_root(), protect.get("detail"))
    save_credentials(app_key="e2e-test-key-abcdefgh", app_secret="e2e-test-secret-ijklmnop")
    if not load_credentials().get("app_key"):
        errors.append("vault credentials not durable")
    else:
        print("PASS vault credentials roundtrip")

    # Live lock
    try:
        set_live_trading(True, confirmed=True)
        errors.append("Live unlock succeeded — FAIL")
    except ValueError:
        print("PASS live locked")

    # Phase B
    shadow = shadow_snapshot()
    if shadow.get("live_locked") is not True or shadow.get("orders") is not False:
        errors.append(f"Phase B shadow lock fail: {shadow}")
    else:
        print("PASS Phase B shadow", shadow.get("detail"))

    # Phase C
    if classify_symbol("/MES").kind != "future" or len(FUTURE_SPECS) < 8:
        errors.append("Phase C future specs incomplete")
    set_sizing("cash")
    cash = size_buy(10_000, 100.0, atr=2.0, symbol="SPY")
    set_sizing("risk_1pct")
    risk = size_buy(10_000, 100.0, atr=2.0, symbol="SPY")
    set_sizing("cash")
    fut = simulate_fill("/MES", "buy", 1, 5200.0, sizing="cash", equity=20_000)
    if not (cash["shares"] > risk["shares"] > 0 and fut.get("ok") and get_sizing()["mode"] == "cash"):
        errors.append(f"Phase C sizing/sim fail cash={cash} risk={risk} fut={fut}")
    else:
        print("PASS Phase C sizing + futures paper sim")

    # Phase D
    good = score_setup(
        {
            "edge_fire": True,
            "best_ready": True,
            "fire5": True,
            "confirm_lock": True,
            "tide_clear": True,
            "lane_open": True,
            "sizing_ok": True,
            "spread_ok": True,
            "session_ok": True,
            "margin_ok": True,
            "not_extended": True,
            "learn_win_rate": 0.7,
            "schwab_connected": True,
            "shadow_healthy": True,
            "refresh_ok": True,
            "safe_ok": True,
            "breaker_clear": True,
            "hour_denver": 11,
            "weekday": 2,
        }
    )
    bad = score_setup({"edge_fire": False, "confirm_lock": False, "learn_win_rate": 0.05})
    if PRECISION_FLOOR != 95 or good["reject"] or not bad["reject"]:
        errors.append(f"Phase D gate fail good={good} bad={bad}")
    else:
        log_outcome({**good, "paper_pnl": 1.0, "shadow_pnl": 0.5, "tag": "e2e"})
        print("PASS Phase D precision", good["score"], process_memory_summary().get("detail"))

    # Phase E
    banner = startup_banner(host="192.168.0.10", port=8787)
    if not (live_locked() and banner["live_locked"] and banner["url"].startswith("http://192.168.0.10:8787")):
        errors.append(f"Phase E banner fail {banner}")
    else:
        print("PASS Phase E banner", banner["url"])

    # Doctor
    doc = run_doctor()
    if not doc.get("ok") or not doc.get("live_locked"):
        errors.append("doctor FAIL: " + json.dumps({"failed": doc.get("failed"), "items": doc.get("items")}, default=str)[:800])
    else:
        print("PASS doctor", doc.get("version"))

    if errors:
        print("E2E FAILURES:")
        for err in errors:
            print(" -", err)
        return 1
    print("E2E OK · Phases B–E · Live locked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
