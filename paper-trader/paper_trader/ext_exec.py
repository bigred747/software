"""Routes and background loops for execution status, refusals, and reconciliation."""

from __future__ import annotations

import threading
import time

from paper_trader import execution_guard as guard
from paper_trader import market_calendar, reconciler


def status(desk, symbol: str = "") -> dict:
    from paper_trader.schwab_auth import live_armed

    symbol = (symbol or desk.journal.symbol).upper()
    data = desk.ledger.load()
    try:
        rejections = desk.account_book({})["rejections"]
    except Exception:
        rejections = list(reversed(data["rejections"]))
    return {
        "ok": True, "symbol": symbol,
        "session": market_calendar.check_session(market_calendar.market_for(symbol)),
        "sessions": market_calendar.board(),
        "mode": "LIVE" if live_armed() else "PAPER",
        "live_configured": guard.live_mode_configured(),
        "kill": desk.kill_reason(),
        "whole_units": desk.ledger.whole_units_on(),
        "limits": {k: guard.number(k) for k in guard.DEFAULTS if k.startswith(("MAX_", "OPEN_", "CLOSE_"))},
        "rejections": rejections,
        "live_fills": list(reversed(data["live_fills"]))[:100],
        "live_working": data["live_working"],
        "live_account": data.get("live_account"),
        "live_error": data.get("live_error", ""),
    }


def handle(desk, method, path, query, body):
    if not path.startswith("/api/exec/"):
        return None
    if method == "GET" and path == "/api/exec/status":
        return status(desk, query.get("symbol", ""))
    if method == "GET" and path == "/api/exec/session":
        symbol = (query.get("symbol") or desk.journal.symbol).upper()
        return market_calendar.check_session(market_calendar.market_for(symbol))
    if method == "POST" and path == "/api/exec/prefs":
        if not isinstance(body.get("whole_units"), bool):
            raise ValueError("whole_units must be true or false")
        desk.ledger.set_whole_units(body["whole_units"])
        return {"ok": True, "whole_units": body["whole_units"]}
    if method == "POST" and path == "/api/exec/rejections/clear":
        desk.ledger.clear_rejections()
        book = desk._load_options()
        book["fires"] = [r for r in book.get("fires") or [] if r.get("status") != "refused"]
        desk._save_options(book)
        from paper_trader import bot_guards

        bot_guards.clear_refusals(desk.guard_dir)
        return {"ok": True}
    if method == "POST" and path == "/api/exec/live-option":
        return desk.live_option(body)
    return None


def _orders_loop(desk):
    while True:
        time.sleep(15)
        try:
            desk.work_all()
            with desk.lock:
                desk._check_daily_loss()
        except Exception:
            pass


def _slow_loop(desk):
    from paper_trader.schwab_adapter import SchwabLiveBrokerAdapter
    from paper_trader.schwab_auth import connection_status, live_armed

    while True:
        time.sleep(reconciler.INTERVAL_SEC)
        try:
            if market_calendar.check_session("US_ETF_OPTION")["open"]:
                desk.close_expiring()
                if desk._load_options().get("working"):
                    desk.options_book_view()
        except Exception:
            pass
        try:
            if not connection_status().get("connected"):
                continue
            broker = SchwabLiveBrokerAdapter()
            broker.token_status()
            armed = live_armed()
            if armed or desk.ledger.load()["live_working"]:
                snap = reconciler.reconcile(desk.ledger, broker, desk._live_trip if armed else None)
                if armed and snap.get("ok"):
                    desk.close_expiring_live(broker, snap["positions"])
        except Exception:
            pass


def start(desk):
    threading.Thread(target=_orders_loop, args=(desk,), daemon=True, name="working-orders").start()
    threading.Thread(target=_slow_loop, args=(desk,), daemon=True, name="exec-reconcile").start()
