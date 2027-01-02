"""Local-only desk. Listens on 127.0.0.1 and serves market quotes."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse


def json_safe(value):
    """Replace NaN/±Inf so json.dumps(..., allow_nan=False) never blows up the desk."""
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return value

from paper_trader import __version__
from paper_trader import terminal_feed
from paper_trader import alert_dispatcher
from paper_trader import order_lifecycle
from paper_trader import risk_manager
from paper_trader.breadth import snapshot as breadth_snapshot
from paper_trader.backtest import present, run_backtest
from paper_trader.guard import (
    artex_blocked_status,
    desk_files_alone_status,
    foreign_scripts_status,
    isolation_status,
    temp_zip_blocked_status,
)
from paper_trader.install import (
    desktop_opener_present,
    other_copies,
    remove_desktop_opener,
    single_copy_status,
    write_desktop_opener,
)
from paper_trader.journal import (
    Journal,
    clean_fill,
    default_journal,
    journal_from_dict,
    journal_to_dict,
    load_journal,
    make_ticket,
    market_view,
    save_journal,
    ticket_decision,
    view_journal,
    write_json,
)
from paper_trader.learn import (
    allow_entry,
    buys_on,
    book_view,
    bought_on,
    closed_bars,
    desk_day,
    ensure_learner,
    mood,
    remove_startup,
    startup_present,
    write_startup,
    pick_note,
    rank_leaders,
    rank_today,
    record_fill_lesson,
    remember_day_buy,
    remember_focus,
    remember_scan_switch,
    remember_symbols,
    register_desk_page,
    scan_report,
    score_row,
    stamp_process_on_fills,
    current_process,
    note_new_process,
    symbol_rows,
    touch_symbol,
)

register_desk_page("deskpool", "Desk Pool · Big Prints · Form Prints · Civic Trades")
from paper_trader.model import params_from_dict
from paper_trader.indicators import squeeze, squeeze_alert
from paper_trader import quotes
from paper_trader import brackets
from paper_trader import session_guard
from paper_trader import shadow_exec
from paper_trader import desk_exec, execution_guard, market_calendar
from paper_trader.desk_pool import civic_trades, desk_pool_open, form_prints, pool_gates, seat_flow_scan
from paper_trader.samples import catalog_size, search_symbols, warm
from paper_trader.schwab_auth import (
    authorize_url as schwab_authorize_url,
    connection_status as schwab_connection_status,
    disconnect as schwab_disconnect,
    finish_oauth as schwab_finish_oauth,
    set_live_trading as schwab_set_live_trading,
    set_market_data as schwab_set_market_data,
    signal_item as schwab_signal_item,
    test_connection as schwab_test_connection,
)
from paper_trader.schwab_env import status_report as schwab_status_report
from paper_trader.schwab_shadow import shadow_snapshot as schwab_shadow_snapshot
from paper_trader.asset_sim import asset_view as asset_sim_view
from paper_trader.sizing import get_sizing, set_sizing, size_buy
from paper_trader.precision import (
    PRECISION_FLOOR,
    log_outcome as precision_log_outcome,
    process_memory_summary,
    score_setup as precision_score_setup,
)

WEB_ROOT = Path(__file__).resolve().parents[1] / "web"
STATIC = {
    "/index.html": "index.html",
    "/": "index.html",
    "/app.js": "app.js",
    "/app.css": "app.css",
    "/engine.js": "engine.js",
    "/live.js": "live.js",
    "/study.js": "study.js",
    "/frames.js": "frames.js",
    "/fibs.js": "fibs.js",
    "/volume_spike_engine.js": "volume_spike_engine.js",
    "/volume_spike_ui.js": "volume_spike_ui.js",
    "/alerts_ui.js": "alerts_ui.js",
    "/options_tools.js": "options_tools.js",
    "/range_print_engine.js": "range_print_engine.js",
    "/range_print_ui.js": "range_print_ui.js",
    "/f401k.js": "f401k.js",
    "/options_desk.js": "options_desk.js",
    "/master_finance_ui.js": "master_finance_ui.js",
    "/booster.js": "booster.js",
    "/desk_tools_engine.js": "desk_tools_engine.js",
    "/first_principles_engine.js": "first_principles_engine.js",
    "/future_proof_quant_guard.js": "future_proof_quant_guard.js",
    "/master_elite_engine.js": "master_elite_engine.js",
    "/aegis9_green_signals.js": "aegis9_green_signals.js",
    "/quant_bridge.js": "quant_bridge.js",
    "/quant.worker.js": "quant.worker.js",
    "/daily_trade_ledger.js": "daily_trade_ledger.js",
    "/about_to_fire_radar.js": "about_to_fire_radar.js",
    "/desk_tools_panel.js": "desk_tools_panel.js",
    "/frame.js": "frame.js",
    "/frame.html": "frame.html",
    "/schwab-wait.html": "schwab-wait.html",
    "/manifest.webmanifest": "manifest.webmanifest",
    "/icon.png": "icon.png",
}
TYPES = {
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "app.css": "text/css; charset=utf-8",
    "engine.js": "text/javascript; charset=utf-8",
    "live.js": "text/javascript; charset=utf-8",
    "study.js": "text/javascript; charset=utf-8",
    "frames.js": "text/javascript; charset=utf-8",
    "fibs.js": "text/javascript; charset=utf-8",
    "volume_spike_engine.js": "text/javascript; charset=utf-8",
    "volume_spike_ui.js": "text/javascript; charset=utf-8",
    "alerts_ui.js": "text/javascript; charset=utf-8",
    "options_tools.js": "text/javascript; charset=utf-8",
    "range_print_engine.js": "text/javascript; charset=utf-8",
    "range_print_ui.js": "text/javascript; charset=utf-8",
    "f401k.js": "text/javascript; charset=utf-8",
    "options_desk.js": "text/javascript; charset=utf-8",
    "master_finance_ui.js": "text/javascript; charset=utf-8",
    "booster.js": "text/javascript; charset=utf-8",
    "desk_tools_engine.js": "text/javascript; charset=utf-8",
    "first_principles_engine.js": "text/javascript; charset=utf-8",
    "future_proof_quant_guard.js": "text/javascript; charset=utf-8",
    "master_elite_engine.js": "text/javascript; charset=utf-8",
    "aegis9_green_signals.js": "text/javascript; charset=utf-8",
    "quant_bridge.js": "text/javascript; charset=utf-8",
    "quant.worker.js": "text/javascript; charset=utf-8",
    "daily_trade_ledger.js": "text/javascript; charset=utf-8",
    "about_to_fire_radar.js": "text/javascript; charset=utf-8",
    "desk_tools_panel.js": "text/javascript; charset=utf-8",
    "frame.js": "text/javascript; charset=utf-8",
    "frame.html": "text/html; charset=utf-8",
    "schwab-wait.html": "text/html; charset=utf-8",
    "manifest.webmanifest": "application/manifest+json",
    "icon.png": "image/png",
}
for _extra in sorted(WEB_ROOT.glob("ext_*")):
    _kind = {".js": "text/javascript", ".css": "text/css", ".html": "text/html"}.get(_extra.suffix)
    if _kind:
        STATIC["/" + _extra.name] = _extra.name
        TYPES[_extra.name] = _kind + "; charset=utf-8"
_STATIC_BYTES: dict[str, bytes] = {}
_LOCAL_HOSTS = {"127.0.0.1", "localhost"}
_LOCAL_CLIENTS = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
_SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
    ("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'"),
    ("Cache-Control", "no-store"),
)


_QUIET_ERRORS: dict[str, float] = {}
BREAKER_DROP = 0.05
PAPER_SLIP_BPS = 5.0
SHELF_LIMIT = 60


def fill_price(last: float, side: str, bid: float | None = None, ask: float | None = None) -> float:
    """Shadow fill. Uses bid and ask when both are real. Otherwise the last trade plus slip."""
    filled = shadow_exec.shadow_fill(side, last, bid, ask, PAPER_SLIP_BPS)
    price = filled.get("price")
    if price is None:
        slip = PAPER_SLIP_BPS / 10_000.0
        return last * (1 + slip) if side == "buy" else last * (1 - slip)
    return float(price)


def fill_note(side: str, last: float, price: float, fee_bps: float) -> dict:
    return {
        "side": side,
        "quote": last,
        "price": price,
        "slip_bps": PAPER_SLIP_BPS,
        "fee_bps": fee_bps,
        "at": int(time.time()),
    }
QUOTE_HOSTS = {"query1.finance.yahoo.com"}
# taskkill is allowed in FORCE-UPGRADE / Start (frees port 8765). Block real script runners.
LAUNCHER_BLOCKED = (
    "powershell", "cscript", "wscript", "zone.identifier", "unblock-file", ".vbs",
    "add-mpexclusion", "set-mppreference", "exclusionpath", "reg add", "netsh", "pip",
)
LIVE_NOTE = "Live is off. Turn Live Trading on after Schwab Connect to send a real order. Paper stays the default."
BREAKER_NOTE = "The circuit breaker is on. Buys stop until tomorrow. Sells still work."


def load_breaker(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def save_breaker(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def breaker_view(data: dict, day: str) -> dict:
    tripped = str(data.get("day") or "") == day
    start = float(data.get("start_equity") or 0) if str(data.get("start_day") or "") == day else 0.0
    return {
        "tripped": tripped,
        "reason": str(data.get("reason") or "") if tripped else "",
        "at": int(data.get("at") or 0) if tripped else 0,
        "drop_pct": round(BREAKER_DROP * 100, 2),
        "start_equity": start,
        "day": day,
        "hmm_regime": str(data.get("hmm_regime") or "") if tripped else "",
    }


def mode_guard(mode: str) -> None:
    if mode == "live":
        from paper_trader.schwab_auth import live_armed

        if not live_armed():
            raise ValueError(LIVE_NOTE)
        return
    if mode != "paper":
        raise ValueError("This desk only runs in paper mode")


def _url_host(url: str) -> str:
    return urlparse(url.replace("{symbol}", "X")).hostname or ""


CONFIRM_PATHS = frozenset({"/api/paper/trade", "/api/paper/ticket", "/api/paper/halt", "/api/options/order", "/api/options/auto", "/api/options/cancel"})
CONFIRM_NOTE = "Confirm first. Every paper buy and sell needs the second warning, even from Auto."

LOUD_CALLS = ("task" + "kill", "os." + "kill(", "winreg", "schtasks", "rmtree(", "Terminate" + "Process")
# install may rmtree other Paper Trader folders on erase-others; learn may end orphan Bot PIDs.
LOUD_ALLOWED = {
    # install may end locked desk PIDs during FORCE-UPGRADE, then rmtree old copies.
    "install.py": {"rmtree(", "task" + "kill"},
    "learn.py": {"task" + "kill", "os." + "kill("},
}


def _loud_calls() -> list[str]:
    """Scan this program's own files for calls that end programs, edit the registry, or delete folders."""
    found: list[str] = []
    for path in sorted(Path(__file__).resolve().parent.glob("*.py")):
        if path.name == "server.py":
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for word in LOUD_CALLS:
            if word in text and word not in LOUD_ALLOWED.get(path.name, set()):
                found.append(f"{word} in {path.name}")
    return found


def program_fingerprint() -> str:
    """Hash of the program files so a change after start-up is noticed."""
    import hashlib

    root = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    names = sorted(root.glob("paper_trader/*.py")) + sorted(root.glob("web/*.*")) + sorted(root.glob("*.bat"))
    for path in names:
        if path.name.endswith((".test.mjs",)):
            continue
        digest.update(path.name.encode("utf-8"))
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(b"?")
    return digest.hexdigest()


def order_rules_probe() -> tuple[bool, str]:
    """Run the order rules on made-up bars that never touch the quote feed or the journal."""
    from datetime import date, timedelta

    from paper_trader.model import Bar, Params

    market = 100.05
    cases = [
        ({"side": "buy", "kind": "market"}, 100.0, (True, market)),
        ({"side": "buy", "kind": "limit", "limit": 95}, 100.0, (False, None)),
        ({"side": "buy", "kind": "limit", "limit": 95}, 94.0, (True, 94.0)),
        ({"side": "sell", "kind": "limit", "limit": 105}, 104.0, (False, None)),
        ({"side": "sell", "kind": "limit", "limit": 105}, 106.0, (True, 106.0)),
        ({"side": "buy", "kind": "stop", "stop": 105}, 100.0, (False, None)),
        ({"side": "buy", "kind": "stop", "stop": 105}, 106.0, (True, market)),
        ({"side": "sell", "kind": "stop", "stop": 95}, 94.0, (True, market)),
    ]
    for raw, last, expect in cases:
        fills, price, _ = ticket_decision(make_ticket(raw), last, market)
        if fills != expect[0] or (expect[1] is not None and abs(price - expect[1]) > 1e-9):
            return False, f"A {raw['kind']} {raw['side']} order did not follow its rule"
    start = date(2024, 1, 1)
    bars = [Bar((start + timedelta(days=index)).isoformat(), 100.0, 101.0, 99.0, 100.0, 1.0) for index in range(40)]
    params = Params()
    day = bars[-1].date
    held = run_backtest(bars, params, end=len(bars), close_orders=[(day, "buy", 100.05)])
    flat = run_backtest(bars, params, end=len(bars), close_orders=[(day, "buy", 100.05), (day, "sell", 99.95)])
    if not held.shares > 0 or flat.shares != 0:
        return False, "A paper buy then sell did not end flat"
    if flat.cash > params.cash:
        return False, "A round trip made money from nothing"
    return True, f"{len(cases)} order rules and a buy then sell round trip passed"


def _ticker_ok(symbol: str) -> bool:
    if not symbol:
        return False
    found = search_symbols(symbol, "", 8)
    rows = found.get("symbols")
    return isinstance(rows, list) and any(row.get("symbol") == symbol for row in rows)


class Desk(desk_exec.ExecMixin):
    def __init__(self, state_path: Path) -> None:
        self.state_path = state_path
        self.lock = threading.Lock()
        self.journal = load_journal(state_path)
        self.learn_path = state_path.with_name("learn_state.json")
        self.watch_path = state_path.with_name("learn_watch.json")
        self.breaker_path = state_path.with_name("breaker.json")
        self.kill_path = state_path.with_name("risk_kill.json")
        self.week_path = state_path.with_name("risk_week.json")
        self.loss_path = state_path.with_name("quants_loss.json")
        self.order_path = state_path.with_name("order_ids.json")
        self.bracket_path = state_path.with_name("brackets.json")
        self.reconcile_path = state_path.with_name("schwab_reconcile.json")
        self.shelf_path = state_path.with_name("paper_book.json")
        self.options_path = state_path.with_name("options_book.json")
        self.fingerprint = program_fingerprint()
        self.expect_learner = False
        self.ticket_fills: list[dict] = []
        self.after_hours = False

    def snapshot(self) -> dict:
        with self.lock:
            if self.journal.working:
                report = order_lifecycle.reconcile(self.journal.working, self.order_path)
                if report["duplicates_removed"]:
                    self.journal.working = report["working"]
                    save_journal(self.state_path, self.journal)
                self._work_locked(quotes.load_bars(self.journal.symbol))
            try:
                self._enforce_bracket(quotes.load_bars(self.journal.symbol))
            except Exception:
                pass
            payload = self._guard(view_journal(self.journal))
            payload["risk"] = self.risk_snapshot(payload)
            payload["reconcile"] = order_lifecycle.reconcile(self.journal.working, self.order_path)
            payload["session"] = session_guard.session_state()
            payload["bracket"] = brackets.load(self.bracket_path).get(str(self.journal.symbol).upper())
            return payload

    def _schwab_book(self) -> dict | None:
        """Real Schwab bid and ask when connected. Missing fields stay unread."""
        if session_guard.sample_clock_skipped():
            return None
        try:
            from paper_trader.schwab_auth import connection_status
            from paper_trader.schwab_client import quote

            if market_calendar.market_for(self.journal.symbol) != "US_EQUITY":
                return None
            if not connection_status().get("connected"):
                return None
            row = quote(self.journal.symbol)
        except Exception:
            return None
        if not row.get("ok"):
            return None
        return row

    def _fill_for(self, side: str, last: float) -> float:
        book = self._schwab_book()
        if not book or not book.get("last") or abs(float(book["last"]) / last - 1) > 0.02:
            return fill_price(last, side)
        return fill_price(last, side, book.get("bid"), book.get("ask"))

    def _session_block(self, kind: str, *, live: bool = False) -> None:
        if live:
            reason = session_guard.order_block(self.journal.symbol, kind)
        else:
            reason = session_guard.paper_order_block(self.journal.symbol, kind, after_hours=self.after_hours)
        if reason:
            raise ValueError(reason)

    def after_hours_state(self) -> dict:
        window = session_guard.after_hours_window()
        futures_open = session_guard.futures_night_open()
        if self.after_hours and futures_open:
            detail = "After hours is on. Paper futures can trade while the night session is open, and only a GREEN closed-bar read can buy."
        elif self.after_hours and window:
            detail = "After hours is on. Paper stock and ETF orders use the real after-hours print. A missing print stays unread."
        elif self.after_hours:
            detail = "After hours is on. The stock after-hours window and the futures night session are both closed."
        else:
            detail = "After hours is off. Press AFTER HOURS for stock after-hours trades and GREEN futures night trades."
        return {
            "enabled": bool(self.after_hours),
            "window_open": window,
            "futures_open": futures_open,
            "detail": detail,
        }

    def set_after_hours(self, enabled: bool) -> dict:
        self.after_hours = bool(enabled)
        return self.after_hours_state()

    def _after_hours_active(self) -> bool:
        if session_guard.future_symbol(self.journal.symbol):
            return False
        return bool(self.after_hours) and session_guard.after_hours_window() and not quotes.crypto_symbol(self.journal.symbol)

    def _night_futures_active(self) -> bool:
        return bool(self.after_hours) and session_guard.future_symbol(self.journal.symbol) and session_guard.futures_night_open()

    def session_price(self, symbol: str) -> dict:
        """Best real price for the session box. Schwab bid and ask win when they are published."""
        text = str(symbol or self.journal.symbol or "").upper()
        row = quotes.session_price_box(text)
        bid = None
        ask = None
        if not session_guard.sample_clock_skipped():
            try:
                from paper_trader.schwab_auth import connection_status
                from paper_trader.schwab_client import quote

                if market_calendar.market_for(text) == "US_EQUITY" and connection_status().get("connected"):
                    book = quote(text)
                    if book.get("ok"):
                        bid = book.get("bid")
                        ask = book.get("ask")
                        schwab_last = book.get("last")
                        if row.get("ok") and schwab_last and float(schwab_last) > 0 and row.get("live"):
                            row["price"] = float(schwab_last)
                            row["source"] = "schwab"
            except Exception:
                bid = None
                ask = None
        try:
            bid_n = float(bid) if bid is not None else None
        except (TypeError, ValueError):
            bid_n = None
        try:
            ask_n = float(ask) if ask is not None else None
        except (TypeError, ValueError):
            ask_n = None
        if bid_n is not None and bid_n <= 0:
            bid_n = None
        if ask_n is not None and ask_n <= 0:
            ask_n = None
        row["bid"] = bid_n
        row["ask"] = ask_n
        last = row.get("price") if row.get("ok") else None
        row["best_buy"] = ask_n if ask_n else last
        row["best_sell"] = bid_n if bid_n else last
        if row.get("ok") and bid_n and ask_n:
            row["detail"] = str(row.get("detail") or "") + " Best buy is the ask. Best sell is the bid."
        elif row.get("ok"):
            row["detail"] = str(row.get("detail") or "") + " Bid and ask are unread. Best price is the last real print."
        return row

    def night_futures_view(self) -> dict:
        from paper_trader import night_futures

        if not self.after_hours:
            return {"ok": True, "enabled": False, "rows": [], "detail": "AFTER HOURS is off. Night futures stay closed."}
        if not session_guard.futures_night_open():
            return {"ok": True, "enabled": True, "rows": [], "detail": "Futures night session is closed. Nothing was ranked."}
        rows = []
        for symbol in night_futures.catalog_futures():
            try:
                bars = quotes.load_bars(symbol, refresh=False)
                price = float(bars[-1].close) if bars else None
                rows.append(night_futures.night_read(symbol, bars, price))
            except Exception:
                rows.append({"symbol": symbol, "green": False, "score": None, "price": None, "detail": "Quote unread. No price was invented."})
        ranked = night_futures.rank_night(rows)
        detail = "Best GREEN futures of the night." if ranked else "No futures are GREEN on the closed-bar night read."
        return {"ok": True, "enabled": True, "rows": ranked, "detail": detail}

    def _paper_last(self, bars: list) -> float:
        if self._after_hours_active():
            row = quotes.after_hours_quote(self.journal.symbol, refresh=True)
            if not row.get("ok"):
                raise ValueError(str(row.get("detail") or "After-hours quote is unread. No price was invented."))
            return float(row["price"])
        if not bars:
            raise ValueError("The quote feed did not answer. Paper trade waits for a fresh quote.")
        return float(bars[-1].close)

    def _enforce_bracket(self, bars: list) -> None:
        if session_guard.sample_clock_skipped() or not bars:
            return
        if str(self.journal.symbol).upper() not in brackets.load(self.bracket_path):
            return
        if view_journal(self.journal)["shares"] <= 0:
            return
        is_open, override, _why = self._fill_window()
        if not is_open:
            return
        mark_price = override or float(bars[-1].close)
        marked = brackets.mark(self.journal.symbol, mark_price, self.bracket_path)
        if not marked or marked.get("hit") not in {"stop", "tp2"}:
            return
        last = mark_price
        before = float(view_journal(self.journal)["shares"])
        price = self._fill_for("sell", last)
        self.journal.close_orders.append((bars[-1].date, "sell", price))
        self._log_fill("sell", last, price, before, "bracket " + str(marked.get("hit")))
        brackets.clear(self.journal.symbol, self.bracket_path)
        self._drop_protective()
        save_journal(self.state_path, self.journal)

    def place(self, raw: dict) -> dict:
        try:
            return self._place(raw)
        except ValueError as exc:
            self._refuse(str(raw.get("side") or ""), str(exc), str(raw.get("source") or "ticket"))
            raise

    def _place(self, raw: dict) -> dict:
        ticket = make_ticket(raw)
        with self.lock:
            bars = quotes.load_bars(self.journal.symbol, refresh=True)
            side = ticket["side"]
            from paper_trader.schwab_auth import live_armed

            if live_armed() and str(raw.get("source") or "") not in {"strategy", "protective"}:
                return self._live_ticket(ticket, bars, raw)
            resting = ticket["kind"] != "market"
            if side == "buy" and self.breaker()["tripped"]:
                raise ValueError(BREAKER_NOTE)
            if resting:
                # Resting orders are accepted at any hour and fill only inside a session.
                is_open, override, closed_note = self._fill_window()
                last = override or float(bars[-1].close)
            else:
                self._session_block("market")
                is_open, closed_note = True, ""
                last = self._paper_last(bars)
            view_before = float(view_journal(self.journal)["shares"])
            held = view_before > 0
            if side == "buy" and held:
                raise ValueError("A paper long is already open. Sell it before buying again.")
            if side == "sell" and not held:
                raise ValueError("Nothing to sell. The paper account is flat.")
            if side == "buy" and self.breaker()["tripped"]:
                raise ValueError(BREAKER_NOTE)
            client_id = str(raw.get("client_order_id") or "").strip()
            if client_id:
                known = order_lifecycle.lookup(client_id, self.order_path)
                if known:
                    payload = self._guard(view_journal(self.journal))
                    payload["duplicate"] = True
                    payload["client_order_id"] = client_id
                    payload["order_state"] = known.get("state")
                    return payload
            if side == "buy":
                self._refuse_buy(bars, resting=resting, queued=not is_open)
                if is_open and self._night_futures_active():
                    from paper_trader import night_futures

                    blocked = night_futures.buy_block(self.journal.symbol, bars, last)
                    if blocked:
                        raise ValueError(blocked)
            if ticket["kind"] in {"stop", "stop_limit"}:
                if side == "buy" and ticket["stop"] <= last:
                    raise ValueError("A buy stop must sit above the last price.")
                if side == "sell" and ticket["stop"] >= last:
                    raise ValueError("A sell stop must sit below the last price.")
            source = str(raw.get("source") or "")
            for other in self.journal.working:
                if resting and all(other.get(k) == ticket[k] for k in ("side", "kind", "tif", "limit", "stop")):
                    raise ValueError(f"The same order is already working as order {other.get('id')}.")
            ticket["id"] = str(self.journal.next_order_id)
            ticket["day"] = self._order_day() if resting else desk_day()
            ticket["placed_at"] = int(time.time())
            if source:
                ticket["source"] = source[:20]
            if client_id:
                ticket["client_order_id"] = client_id
            fills, price, triggered = (False, 0.0, False)
            if is_open:
                fills, price, triggered = ticket_decision(ticket, last, self._fill_for(side, last))
            ticket["triggered"] = triggered
            if fills:
                self._book_fill(bars, side, last, price, 0.0 if side == "buy" else view_before, "strategy" if source == "strategy" else "ticket")
            else:
                if side == "buy":
                    ticket["qty"] = self._size(bars, float(ticket["limit"] or ticket["stop"]))
                ticket["wait"] = "Waiting for price" if is_open else closed_note
                self.journal.working.append(ticket)
            self.journal.next_order_id += 1
            save_journal(self.state_path, self.journal)
            if client_id:
                order_lifecycle.remember(
                    client_id,
                    {
                        "order_id": ticket["id"],
                        "symbol": self.journal.symbol,
                        "side": side,
                        "state": "FILLED" if fills else "SUBMITTED",
                    },
                    self.order_path,
                )
            payload = self._guard(view_journal(self.journal))
            if fills:
                payload["last_action"] = side
                payload["fill"] = fill_note(side, last, price, self.journal.params.fee_bps)
                alert_dispatcher.enqueue(
                    "fill",
                    {
                        "title": "Paper fill",
                        "text": f"{side} {self.journal.symbol} at {price:.4f}. Paper only.",
                        "tone": "buy" if side == "buy" else "sell",
                        "symbol": self.journal.symbol,
                        "price": price,
                    },
                )
            else:
                payload["last_action"] = "working"
                payload["order"] = dict(ticket)
            payload["risk"] = self.risk_snapshot(payload)
            return payload

    def cancel(self, raw: dict) -> dict:
        order_id = str(raw.get("id") or "")
        symbol = str(raw.get("symbol") or self.journal.symbol)
        with self.lock:
            if symbol and symbol != self.journal.symbol:
                rows = self._read_shelf()
                row = rows.get(symbol)
                if not isinstance(row, dict) or not isinstance(row.get("journal"), dict):
                    raise ValueError("That working order was not found")
                journal = journal_from_dict(row["journal"])
                if order_id == "all":
                    journal.working = []
                else:
                    before = len(journal.working)
                    journal.working = [item for item in journal.working if item.get("id") != order_id]
                    if len(journal.working) == before:
                        raise ValueError("That working order was not found")
                row["journal"] = journal_to_dict(journal)
                rows[symbol] = row
                self._write_shelf(rows)
                return self._guard(view_journal(self.journal))
            if order_id == "all":
                self.journal.working = []
            else:
                before = len(self.journal.working)
                self.journal.working = [item for item in self.journal.working if item.get("id") != order_id]
                if len(self.journal.working) == before:
                    raise ValueError("That working order was not found")
            save_journal(self.state_path, self.journal)
            return self._guard(view_journal(self.journal))

    def _log_fill(self, side: str, quote: float, price: float, before_shares: float, reason: str) -> None:
        """Remember one paper fill so the Journal can list it even while the position stays open."""
        after = view_journal(self.journal)
        if side == "buy":
            qty = float(after["shares"])
            pnl = 0.0
        else:
            qty = float(before_shares)
            rows = after.get("trades") or []
            pnl = float(rows[-1]["pnl"]) if rows else 0.0
        process = current_process(self.learn_path, self.journal.symbol)
        fill = {
            "at": int(time.time()),
            "symbol": self.journal.symbol,
            "side": side,
            "qty": qty,
            "price": price,
            "quote": quote,
            "fee_bps": self.journal.params.fee_bps,
            "pnl": pnl,
            "reason": reason,
        }
        if process:
            fill["process"] = process
        fill.update(self._ai_stamp())
        self.journal.fills.append(fill)
        self.journal.fills = self.journal.fills[-500:]
        try:
            remember_focus(self.watch_path, self.journal.symbol)
            taught = record_fill_lesson(
                self.learn_path,
                self.journal.symbol,
                side,
                price,
                reason=reason,
                pnl=pnl,
            )
            timing = taught.get("timing") if isinstance(taught, dict) else None
            if isinstance(timing, dict):
                fill["timing_note"] = str(timing.get("note") or "")
                fill["prefer_fire"] = bool(timing.get("prefer_fire"))
            lesson = taught.get("fill") if isinstance(taught, dict) else None
            if isinstance(lesson, dict) and lesson.get("as_of"):
                fill["as_of"] = lesson.get("as_of")
                fill["setup"] = lesson.get("setup") or ""
                if lesson.get("rule"):
                    fill["process"] = lesson.get("rule")
        except (OSError, ValueError):
            pass

    def _read_shelf(self) -> dict:
        try:
            raw = json.loads(self.shelf_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        rows = raw.get("markets") if isinstance(raw, dict) else None
        return rows if isinstance(rows, dict) else {}

    def _write_shelf(self, rows: dict) -> None:
        keep = dict(sorted(rows.items(), key=lambda item: -int(item[1].get("at") or 0))[:SHELF_LIMIT])
        write_json(self.shelf_path, {"version": 1, "markets": keep})

    def _shelve_locked(self) -> None:
        """Put the current market's paper account on the shelf so switching markets never loses it."""
        journal = self.journal
        try:
            view = view_journal(journal)
        except ValueError:
            view = {}
        shares = float(view.get("shares") or 0)
        if not (journal.fills or journal.working or shares > 0):
            return
        rows = self._read_shelf()
        rows[journal.symbol] = {
            "at": int(time.time()),
            "summary": {
                "symbol": journal.symbol,
                "shares": shares,
                "entry": view.get("entry_price"),
                "opened": view.get("entry_date"),
                "last": view.get("last_close"),
                "equity": view.get("equity"),
                "cash": view.get("cash"),
                "start": view.get("start_cash") or journal.params.cash,
            },
            "journal": journal_to_dict(journal),
        }
        self._write_shelf(rows)

    @staticmethod
    def _position_source(fills: list) -> str:
        """A logged buy means you or Auto opened it. Otherwise the history replay did."""
        rows = [item for item in fills if isinstance(item, dict)]
        return "fill" if rows and rows[-1].get("side") == "buy" else "replay"

    def _phone_session(self, journal, view: dict) -> dict:
        """Shape one market's paper account so the phone page can load it."""
        shares = float(view.get("shares") or 0)
        entry = view.get("entry_price")
        cash = float(view.get("cash") or 0)
        cost = float(shares) * float(entry) if shares > 0 and entry else 0.0
        return {
            "symbol": journal.symbol,
            "params": journal.params.to_dict(),
            "cash": cash,
            "shares": shares,
            "entryPrice": entry,
            "entryDate": view.get("entry_date"),
            "cost": cost,
            "trades": [dict(item) for item in (view.get("trades") or []) if isinstance(item, dict)],
            "working": [dict(item) for item in journal.working if isinstance(item, dict)],
            "nextId": max(1, int(journal.next_order_id or 1)),
            "fills": [dict(item) for item in journal.fills if isinstance(item, dict)],
            "ticketFills": [],
            "lastAction": "",
            "last": view.get("last_close"),
        }

    def export_book(self) -> dict:
        """Downloadable paper book for the phone page. Computer and phone keep separate books until you load this file."""
        with self.lock:
            self._shelve_locked()
            sessions: dict = {}
            try:
                current = view_journal(self.journal)
            except ValueError:
                current = {"cash": self.journal.params.cash, "shares": 0, "trades": []}
            if self.journal.fills or self.journal.working or float(current.get("shares") or 0) > 0:
                sessions[self.journal.symbol] = self._phone_session(self.journal, current)
            for symbol, row in self._read_shelf().items():
                if symbol in sessions or not isinstance(row, dict) or not isinstance(row.get("journal"), dict):
                    continue
                journal = journal_from_dict(row["journal"])
                try:
                    view = view_journal(journal)
                except ValueError:
                    note = row.get("summary") or {}
                    view = {
                        "cash": note.get("cash") or journal.params.cash,
                        "shares": note.get("shares") or 0,
                        "entry_price": note.get("entry"),
                        "entry_date": note.get("opened"),
                        "last_close": note.get("last"),
                        "trades": [],
                    }
                if journal.fills or journal.working or float(view.get("shares") or 0) > 0:
                    sessions[symbol] = self._phone_session(journal, view)
            return {
                "version": 1,
                "sessions": sessions,
                "markets": len(sessions),
                "note": "Paper book for the phone page. Load it under Journal on the phone. Nothing goes to a broker.",
            }

    def import_book(self, payload: dict) -> dict:
        """Merge a shared paper book into this computer's shelf and current market when it matches."""
        from dataclasses import replace

        sessions = payload.get("sessions") if isinstance(payload, dict) else None
        if not isinstance(sessions, dict) or not sessions:
            raise ValueError("That file is not a Paper Trader book.")
        with self.lock:
            rows = self._read_shelf()
            loaded = 0
            current_snap_view: dict | None = None
            for symbol, snap in sessions.items():
                if not isinstance(snap, dict):
                    continue
                try:
                    shares = float(snap.get("shares") or 0)
                    cash = float(snap.get("cash") or 0)
                except (TypeError, ValueError):
                    continue
                working = [item for item in (snap.get("working") or []) if isinstance(item, dict) and item.get("id")]
                fills = [row for row in (clean_fill(item) for item in (snap.get("fills") or [])) if row]
                if not (shares > 0 or working or fills):
                    continue
                journal = default_journal()
                journal.symbol = str(symbol)
                if isinstance(snap.get("params"), dict):
                    try:
                        journal.params = params_from_dict(snap["params"])
                    except (TypeError, ValueError, KeyError):
                        pass
                entry = snap.get("entryPrice")
                opened = str(snap.get("entryDate") or "")
                # Trust the book file for shares/entry/dates. Do not call quotes.load_bars /
                # view_journal here — each market quote can block ~12s and made Journal →
                # Load paper book spin for a minute+ on slow networks.
                if shares > 0 and entry:
                    try:
                        price = float(entry)
                        day = opened
                        fee = float(journal.params.fee_bps) / 10000.0
                        start = float(cash) + shares * price * (1.0 + fee)
                        if start > 0:
                            journal.params = replace(journal.params, cash=start)
                        if day:
                            journal.close_orders.append((day, "buy", price))
                    except (TypeError, ValueError):
                        pass
                journal.working = []
                for item in working:
                    try:
                        ticket = make_ticket(item)
                    except ValueError:
                        continue
                    ticket["id"] = str(item.get("id"))
                    ticket["day"] = str(item.get("day") or "")
                    ticket["triggered"] = bool(item.get("triggered"))
                    journal.working.append(ticket)
                journal.fills = fills[-500:]
                journal.next_order_id = max(1, int(snap.get("nextId") or 1))
                try:
                    last_close = float(snap["last"]) if snap.get("last") is not None else None
                except (TypeError, ValueError):
                    last_close = None
                try:
                    entry_f = float(entry) if entry is not None else None
                except (TypeError, ValueError):
                    entry_f = None
                mark = last_close if last_close is not None else entry_f
                equity = float(cash) + (shares * float(mark) if shares > 0 and mark is not None else 0.0)
                view = {
                    "cash": cash,
                    "shares": shares,
                    "entry_price": entry_f if entry_f is not None else entry,
                    "entry_date": opened or None,
                    "last_close": last_close,
                    "equity": equity,
                    "start_cash": journal.params.cash,
                }
                shelf_shares = shares
                rows[str(symbol)] = {
                    "at": int(time.time()),
                    "summary": {
                        "symbol": str(symbol),
                        "shares": shelf_shares,
                        "entry": view.get("entry_price") or entry,
                        "opened": view.get("entry_date") or opened,
                        "last": view.get("last_close") if view.get("last_close") is not None else snap.get("last"),
                        "equity": view.get("equity"),
                        "cash": view.get("cash") if view.get("cash") is not None else cash,
                        "start": view.get("start_cash") or journal.params.cash,
                    },
                    "journal": journal_to_dict(journal),
                }
                # Persist each market as it lands so a stuck UI never wipes a partial Load.
                self._write_shelf(rows)
                if str(symbol) == self.journal.symbol:
                    self.journal = journal
                    save_journal(self.state_path, self.journal)
                    current_snap_view = view
                loaded += 1
            if loaded <= 0:
                raise ValueError("That paper book had no open trades or working orders.")
            # Never call view_journal / quotes here — that was the Journal "Working…" hang.
            day = desk_day()
            data = load_breaker(self.breaker_path)
            if current_snap_view is not None:
                payload_view = {
                    "symbol": self.journal.symbol,
                    "paper": True,
                    "mode": "paper",
                    "cash": current_snap_view.get("cash"),
                    "shares": current_snap_view.get("shares") or 0,
                    "entry_price": current_snap_view.get("entry_price"),
                    "entry_date": current_snap_view.get("entry_date"),
                    "last_close": current_snap_view.get("last_close"),
                    "equity": current_snap_view.get("equity"),
                    "start_cash": current_snap_view.get("start_cash"),
                    "working": [dict(item) for item in self.journal.working],
                    "fills": list(self.journal.fills),
                    "trades": [],
                    "signal": "HOLD LONG" if float(current_snap_view.get("shares") or 0) > 0 else "HOLD",
                    "cursor": self.journal.cursor,
                    "total_bars": self.journal.cursor,
                    "finished": False,
                }
            else:
                note = (rows.get(self.journal.symbol) or {}).get("summary") or {}
                payload_view = {
                    "symbol": self.journal.symbol,
                    "paper": True,
                    "mode": "paper",
                    "cash": note.get("cash") if note.get("cash") is not None else self.journal.params.cash,
                    "shares": float(note.get("shares") or 0),
                    "entry_price": note.get("entry"),
                    "entry_date": note.get("opened"),
                    "last_close": note.get("last"),
                    "equity": note.get("equity") if note.get("equity") is not None else self.journal.params.cash,
                    "start_cash": note.get("start") or self.journal.params.cash,
                    "working": [dict(item) for item in self.journal.working],
                    "fills": list(self.journal.fills),
                    "trades": [],
                    "signal": "HOLD",
                    "cursor": self.journal.cursor,
                    "total_bars": self.journal.cursor,
                    "finished": False,
                }
            payload_view["breaker"] = breaker_view(data, day)
            payload_view["ticket_fills"] = list(self.ticket_fills)
            payload_view["book"] = self.account_book(payload_view)
            payload_view["book_loaded"] = loaded
            return payload_view

    def account_book(self, view: dict, full: bool = False) -> dict:
        """Every market's paper account: open positions, working orders, and every fill."""
        positions: list[dict] = []
        working: list[dict] = []
        fills: list[dict] = list(reversed(self.journal.fills))
        total = 0.0
        markets = 0
        shares = float(view.get("shares") or 0)
        current_working = [dict(item, symbol=self.journal.symbol) for item in self.journal.working]
        if shares > 0 or self.journal.fills or current_working:
            markets += 1
            total += float(view.get("equity") or 0) - float(view.get("start_cash") or 0)
        working.extend(current_working)
        if shares > 0:
            entry = view.get("entry_price")
            last = view.get("last_close")
            positions.append(
                {
                    "symbol": self.journal.symbol,
                    "shares": shares,
                    "entry": entry,
                    "last": last,
                    "pnl": view.get("open_pnl"),
                    "current": True,
                    "opened": view.get("entry_date"),
                    "source": self._position_source(self.journal.fills),
                }
            )
        for symbol, row in self._read_shelf().items():
            if symbol == self.journal.symbol or not isinstance(row, dict):
                continue
            note = row.get("summary") or {}
            shelf_journal = row.get("journal") or {}
            fills.extend(item for item in reversed(shelf_journal.get("fills", [])) if isinstance(item, dict))
            shelf_working = [dict(item, symbol=symbol) for item in shelf_journal.get("working", []) if isinstance(item, dict)]
            working.extend(shelf_working)
            markets += 1
            try:
                total += float(note.get("equity") or 0) - float(note.get("start") or 0)
            except (TypeError, ValueError):
                pass
            if float(note.get("shares") or 0) > 0:
                last = note.get("last")
                entry = note.get("entry")
                positions.append(
                    {
                        "symbol": symbol,
                        "shares": note.get("shares"),
                        "entry": entry,
                        "last": last,
                        "pnl": (float(note["shares"]) * (float(last) - float(entry))) if last and entry else None,
                        "current": False,
                        "as_of": row.get("at"),
                        "opened": note.get("opened"),
                        "source": self._position_source(shelf_journal.get("fills", [])),
                    }
                )
        option_rows = self._option_journal_rows()
        positions.extend(option_rows["positions"])
        working.extend(option_rows["working"])
        fills.extend(option_rows["fills"])
        option_closed = option_rows.get("closed") or []
        if option_rows["positions"] or option_rows["working"] or option_rows["fills"] or option_closed:
            markets += 1
            for row in option_closed:
                try:
                    total += float(row.get("pnl") or 0)
                except (TypeError, ValueError):
                    pass
        fills.sort(key=lambda item: -int(item.get("at") or 0))
        rejections = list(self.ledger.load()["rejections"]) + list(option_rows.get("rejections") or [])
        rejections.sort(key=lambda item: -int(item.get("at") or 0))
        working.sort(key=lambda item: (str(item.get("symbol") or ""), str(item.get("id") or "")))
        return {
            "positions": positions,
            "working": working,
            "fills": fills if full else fills[:300],
            "rejections": rejections if full else rejections[:200],
            "option_closed": option_closed,
            "markets": markets,
            "total_pnl": total,
        }

    def _option_start_cash(self) -> float:
        try:
            view = view_journal(self.journal)
        except ValueError:
            view = {}
        try:
            equity = float(view.get("equity") or 0)
        except (TypeError, ValueError):
            equity = 0.0
        return equity if equity > 0 else float(self.journal.params.cash or 0)

    def _load_options(self) -> dict:
        from paper_trader import options_book

        book = options_book.load_book(self.options_path, self._option_start_cash())
        self._drop_cleared(book)
        try:
            raw = json.loads(self.options_path.read_text(encoding="utf-8")) if self.options_path.is_file() else {}
        except (OSError, json.JSONDecodeError):
            raw = {}
        raw_working = raw.get("working") if isinstance(raw, dict) else None
        if isinstance(raw_working, list) and len(raw_working) != len(book.get("working") or []):
            options_book.save_book(self.options_path, book)
        return book

    def _drop_cleared(self, book: dict) -> None:
        """A copy of the book read before Clear log must not bring cleared rows back."""
        from paper_trader import options_book

        if book.get("fires"):
            through = self.ledger.cleared_through()
            if through:
                options_book.drop_refusals(book, through)

    def _save_options(self, book: dict) -> None:
        from paper_trader import options_book

        self._drop_cleared(book)
        options_book.save_book(self.options_path, book)

    def refusal_rows(self) -> list[dict]:
        from paper_trader import options_book

        rows = list(self.ledger.load()["rejections"])
        rows += options_book.journal_rows({"fires": self._load_options().get("fires") or []})["rejections"]
        rows.sort(key=lambda item: -int(item.get("at") or 0))
        return rows[:200]

    def clear_refusals(self) -> int:
        from paper_trader import bot_guards, options_book

        path = self.options_path
        book = {}
        if path.is_file():
            for attempt in range(6):
                try:
                    book = json.loads(path.read_text(encoding="utf-8"))
                    break
                except (OSError, ValueError) as exc:
                    if attempt == 5:
                        raise ValueError(f"options_book.json could not be read ({exc}). Nothing was cleared.") from exc
                    time.sleep(0.1)
            if not isinstance(book, dict):
                raise ValueError("options_book.json is unreadable. Nothing was cleared.")
        fires = [r for r in book.get("fires") or [] if isinstance(r, dict)]
        book["fires"] = fires
        stamps = [int(options_book._num(r.get("at")) or 0) for r in fires if r.get("status") == "refused"]
        removed = options_book.drop_refusals(book)
        removed += self.ledger.clear_rejections(max(stamps, default=0))
        if stamps:
            options_book.save_book(path, book)
        bot_guards.clear_refusals(self.guard_dir)
        return removed

    def _option_journal_rows(self) -> dict:
        from paper_trader import options_book

        return options_book.journal_rows(self._load_options())

    def _option_spot(self, ticker: str) -> float | None:
        try:
            market = self.market(str(ticker or "").upper(), {})
            price = float((market or {}).get("price") or 0)
        except Exception:
            return None
        return price if price > 0 else None

    def _live_option_chain(self, ticker: str) -> dict:
        from paper_trader.schwab_client import option_chain

        try:
            return option_chain(str(ticker or "").upper())
        except ValueError as exc:
            return {"ok": False, "contracts": [], "spot": None, "detail": str(exc)}

    def _chain_for_finder(self, contracts: list, right: str, want_dte: int) -> list[dict]:
        want = str(right or "CALL").upper()
        rows = [row for row in contracts if isinstance(row, dict) and str(row.get("right") or "").upper() == want]
        expiries: dict[str, int | None] = {}
        for row in rows:
            expiration = str(row.get("expiration") or "")
            if not expiration:
                continue
            try:
                dte = int(row.get("dte")) if row.get("dte") is not None else None
            except (TypeError, ValueError):
                dte = None
            expiries.setdefault(expiration, dte)
        if not expiries:
            return []
        chosen = min(
            expiries.items(),
            key=lambda item: abs((item[1] if item[1] is not None else 999) - int(want_dte or 35)),
        )[0]
        mapped: list[dict] = []
        for row in rows:
            if str(row.get("expiration") or "") != chosen:
                continue
            mapped.append(
                {
                    "strike": row.get("strike"),
                    "type": row.get("right"),
                    "bid": row.get("bid") or 0,
                    "ask": row.get("ask") or 0,
                    "oi": int(row.get("open_interest") or 0),
                    "volume": int(row.get("volume") or 0),
                    "delta": row.get("delta"),
                    "theta": row.get("theta"),
                    "iv": row.get("iv"),
                    "expiration": row.get("expiration"),
                    "dte": row.get("dte"),
                }
            )
        return mapped

    def _record_option_fire(
        self,
        *,
        source: str,
        symbol: str,
        expiration: str = "",
        strike: float = 0,
        right: str = "",
        status: str,
        detail: str,
        price: float | None = None,
        side: str = "buy",
    ) -> None:
        from paper_trader import bot_guards, options_book

        code = bot_guards.refusal_code(detail) if status == "refused" else ""
        if code and not bot_guards.should_log(self.guard_dir, symbol, code):
            return
        book = self._load_options()
        row = options_book.record_fire(
            book,
            source=source,
            symbol=symbol,
            expiration=expiration,
            strike=strike,
            right=right,
            status=status,
            detail=detail,
            price=price,
            side=side,
        )
        if status == "refused":
            row["at"] = max(int(row["at"]), self.ledger.cleared_through() + 1)
        self._save_options(book)
        if status == "refused":
            self.ledger.audit_refusal(row["label"], row["side"], row["reason"], "options")

    def _option_contract(self, symbol: str, expiration: str, strike: float, right: str) -> dict | None:
        from paper_trader.options_book import find_contract
        from paper_trader.schwab_auth import connection_status
        from paper_trader.schwab_client import option_chain

        if not connection_status().get("connected"):
            return None
        try:
            chain = option_chain(symbol)
        except ValueError:
            return None
        if not chain.get("ok"):
            return None
        return find_contract(list(chain.get("contracts") or []), expiration, strike, right)

    def _flatten_options(self, reason: str) -> None:
        """Close paper option positions on kill when the Schwab bid is real. Never invent an exit."""
        from paper_trader import options_book

        book = self._load_options()
        book["working"] = []
        for pos in list(book.get("positions") or []):
            contract = self._option_contract(
                str(pos.get("symbol") or ""),
                str(pos.get("expiration") or ""),
                float(pos.get("strike") or 0),
                str(pos.get("right") or ""),
            )
            result = options_book.place_order(
                book,
                symbol=str(pos.get("symbol") or ""),
                expiration=str(pos.get("expiration") or ""),
                strike=float(pos.get("strike") or 0),
                right=str(pos.get("right") or ""),
                side="sell",
                contracts=int(pos.get("contracts") or 0),
                kind="market",
                limit=None,
                source="kill · " + reason,
                contract=contract,
                session_open=True,
            )
            if result.get("ok"):
                book = result["book"]
                if result.get("filled") and isinstance(result.get("fill"), dict):
                    self._learn_option_fill(result["fill"])
        self._save_options(book)

    def options_book_view(self) -> dict:
        from paper_trader import options_book
        from paper_trader.session_guard import options_window_open

        book = self._load_options()
        quotes = {}
        quote_rows = list(book.get("positions") or []) + list(book.get("working") or [])
        for row in list(book.get("structures") or []):
            for leg in row.get("legs") or []:
                quote_rows.append(
                    {
                        "symbol": row.get("symbol"),
                        "expiration": row.get("expiration"),
                        "strike": leg.get("strike"),
                        "right": leg.get("right"),
                    }
                )
        for row in list(book.get("working") or []):
            for leg in row.get("legs") or []:
                quote_rows.append(
                    {
                        "symbol": row.get("symbol"),
                        "expiration": row.get("expiration") or leg.get("expiration"),
                        "strike": leg.get("strike"),
                        "right": leg.get("right"),
                    }
                )
        for row in quote_rows:
            symbol = str(row.get("symbol") or "")
            expiration = str(row.get("expiration") or "")
            right = str(row.get("right") or "")
            try:
                strike = float(row.get("strike") or 0)
            except (TypeError, ValueError):
                continue
            if not symbol or not expiration or strike <= 0 or right not in {"CALL", "PUT"}:
                continue
            key = options_book.contract_key(symbol, expiration, strike, right)
            if key in quotes:
                continue
            contract = self._option_contract(symbol, expiration, strike, right)
            if contract:
                quotes[key] = contract
        if quotes:
            options_book.mark_positions(book, quotes)
            options_book.mark_structures(book, quotes)
            from paper_trader import bot_guards

            ready, held_back = [], []
            for row in book.get("working") or []:
                ok = options_window_open(str(row.get("symbol") or ""))
                if ok and bot_guards.opens_position(row):
                    source = str(row.get("source") or "")
                    # Waiting manual entries keep their old rule; the master switch and auto hours always apply.
                    if self.master_kill_on() or (bot_guards.is_auto_entry(source) and self.option_block(source)):
                        ok = False
                (ready if ok else held_back).append(row)
            if ready:
                book["working"] = ready
                worked = options_book.work_orders(book, quotes, session_open=True)
                book = worked["book"]
                book["working"] = list(book.get("working") or []) + held_back
                options_book.mark_positions(book, quotes)
                options_book.mark_structures(book, quotes)
                for fill in worked.get("fills_new") or []:
                    self._learn_option_fill(fill)
            self._save_options(book)
        return {
            "ok": True,
            "paper_only": True,
            "live_locked": True,
            "cash": book.get("cash"),
            "start_cash": book.get("start_cash"),
            "equity": options_book.book_equity(book),
            "positions": list(book.get("positions") or []) + list(book.get("structures") or []),
            "working": book.get("working") or [],
            "fills": list(reversed(book.get("fills") or [])),
            "products": list(options_book.OPTION_PRODUCTS),
        }

    def options_order(self, raw: dict) -> dict:
        from paper_trader import options_book
        from paper_trader.session_guard import options_window_open

        side = str(raw.get("side") or "").lower()
        source = str(raw.get("source") or "manual")
        symbol = str(raw.get("symbol") or "").upper().strip()
        structure = str(raw.get("structure") or "").upper().strip()
        if structure in {"PUT_CREDIT_SPREAD", "CALL_CREDIT_SPREAD", "CALL_BUTTERFLY", "LONG_CALL", "LONG_PUT"}:
            return self._options_structure_order(raw, structure, side, source, symbol)
        expiration = str(raw.get("expiration") or "")
        right = str(raw.get("right") or "CALL").upper()
        try:
            strike = float(raw.get("strike") or 0)
            contracts = int(raw.get("contracts") or 1)
        except (TypeError, ValueError) as exc:
            raise ValueError("Strike or contracts are unread.") from exc
        if side == "sell":
            held = False
            book_now = self._load_options()
            key = ""
            try:
                from paper_trader.options_book import contract_key

                key = contract_key(symbol, expiration, strike, right)
            except (TypeError, ValueError):
                key = ""
            for pos in book_now.get("positions") or []:
                if pos.get("key") == key and int(pos.get("contracts") or 0) >= contracts:
                    held = True
            if not held:
                self._record_option_fire(
                    source=source,
                    symbol=symbol,
                    expiration=expiration,
                    strike=strike,
                    right=right,
                    status="refused",
                    detail="Sell closes a long call or put you already hold. A naked short is off.",
                    side="sell",
                )
                raise ValueError("Sell closes a long call or put you already hold. A naked short is off.")
        elif side != "buy":
            raise ValueError("Side must be buy or sell.")
        gate = {"expiration": expiration, "strike": strike, "right": right}
        if side == "buy":
            self._gate_option(symbol, source, side, **gate)
        if side == "buy" and self._strict() and expiration and expiration[:10] <= execution_guard.ny_day():
            detail = "0-DTE and expired option entries are blocked."
            self._record_option_fire(source=source, symbol=symbol, expiration=expiration, strike=strike,
                                     right=right, status="refused", detail=detail)
            raise ValueError(detail)
        kind = str(raw.get("kind") or "market").lower()
        limit = raw.get("limit")
        contract = self._option_contract(symbol, expiration, strike, right)
        if side == "buy":
            self._gate_option(symbol, source, side, **gate)
        book = self._load_options()
        result = options_book.place_order(
            book,
            symbol=symbol,
            expiration=expiration,
            strike=strike,
            right=right,
            side=side,
            contracts=contracts,
            kind=kind,
            limit=float(limit) if limit not in (None, "") else None,
            source=source,
            contract=contract,
            session_open=options_window_open(symbol),
            stop=raw.get("stop"),
            tp1=raw.get("tp1"),
        )
        ask = None
        if isinstance(contract, dict):
            try:
                ask = float(contract.get("ask"))
            except (TypeError, ValueError):
                ask = None
        if not result.get("ok"):
            detail = str(result.get("detail") or "Option order refused.")
            self._record_option_fire(
                source=source,
                symbol=symbol,
                expiration=expiration,
                strike=strike,
                right=right,
                status="refused",
                detail=detail,
                price=ask if ask and ask > 0 else None,
            )
            raise ValueError(detail)
        saved = result["book"]
        self._save_options(saved)
        self._record_option_fire(
            source=source,
            symbol=symbol,
            expiration=expiration,
            strike=strike,
            right=right,
            status="filled" if result.get("filled") else "working",
            detail=str(result.get("detail") or ""),
            price=float(result["fill"]["price"]) if result.get("filled") and result.get("fill") else (ask if ask and ask > 0 else None),
        )
        if result.get("filled") and isinstance(result.get("fill"), dict):
            self._learn_option_fill(result["fill"])
        view = self.options_book_view()
        view["detail"] = result.get("detail")
        view["filled"] = bool(result.get("filled"))
        return view

    def options_structure(self, symbol: str, structure: str) -> dict:
        from paper_trader.options_engine import pick_structure
        from paper_trader.schwab_auth import connection_status
        from paper_trader.schwab_client import option_chain

        symbol = str(symbol or "").upper().strip()
        if not connection_status().get("connected"):
            return {"ok": False, "symbol": symbol, "structure": structure, "reason": "Schwab option chain is unread. Connect Schwab first."}
        try:
            chain = option_chain(symbol)
        except ValueError as exc:
            return {"ok": False, "symbol": symbol, "structure": structure, "reason": str(exc)}
        if not chain.get("ok") or not chain.get("spot"):
            return {"ok": False, "symbol": symbol, "structure": structure, "reason": chain.get("detail") or "Schwab option chain is unread."}
        from paper_trader.options_engine import rank_structures

        contracts = list(chain.get("contracts") or [])
        picked = pick_structure(contracts, structure=structure, spot=float(chain["spot"]))
        picked["symbol"] = symbol
        picked["spot"] = chain.get("spot")
        for row in rank_structures(contracts, spot=float(chain["spot"])):
            if row.get("structure") == picked.get("structure"):
                picked["rank"] = row.get("rank")
        return picked

    def _options_structure_order(self, raw: dict, structure: str, side: str, source: str, symbol: str) -> dict:
        from paper_trader import options_book
        from paper_trader.session_guard import options_window_open

        if structure == "CALL_BUTTERFLY" and side != "buy":
            self._record_option_fire(
                source=source,
                symbol=symbol,
                status="refused",
                detail="Butterflies are buy only. Selling a butterfly is off.",
                side="sell",
            )
            raise ValueError("Butterflies are buy only. Selling a butterfly is off.")
        closing = structure.endswith("CREDIT_SPREAD") and side == "buy"
        if not closing:
            self._gate_option(symbol, source, side)
        if structure in {"LONG_CALL", "LONG_PUT"}:
            picked = self.options_structure(symbol, structure)
            if not picked.get("ok"):
                detail = str(picked.get("reason") or "Schwab option chain is unread.")
                self._record_option_fire(source=source, symbol=symbol, status="refused", detail=detail, side=side)
                raise ValueError(detail)
            leg = (picked.get("legs") or [{}])[0]
            raw = dict(raw)
            raw["expiration"] = picked.get("expiration")
            raw["strike"] = leg.get("strike") or picked.get("strike")
            raw["right"] = "PUT" if structure == "LONG_PUT" else "CALL"
            raw["structure"] = ""
            return self.options_order(raw)
        picked = self.options_structure(symbol, structure)
        if not picked.get("ok"):
            detail = str(picked.get("reason") or "Schwab option chain is unread.")
            self._record_option_fire(source=source, symbol=symbol, status="refused", detail=detail, side=side or "buy")
            raise ValueError(detail)
        if side == "buy" and structure.endswith("CREDIT_SPREAD"):
            book = self._load_options()
            held = next((row for row in book.get("structures") or [] if row.get("symbol") == symbol and row.get("structure") == structure), None)
            if held is None:
                detail = "Buy closes a credit spread you already hold. Open a credit spread with Sell."
                self._record_option_fire(source=source, symbol=symbol, status="refused", detail=detail, side="buy")
                raise ValueError(detail)
            picked = {
                "expiration": held.get("expiration"),
                "legs": held.get("legs") or [],
                "strike": held.get("strike"),
            }
        quotes = {}
        expiration = str(picked.get("expiration") or "")
        for leg in picked.get("legs") or []:
            right = str(leg.get("right") or "")
            strike = float(leg.get("strike") or 0)
            key = options_book.contract_key(symbol, expiration, strike, right)
            contract = self._option_contract(symbol, expiration, strike, right)
            if contract:
                quotes[key] = contract
        if not closing:
            self._gate_option(symbol, source, side)
        book = self._load_options()
        result = options_book.place_structure(
            book,
            structure=structure,
            symbol=symbol,
            expiration=expiration,
            legs=list(picked.get("legs") or []),
            side=side,
            contracts=int(raw.get("contracts") or 1),
            source=source,
            quotes=quotes,
            session_open=options_window_open(symbol),
        )
        if not result.get("ok"):
            detail = str(result.get("detail") or "Option order refused.")
            self._record_option_fire(
                source=source,
                symbol=symbol,
                expiration=expiration,
                strike=float(picked.get("strike") or 0),
                right=structure,
                status="refused",
                detail=detail,
                side=side,
            )
            raise ValueError(detail)
        self._save_options(result["book"])
        self._record_option_fire(
            source=source,
            symbol=symbol,
            expiration=expiration,
            strike=float(picked.get("strike") or 0),
            right=structure,
            status="filled" if result.get("filled") else "working",
            detail=str(result.get("detail") or ""),
            price=float(result["fill"]["price"]) if result.get("filled") and result.get("fill") else None,
            side=side,
        )
        if result.get("filled") and isinstance(result.get("fill"), dict):
            self._learn_option_fill(result["fill"])
        view = self.options_book_view()
        view["detail"] = result.get("detail")
        view["filled"] = bool(result.get("filled"))
        view["pick"] = picked
        return view

    def _learn_option_fill(self, fill: dict) -> None:
        """Teach the learn book from one real paper option fill. A refused fire is not a trade."""
        symbol = str(fill.get("symbol") or "").upper()
        side = str(fill.get("side") or "").lower()
        try:
            price = float(fill.get("price") or 0)
        except (TypeError, ValueError):
            return
        if not symbol or side not in {"buy", "sell"} or price <= 0:
            return
        try:
            pnl = float(fill.get("pnl") or 0)
        except (TypeError, ValueError):
            pnl = 0.0
        try:
            remember_focus(self.watch_path, symbol)
            record_fill_lesson(
                self.learn_path,
                symbol,
                side,
                price,
                reason=str(fill.get("reason") or "option fill"),
                pnl=pnl,
            )
        except (OSError, ValueError):
            return

    def fill_learn_hold(self, symbol: str) -> str:
        """After closed paper losses, Auto waits for a closed-bar buy setup. Manual buys stay open."""
        from paper_trader.learn import book_view

        timing = book_view(self.learn_path, expect=False).get("timing") or {}
        if not timing.get("hold_auto"):
            return ""
        text = str(symbol or "").upper().strip()
        try:
            bars = quotes.load_bars(text, refresh=False)
        except ValueError:
            return "Fill learn waits for a closed-bar buy setup. Bars are unread."
        if str(score_row(bars, text).get("setup") or "") == "buy":
            return ""
        return "Fill learn: closed paper trades lost more than they won. Auto buy waits for a closed-bar buy setup."

    def options_cancel(self, raw: dict) -> dict:
        from paper_trader import options_book

        try:
            order_id = int(raw.get("id") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError("Option order id is unread.") from exc
        book = self._load_options()
        result = options_book.cancel_working(book, order_id)
        if not result.get("ok"):
            raise ValueError(str(result.get("detail") or "Cancel refused."))
        self._save_options(result["book"])
        view = self.options_book_view()
        view["detail"] = result.get("detail")
        return view

    def option_watchlist(self) -> list[str]:
        """Default option names, strongest first once a monthly update has ranked them."""
        from paper_trader import bot_guards
        from paper_trader.options_book import OPTION_PRODUCTS

        report = bot_guards.load_state(self.guard_dir).get("monthly_report") or {}
        ranked = [s for s in report.get("option_watchlist") or [] if s in OPTION_PRODUCTS]
        return list(dict.fromkeys(ranked + list(OPTION_PRODUCTS)))

    def options_auto(self, raw: dict) -> dict:
        """One Auto pass: close paper options at a real stop or target, then open the best ranked structure."""
        from paper_trader.options_engine import choose_style, rank_structures, select_best
        from paper_trader.schwab_auth import connection_status
        from paper_trader.schwab_client import option_chain

        if not raw.get("buy") and not raw.get("sell"):
            view = self.options_book_view()
            view["detail"] = "Options Auto buy and Options Auto sell are off."
            return view
        symbols = [str(item).upper().strip() for item in (raw.get("symbols") or []) if str(item).strip()]
        blocked = ""
        if not symbols:
            symbols = self.option_watchlist()
        if raw.get("buy"):
            blocked = self.option_block("auto buy")
            if blocked:
                for symbol in symbols[:32]:
                    self._record_option_fire(source="auto buy", symbol=symbol, status="refused", detail=blocked)
                if not raw.get("sell"):
                    view = self.options_book_view()
                    view.update({"detail": blocked, "notes": [blocked], "halted": True})
                    return view
                raw = dict(raw, buy=False)
        if not symbols:
            from paper_trader.options_book import OPTION_PRODUCTS

            symbols = list(OPTION_PRODUCTS)
        right = str(raw.get("right") or "CALL").upper()
        style = choose_style(str(raw.get("style") or "AUTO"))
        notes: list[str] = [blocked] if blocked else []
        if raw.get("sell"):
            self.options_book_view()
            book = self._load_options()
            for pos in list(book.get("positions") or []):
                contract = self._option_contract(
                    str(pos.get("symbol") or ""),
                    str(pos.get("expiration") or ""),
                    float(pos.get("strike") or 0),
                    str(pos.get("right") or ""),
                )
                bid = None
                try:
                    bid = float(contract.get("bid")) if isinstance(contract, dict) and contract.get("bid") is not None else None
                except (TypeError, ValueError):
                    bid = None
                stop = pos.get("stop")
                tp1 = pos.get("tp1")
                hit = ""
                if bid is not None and bid > 0 and stop is not None and bid <= float(stop):
                    hit = "stop"
                elif bid is not None and bid > 0 and tp1 is not None and bid >= float(tp1):
                    hit = "tp1"
                if not hit:
                    if bid is None or bid <= 0:
                        notes.append(str(pos.get("symbol") or "") + ": Schwab bid unread. Auto sell stayed off that contract.")
                    continue
                try:
                    sold = self.options_order(
                        {
                            "symbol": pos.get("symbol"),
                            "expiration": pos.get("expiration"),
                            "strike": pos.get("strike"),
                            "right": pos.get("right"),
                            "side": "sell",
                            "contracts": pos.get("contracts") or 1,
                            "kind": "market",
                            "source": "auto sell · " + hit,
                            "confirmed": True,
                        }
                    )
                    notes.append(str(sold.get("detail") or "auto sell"))
                except ValueError as exc:
                    notes.append(str(exc))
            book = self._load_options()
            for held_spread in list(book.get("structures") or []):
                name = str(held_spread.get("structure") or "")
                if name == "CALL_BUTTERFLY":
                    notes.append(str(held_spread.get("symbol") or "") + ": butterfly stays buy only. Auto sell skipped it.")
                    continue
                if not name.endswith("CREDIT_SPREAD"):
                    continue
                credit = abs(float(held_spread.get("entry_cash") or 0))
                pnl = held_spread.get("pnl")
                if pnl is None or credit <= 0:
                    notes.append(str(held_spread.get("symbol") or "") + ": spread mark unread. Auto close stayed off.")
                    continue
                if float(pnl) < 0.5 * credit:
                    continue
                try:
                    closed = self.options_order(
                        {
                            "symbol": held_spread.get("symbol"),
                            "structure": name,
                            "side": "buy",
                            "contracts": held_spread.get("contracts") or 1,
                            "kind": "market",
                            "source": "auto sell · half credit",
                            "confirmed": True,
                        }
                    )
                    notes.append(str(closed.get("detail") or "auto close"))
                except ValueError as exc:
                    notes.append(str(exc))
        if raw.get("buy"):
            view_now = self.options_book_view()
            held = {str(row.get("symbol") or "") for row in (view_now.get("positions") or [])}
            for row in view_now.get("working") or []:
                held.add(str(row.get("underlying") or ""))
                held.add(str(row.get("symbol") or ""))
            if not connection_status().get("connected"):
                notes.append("Schwab option chain is unread. Connect Schwab first.")
                self._record_option_fire(
                    source="auto buy",
                    symbol="OPTIONS",
                    status="refused",
                    detail="Schwab option chain is unread. Connect Schwab first.",
                )
            else:
                equity = float(self.options_book_view().get("equity") or 0)
                for symbol in symbols[:32]:
                    if symbol in held:
                        continue
                    stopped = self.option_block("auto buy")
                    if stopped:
                        self._record_option_fire(source="auto buy", symbol=symbol, status="refused", detail=stopped)
                        notes.append(stopped)
                        break
                    key = execution_guard.idem_key("PAPER", symbol, "open", "option-auto", desk_day())
                    if self.ledger.seen(key):
                        notes.append(f"{symbol}: Options Auto already opened this name today.")
                        continue
                    held_back = self.fill_learn_hold(symbol)
                    if held_back:
                        notes.append(f"{symbol}: {held_back}")
                        self._record_option_fire(
                            source="auto buy",
                            symbol=symbol,
                            status="refused",
                            detail=held_back,
                        )
                        continue
                    try:
                        chain = option_chain(symbol)
                    except ValueError as exc:
                        notes.append(f"{symbol}: {exc}")
                        self._record_option_fire(
                            source="auto buy",
                            symbol=symbol,
                            status="refused",
                            detail=str(exc),
                        )
                        continue
                    if not chain.get("ok") or not chain.get("spot"):
                        notes.append(f"{symbol}: Schwab option chain is unread.")
                        self._record_option_fire(
                            source="auto buy",
                            symbol=symbol,
                            status="refused",
                            detail="Schwab option chain is unread.",
                        )
                        continue
                    if self._strict():
                        today = execution_guard.ny_day()
                        chain = dict(chain, contracts=[c for c in chain.get("contracts") or []
                                                       if str(c.get("expiration") or "")[:10] > today])
                    ranked = rank_structures(list(chain.get("contracts") or []), spot=float(chain["spot"]))
                    pick = ranked[0] if ranked else None
                    if not pick:
                        pick = select_best(
                            list(chain.get("contracts") or []),
                            style=style if style != "SPREADS" else "SWING",
                            spot=float(chain["spot"]),
                            right=right,
                            equity=equity,
                        )
                    structure = str((pick or {}).get("structure") or "")
                    if not pick or not pick.get("ok") or structure not in {
                        "CALL",
                        "PUT",
                        "LONG_CALL",
                        "LONG_PUT",
                        "PUT_CREDIT_SPREAD",
                        "CALL_CREDIT_SPREAD",
                        "CALL_BUTTERFLY",
                    }:
                        reason = str((pick or {}).get("reason") or "no ranked structure")
                        notes.append(f"{symbol}: {reason}")
                        self._record_option_fire(
                            source="auto buy",
                            symbol=symbol,
                            status="refused",
                            detail=reason,
                        )
                        continue
                    open_side = "sell" if structure.endswith("CREDIT_SPREAD") else "buy"
                    try:
                        order = {
                            "symbol": symbol,
                            "side": open_side,
                            "contracts": 1,
                            "kind": "market",
                            "source": "auto buy · rank " + str(pick.get("rank") or 1),
                            "confirmed": True,
                        }
                        if structure in {"PUT_CREDIT_SPREAD", "CALL_CREDIT_SPREAD", "CALL_BUTTERFLY", "LONG_CALL", "LONG_PUT"}:
                            order["structure"] = structure
                        else:
                            order["expiration"] = pick.get("expiration")
                            order["strike"] = pick.get("strike")
                            order["right"] = structure
                            order["stop"] = pick.get("stop")
                            order["tp1"] = pick.get("tp1")
                        if self.ledger.claim(key):
                            continue
                        try:
                            bought = self.options_order(order)
                        except Exception:
                            self.ledger.mark(key, "REJECTED")
                            raise
                        self.ledger.mark(key, "FILLED" if bought.get("filled") else "WORKING")
                        # Store stop and TP1 from the same scan on the new position.
                        book = self._load_options()
                        for pos in book.get("positions") or []:
                            if pos.get("symbol") == symbol and pos.get("stop") is None:
                                pos["stop"] = pick.get("stop")
                                pos["tp1"] = pick.get("tp1")
                        self._save_options(book)
                        notes.append(str(bought.get("detail") or "auto buy"))
                        held.add(symbol)
                    except ValueError as exc:
                        notes.append(f"{symbol}: {exc}")
        view = self.options_book_view()
        view["detail"] = " · ".join(notes) if notes else "Options Auto found no paper fill this pass."
        view["notes"] = notes
        return view

    def command_snapshot(self) -> dict:
        from paper_trader.schwab_auth import connection_status, live_armed
        from paper_trader.schwab_client import maybe_token_alert, token_countdown

        session = session_guard.session_state()
        countdown = token_countdown()
        maybe_token_alert(countdown)
        view = view_journal(self.journal)
        equity = float(view.get("equity") or 0)
        start = float(self.breaker().get("start_equity") or 0) or equity
        daily = ((start - equity) / start) if start > 0 and equity < start else 0.0
        status = connection_status()
        latency = None
        try:
            from paper_trader.schwab_client import quote

            if status.get("connected"):
                latency = quote("SPY").get("latency_ms")
        except Exception:
            latency = None
        return {
            "session": session,
            "token": countdown,
            "latency_ms": latency,
            "equity": equity,
            "daily_pnl": equity - start if start else 0.0,
            "drawdown_pct": daily,
            "live": bool(live_armed()),
            "paper_default": not bool(live_armed()),
            "connected": bool(status.get("connected")),
            "mode": "LIVE SCHWAB" if live_armed() else "SHADOW PAPER",
            "after_hours": self.after_hours_state(),
        }

    def options_scan(self, symbols: list[str], style: str, right: str = "CALL") -> dict:
        from paper_trader.options_engine import choose_style, select_best
        from paper_trader.schwab_auth import connection_status
        from paper_trader.schwab_client import option_chain

        connected = bool(connection_status().get("connected"))
        rows = []
        for symbol in symbols:
            text = str(symbol or "").upper().strip()
            if not text:
                continue
            if not connected:
                rows.append({"symbol": text, "ok": False, "reason": "Schwab option chain is unread. Connect Schwab first."})
                continue
            try:
                chain = option_chain(text)
            except ValueError as exc:
                rows.append({"symbol": text, "ok": False, "reason": str(exc)})
                continue
            if not chain.get("ok") or not chain.get("spot"):
                rows.append({"symbol": text, "ok": False, "reason": chain.get("detail") or "Schwab option chain is unread."})
                continue
            picked_style = choose_style(style)
            pick = select_best(
                list(chain.get("contracts") or []),
                style=picked_style,
                spot=float(chain["spot"]),
                right=right,
                equity=float(view_journal(self.journal).get("equity") or 0),
            )
            pick["symbol"] = text
            pick["spot"] = chain.get("spot")
            pick["latency_ms"] = chain.get("latency_ms")
            rows.append(pick)
        return {"rows": rows, "style": style, "paper_default": True, "connected": connected}

    def risk_snapshot(self, view: dict | None = None) -> dict:
        payload = view or view_journal(self.journal)
        equity = float(payload.get("equity") or 0)
        breaker = self.breaker()
        day_start = float(breaker.get("start_equity") or 0) or equity
        week_start = risk_manager.week_start_equity(self.week_path, equity, desk_day())
        bars = quotes.load_bars(self.journal.symbol)
        price = float(bars[-1].close) if bars else 0.0
        after_row = None
        if self._after_hours_active():
            after_row = quotes.after_hours_quote(self.journal.symbol, refresh=False)
            if after_row.get("ok"):
                price = float(after_row["price"])
        shares = float(payload.get("shares") or 0)
        exposure = (shares * price / equity) if equity > 0 and shares > 0 and price > 0 else 0.0
        check = risk_manager.check_entry(
            {
                "equity": equity,
                "day_start_equity": day_start,
                "week_start_equity": week_start,
                "price": price,
                "bars": bars,
                "trades": self._risk_trades(payload),
                "open_positions": 1 if shares > 0 else 0,
                "portfolio_exposure_pct": exposure,
                "symbol_allocation_pct": exposure,
                "live": False,
                "day": desk_day(),
                "kill_path": self.kill_path,
            }
        )
        check["resting_reasons"] = list(check.get("reasons") or [])
        check["whole_units"] = self.whole_units_on()
        check["futures"] = session_guard.future_symbol(self.journal.symbol)
        stale = self._quote_block(False)
        if after_row is not None:
            stale = "" if after_row.get("ok") else str(after_row.get("detail") or "After-hours quote is unread. No price was invented.")
        if stale:
            check["ok"] = False
            check["reasons"] = [stale] + list(check.get("reasons") or [])
        session_reason = session_guard.paper_order_block(self.journal.symbol, "market", after_hours=self.after_hours)
        if session_reason:
            check["ok"] = False
            check["reasons"] = [session_reason] + list(check.get("reasons") or [])
        check["session"] = session_guard.session_state()
        check["week_start_equity"] = week_start
        check["day_start_equity"] = day_start
        check["quants_loss_pct"] = risk_manager.load_loss_pct(self.loss_path)
        check["quote_block"] = stale
        is_open, _price, closed_note = self._fill_window()
        if stale and is_open:
            check["resting_reasons"] = [stale] + check["resting_reasons"]
        check["resting_note"] = closed_note
        return check

    def _refuse_buy(self, bars: list, resting: bool = False, queued: bool = False, quiet: bool = False) -> None:
        view = view_journal(self.journal)
        check = self.risk_snapshot(view)
        if bars:
            equity = float(view.get("equity") or 0)
            day_start = float(self.breaker().get("start_equity") or 0) or equity
            check = risk_manager.check_entry(
                {
                    "equity": equity,
                    "day_start_equity": day_start,
                    "week_start_equity": risk_manager.week_start_equity(self.week_path, equity, desk_day()),
                    "price": self._paper_last(bars) if self._after_hours_active() and not queued else float(bars[-1].close),
                    "bars": bars,
                    "trades": self._risk_trades(view),
                    "open_positions": 1 if float(view.get("shares") or 0) > 0 else 0,
                    "live": False,
                    "day": desk_day(),
                    "kill_path": self.kill_path,
                }
            )
            stale = "" if queued else self._quote_block(not quiet)
            if self._after_hours_active() and not queued:
                row = quotes.after_hours_quote(self.journal.symbol, refresh=True)
                stale = "" if row.get("ok") else str(row.get("detail") or "After-hours quote is unread. No price was invented.")
                if row.get("ok"):
                    check["price"] = float(row["price"])
            if stale:
                check["ok"] = False
                check["reasons"] = [stale] + list(check.get("reasons") or [])
        loss_pct = risk_manager.load_loss_pct(self.loss_path)
        start = float(self.breaker().get("start_equity") or 0)
        equity_now = float(view.get("equity") or 0)
        if start > 0 and equity_now <= start * (1.0 - loss_pct / 100.0):
            check["ok"] = False
            check["reasons"] = [
                f"Quants daily loss stop is {loss_pct:.1f}%. New buys stay stopped."
            ] + list(check.get("reasons") or [])
        session_reason = "" if resting else session_guard.paper_order_block(self.journal.symbol, "market", after_hours=self.after_hours)
        if session_reason:
            check["ok"] = False
            check["reasons"] = [session_reason] + list(check.get("reasons") or [])
        if not check["ok"]:
            if quiet:
                raise ValueError(check["reasons"][0])
            alert_dispatcher.enqueue(
                "risk",
                {"title": "Paper buy refused", "text": check["reasons"][0], "tone": "risk"},
            )
            raise ValueError(check["reasons"][0])

    def _live_quantity(self, side: str, bars: list, price: float) -> int:
        from paper_trader.schwab_orders import position_quantity
        from paper_trader.sizing import size_buy

        symbol = self.journal.symbol
        if side == "sell":
            held = position_quantity(symbol)
            qty = int(held)
            if qty < 1:
                raise ValueError("Schwab shows no whole shares to sell. Live sell was not sent.")
            return qty
        view = view_journal(self.journal)
        equity = float(view.get("equity") or view.get("cash") or 0)
        sized = size_buy(equity, price, atr=risk_manager.atr14(bars), symbol=symbol)
        qty = int(float(sized.get("shares") or 0))
        if price > 0:
            qty = min(qty, execution_guard.whole_units(execution_guard.number("MAX_SINGLE_TRADE_USD") / price))
        if qty < 1:
            raise ValueError("Live size is under 1 share after the risk cap. Nothing was sent.")
        return qty

    def _live_ticket(self, ticket: dict, bars: list, raw: dict) -> dict:
        execution_guard.require_live_mode()
        side = str(ticket["side"])
        kind = str(ticket.get("kind") or "market")
        if market_calendar.market_for(self.journal.symbol) != "US_EQUITY":
            raise ValueError(f"{self.journal.symbol} stays paper. Turn Live Trading off to paper trade it.")
        self._session_block(kind, live=True)
        if side == "buy":
            self._refuse_buy(bars)
        price = float(bars[-1].close)
        limit = float(ticket.get("limit") or 0)
        qty = self._live_quantity(side, bars, max(price, limit, float(ticket.get("stop") or 0)))
        book = self._schwab_book()
        if kind == "market":
            peg = None
            if book:
                peg = shadow_exec.adaptive_limit(book.get("bid"), book.get("ask"), side)
            if peg is None:
                raise ValueError("Bid and ask are unread. The live order was not sent as a market order.")
            kind = "limit"
            limit = peg
        if side == "buy":
            self._live_buying_power(qty, limit or price)
        client_id = str(raw.get("client_order_id") or "").strip()
        if client_id:
            known = order_lifecycle.lookup(client_id, self.order_path)
            if known:
                payload = self._guard(view_journal(self.journal))
                payload["duplicate"] = True
                payload["client_order_id"] = client_id
                payload["order_state"] = known.get("state")
                return payload
        source = str(raw.get("source") or "")
        order = self._send_live(
            {"symbol": self.journal.symbol, "asset": "equity", "side": side, "qty": qty, "kind": kind,
             "limit": limit, "stop": float(ticket.get("stop") or 0), "tif": ticket.get("tif") or "DAY"},
            raw.get("confirmed") is True,
            source if source in desk_exec.AUTO_SOURCES else "",
        )
        if client_id:
            order_lifecycle.remember(
                client_id,
                {
                    "order_id": order.get("order_id") or "",
                    "symbol": self.journal.symbol,
                    "side": side,
                    "state": "SUBMITTED",
                },
                self.order_path,
            )
        payload = self._guard(view_journal(self.journal))
        payload["live_order"] = order
        payload["last_action"] = side
        payload["note"] = order["note"]
        return payload

    def _live_buying_power(self, quantity: int, price: float) -> None:
        from paper_trader.schwab_client import account_snapshot

        snap = account_snapshot()
        power = snap.get("buying_power")
        cash = snap.get("cash")
        need = float(quantity) * float(price)
        if power is None and cash is None:
            raise ValueError("Schwab buying power is unread. The live buy was not sent.")
        available = power if power is not None else cash
        if str(snap.get("account_type") or "").upper() == "CASH" and cash is not None:
            available = cash if available is None else min(float(available), float(cash))
        if available is None or float(available) < need:
            raise ValueError("Schwab buying power is below this order. The live buy was not sent.")

    def _live_trade(self, bars: list, source: str = "") -> dict:
        from paper_trader.schwab_orders import position_quantity

        held = position_quantity(self.journal.symbol) >= 1
        side = "sell" if held else "buy"
        ticket = {"side": side, "kind": "market", "limit": 0, "stop": 0}
        return self._live_ticket(ticket, bars, {"confirmed": True, "source": source})

    def breaker(self) -> dict:
        return breaker_view(load_breaker(self.breaker_path), desk_day())

    def halt(self, reason: str = "") -> dict:
        with self.lock:
            return self._halt_locked(reason or "Sell all pressed")

    def _halt_locked(self, reason: str) -> dict:
        day = desk_day()
        regime = str(desk_exec.ai_hook("on_halt", self, default="") or "UNREAD")
        # Lock buys first, so a missing quote can never keep the kill switch off.
        data = load_breaker(self.breaker_path)
        data.update({"day": day, "reason": reason, "at": int(time.time()), "hmm_regime": regime})
        save_breaker(self.breaker_path, data)
        risk_manager.set_kill(True, reason, path=self.kill_path, day=day)
        try:
            from paper_trader.schwab_auth import set_live_trading

            set_live_trading(False, confirmed=True)
        except Exception:
            pass
        self.journal.working = []
        save_journal(self.state_path, self.journal)
        rows = self._read_shelf()
        cleared = False
        for row in rows.values():
            if isinstance(row, dict) and isinstance(row.get("journal"), dict) and row["journal"].get("working"):
                row["journal"]["working"] = []
                cleared = True
        if cleared:
            self._write_shelf(rows)
        held = False
        last = 0.0
        problem = ""
        try:
            try:
                bars = quotes.load_bars(self.journal.symbol, refresh=True)
            except ValueError:
                bars = quotes.load_bars(self.journal.symbol)
            view = view_journal(self.journal)
            held = view["shares"] > 0
            last = float(bars[-1].close)
            if self._after_hours_active():
                try:
                    last = self._paper_last(bars)
                except ValueError:
                    pass
            if held:
                self.journal.close_orders.append((bars[-1].date, "sell", fill_price(last, "sell")))
                self._log_fill("sell", last, fill_price(last, "sell"), float(view["shares"]), "sell all")
            if bars[-1].date not in self.journal.halt_days:
                self.journal.halt_days.append(bars[-1].date)
            brackets.clear(self.journal.symbol, self.bracket_path)
            save_journal(self.state_path, self.journal)
        except ValueError as exc:
            held = False
            problem = f"Kill switch is on. The open position was not sold: {exc}"
            self._refuse("sell", problem, "kill switch")
        try:
            from paper_trader.schwab_auth import connection_status
            from paper_trader.schwab_client import cancel_working_orders

            if connection_status().get("connected"):
                cancel_working_orders()
        except Exception:
            pass
        try:
            payload = view_journal(self.journal)
        except ValueError:
            cash = self.journal.params.cash
            payload = {"symbol": self.journal.symbol, "paper": True, "mode": "paper", "cash": cash, "shares": 0,
                       "equity": cash, "start_cash": cash, "working": [], "trades": [], "signal": "HOLD",
                       "cursor": self.journal.cursor, "total_bars": self.journal.cursor, "finished": False,
                       "params": self.journal.params.to_dict(), "equity_curve": [], "markers": []}
        payload["last_action"] = "sell" if held else ""
        if problem:
            payload["note"] = problem
        if held:
            payload["fill"] = fill_note("sell", last, fill_price(last, "sell"), self.journal.params.fee_bps)
        payload["breaker"] = breaker_view(data, day)
        payload["ticket_fills"] = list(self.ticket_fills)
        try:
            self._flatten_options(reason)
        except Exception as exc:
            self._refuse("sell", f"Option flatten failed: {exc}", "kill switch", "OPTIONS")
        payload["book"] = self.account_book(payload)
        alert_dispatcher.enqueue("risk", {"title": "Kill switch", "text": reason, "tone": "risk"})
        return payload

    def _guard(self, payload: dict, fresh_start: bool = False) -> dict:
        """Hold the breaker for the Denver day and trip it on a 5% daily paper drop."""
        day = desk_day()
        data = load_breaker(self.breaker_path)
        state = breaker_view(data, day)
        if state["tripped"]:
            last = payload.get("last_date")
            if last and last not in self.journal.halt_days:
                self.journal.halt_days.append(str(last))
                save_journal(self.state_path, self.journal)
                payload = view_journal(self.journal)
        equity = float(payload.get("equity") or 0)
        start = state["start_equity"]
        if fresh_start or not start > 0:
            if equity > 0:
                data.update({"start_day": day, "start_equity": equity})
                save_breaker(self.breaker_path, data)
        loss_pct = risk_manager.load_loss_pct(self.loss_path)
        trip = min(BREAKER_DROP, loss_pct / 100.0)
        if not fresh_start and start > 0 and not state["tripped"] and equity <= start * (1 - trip):
            fell = (1 - equity / start) * 100
            return self._halt_locked(f"Paper equity fell {fell:.1f}% today")
        payload["breaker"] = breaker_view(data, day)
        payload["ticket_fills"] = list(self.ticket_fills)
        payload["book"] = self.account_book(payload)
        return payload

    def checks(self) -> dict:
        view: dict = {"paper": True, "mode": "paper"}
        quote_detail = "Waiting on the quote"
        quote_ok = False
        try:
            with self.lock:
                view = view_journal(self.journal)
        except ValueError as exc:
            quote_detail = str(exc)
        else:
            try:
                quote_detail = quotes.ping()
                quote_ok = True
            except ValueError as exc:
                quote_detail = str(exc)
        listed = catalog_size()
        items: list[dict[str, str | bool]] = [
            {"name": "This computer", "ok": True, "detail": "127.0.0.1"},
            {"name": "Paper", "ok": view.get("paper") is True and view.get("mode") == "paper", "detail": "On"},
            {"name": "Auto", "ok": True, "detail": "Ready"},
            {"name": "Trade", "ok": quote_ok and view.get("paper") is True, "detail": "Ready" if quote_ok else "Waiting on the quote"},
            {"name": "Ticker", "ok": _ticker_ok(str(view.get("symbol") or "")), "detail": "Click opens the chart"},
            {
                "name": "Chart",
                "ok": quote_ok and int(view.get("total_bars") or 0) >= 40,
                "detail": f"{int(view.get('total_bars') or 0)} bars" if quote_ok else "Waiting on the quote",
            },
            {"name": "Markets", "ok": listed >= 7500, "detail": f"{listed} markets"},
            {"name": "Quotes", "ok": quote_ok, "detail": quote_detail},
            {"name": "Squeeze", "ok": quote_ok, "detail": "Ready" if quote_ok else "Waiting on the quote"},
            {"name": "Arrows", "ok": quote_ok, "detail": "Ready" if quote_ok else "Waiting on the quote"},
            {"name": "Study", "ok": True, "detail": "On this device"},
            self._learning_check(),
            self._process_check(),
            self._mood_check(str(view.get("symbol") or ""), quote_ok),
            {"name": "Zoom", "ok": True, "detail": "In and out"},
            {"name": "Timeframes", "ok": len(quotes.frame_ids()) == 10, "detail": f"{len(quotes.frame_ids())} windows"},
            {"name": "Phone", "ok": True, "detail": "Layout adapts"},
            self._breaker_check(),
            {"name": "Ticket", "ok": True, "detail": "Market, limit, stop, stop limit"},
            {"name": "Broker", "ok": True, "detail": "Not connected · Live locked"},
            schwab_signal_item(),
            {"name": "Version", "ok": True, "detail": __version__},
            single_copy_status(Path.home()),
        ]
        # Schwab starts red until OAuth succeeds; that alone does not fail the desk.
        desk_ok = all(bool(item["ok"]) for item in items if item.get("name") != "Schwab")
        return {"ok": desk_ok, "items": items}

    def safe_report(self, bound: str = "127.0.0.1") -> dict:
        """Every safety item must pass for green. Health items only warn."""
        items: list[dict] = []

        def add(name: str, ok: bool, detail: str, kind: str = "safety") -> None:
            items.append({"name": name, "ok": bool(ok), "detail": detail, "kind": kind})

        add("This computer only", bound in {"127.0.0.1", "::1", "localhost"}, f"Listening on {bound} only")
        refused = not _local_client(("8.8.8.8", 0)) and not _local_origin("https://evil.example") and _local_origin("http://127.0.0.1:8765")
        add("Strangers blocked", refused, "Other computers and other web pages are refused")
        root = Path(__file__).resolve().parents[1]
        watched = [root, self.state_path, self.learn_path, self.shelf_path, self.breaker_path]
        artex = artex_blocked_status(watched)
        add(str(artex["name"]), bool(artex["ok"]), str(artex["detail"]))
        alone = isolation_status(watched)
        add(str(alone["name"]), bool(alone["ok"]), str(alone["detail"]))
        temp = temp_zip_blocked_status(watched)
        add(str(temp["name"]), bool(temp["ok"]), str(temp["detail"]))
        files = desk_files_alone_status(root, [self.state_path, self.learn_path, self.shelf_path, self.breaker_path])
        add(str(files["name"]), bool(files["ok"]), str(files["detail"]))
        scripts = foreign_scripts_status(root)
        add(str(scripts["name"]), bool(scripts["ok"]), str(scripts["detail"]))
        try:
            mode_guard("live")
            locked = False
        except ValueError:
            locked = True
        link = schwab_connection_status()
        live_pref_off = (
            link.get("live_trading") is not True
            and link.get("live_orders") is False
            and link.get("live_locked") is True
            and link.get("paper_default") is True
        )
        add(
            "Live locked",
            locked and live_pref_off,
            "Live locked until you turn Live Trading on. Paper stays the default. A restart clears Live. Foreign bots cannot unlock Live",
        )
        paper_ok = locked and live_pref_off
        try:
            with self.lock:
                view = view_journal(self.journal)
            paper_ok = (
                paper_ok
                and view.get("live") is False
                and view.get("paper") is True
                and view.get("mode") == "paper"
            )
        except ValueError:
            # Quote miss does not weaken the structural Live lock / paper-default probes.
            pass
        add(
            "Paper only",
            paper_ok,
            "Paper is the default. Live orders wait until Live Trading is turned on"
            if paper_ok
            else "Paper mode check failed — reopen the desk",
        )
        confirm_need = {"/api/paper/trade", "/api/paper/ticket", "/api/paper/halt"}
        confirm_ok = confirm_need <= CONFIRM_PATHS
        add(
            "Second warning",
            confirm_ok,
            "Every paper buy and sell still asks Yes, including Auto"
            if confirm_ok
            else "Confirm paths missing — reopen this build",
        )
        breadth = breadth_snapshot()
        breadth_values = breadth.get("values") or {}
        nyse_blank = all(breadth_values.get(key) is None for key in ("TICK", "ADD", "TRIN", "VOLD"))
        source = str(breadth.get("source") or "")
        schwab_real = "schwab:" in source and any(
            breadth_values.get(key) is not None for key in ("TICK", "ADD", "TRIN", "VOLD")
        )
        # Pass when blank (fail-closed) OR when Schwab returned real $TICK/$ADD/$TRIN/$VOLD — never invent.
        invent_ok = breadth.get("will_not_invent") is True and (nyse_blank or schwab_real)
        add(
            "No invented breadth",
            invent_ok,
            "TICK/ADD/TRIN/VOLD from Schwab $TICK/$ADD/$TRIN/$VOLD when connected (will not invent). VIX from a real quote. No TradingView scrape"
            if invent_ok
            else "Breadth fail-closed check failed",
        )
        pool = pool_gates()
        pool_ok = (
            pool.get("liveLocked") is True
            and pool.get("paperOnly") is True
            and all(
                (pool.get(key) or {}).get("status") == "No feed" or (pool.get(key) or {}).get("ready") is False
                for key in ("darkPoolBook", "icebergBook", "institutionalBlotter")
            )
        )
        add(
            "Desk Pool fail-closed",
            pool_ok,
            "Pool Book · Iceberg Book · Blotter stay No feed — never invent. Live locked"
            if pool_ok
            else "Desk Pool gates drifted — reopen this build",
        )
        hosts = {_url_host(quotes._URL)}
        add("Quote hosts", hosts <= QUOTE_HOSTS, "Prices come from " + ", ".join(sorted(hosts)) + " only")
        try:
            state = self.breaker()
            add("Circuit breaker", True, "Holding until tomorrow" if state["tripped"] else f"Armed at {state['drop_pct']:g}% a day")
        except (OSError, ValueError, KeyError):
            add("Circuit breaker", False, "The breaker file could not be read")
        ok, detail = order_rules_probe()
        add("Order rules", ok, detail)
        probe = self.state_path.with_name("safe_probe.tmp")
        try:
            write_json(probe, {"probe": int(time.time())})
            round_trip = json.loads(probe.read_text(encoding="utf-8")).get("probe") is not None
            probe.unlink(missing_ok=True)
            add("Journal saves", round_trip, "Wrote and read back on this computer")
        except (OSError, ValueError):
            add("Journal saves", False, "This folder would not take a file")
        add("Program unchanged", program_fingerprint() == self.fingerprint, "Same files as when it opened" if program_fingerprint() == self.fingerprint else "A program file changed after start-up. Close and reopen")
        from paper_trader.guard import SHIP_LAUNCHER_ALLOWLIST

        bats = sorted(root.glob("*.bat"))
        dirty = [
            path.name
            for path in bats
            if path.name.lower() not in SHIP_LAUNCHER_ALLOWLIST
            and any(
                word in path.read_text(encoding="utf-8", errors="ignore").lower()
                for word in LAUNCHER_BLOCKED
            )
        ]
        add(
            "Launchers clean",
            not dirty,
            (
                f"{len(bats)} launchers clean · ship helpers allowed"
                if not dirty
                else "Check " + ", ".join(dirty)
            ),
        )
        loud = _loud_calls()
        add("Quiet installer", not loud, "Never ends other programs, never deletes other folders, never edits the registry" if not loud else "Found " + ", ".join(loud))
        copy = single_copy_status(Path.home())
        add("One copy", bool(copy["ok"]), str(copy["detail"]), "health")
        try:
            quote_detail = quotes.ping()
            add("Quotes", True, quote_detail, "health")
        except ValueError as exc:
            add("Quotes", False, str(exc), "health")
        learn = self._learning_check()
        add("Learning", bool(learn["ok"]), str(learn["detail"]), "health")
        schwab = schwab_status_report()
        add(str(schwab["name"]), True, str(schwab["detail"]), "health")
        safe = all(item["ok"] for item in items if item["kind"] == "safety")
        warned = [item["name"] for item in items if item["kind"] == "health" and not item["ok"]]
        return {
            "safe": safe,
            "warnings": warned,
            "items": items,
            "version": __version__,
            "at": int(time.time()),
        }

    def windows_view(self) -> dict:
        windows = os.name == "nt"
        home = Path.home()
        return {
            "windows": windows,
            "startup": bool(windows and startup_present()),
            "desktop": bool(windows and desktop_opener_present(home)),
        }

    def windows_set(self, raw: dict) -> dict:
        """Two optional Windows extras. Both are off until you turn them on, and both can be removed."""
        if os.name != "nt":
            raise ValueError("Windows extras are only for Windows")
        root = Path(__file__).resolve().parents[1]
        home = Path.home()
        if "startup" in raw:
            if raw["startup"] is True:
                if write_startup(root) is None:
                    raise ValueError("The Startup folder would not take the file")
            elif raw["startup"] is False:
                remove_startup()
            else:
                raise ValueError("Startup must be true or false")
        if "desktop" in raw:
            if raw["desktop"] is True:
                if not write_desktop_opener(root, home):
                    raise ValueError("No Desktop folder took the file")
            elif raw["desktop"] is False:
                remove_desktop_opener(home)
            else:
                raise ValueError("Desktop must be true or false")
        return self.windows_view()

    def _breaker_check(self) -> dict:
        state = self.breaker()
        if state["tripped"]:
            return {"name": "Breaker", "ok": False, "detail": "Tripped. Buys stop until tomorrow"}
        return {"name": "Breaker", "ok": True, "detail": f"Armed at {state['drop_pct']:g}% a day"}

    def reset(self, raw: dict) -> dict:
        with self.lock:
            params = params_from_dict(raw)
            symbol = str(raw.get("symbol") or self.journal.symbol)
            bars = quotes.load_bars(symbol, refresh=True)
            if params.slow + 1 >= len(bars):
                raise ValueError("The slow average is longer than the market history")
            if raw.get("switch") is True:
                if symbol == self.journal.symbol:
                    return self._guard(view_journal(self.journal))
                self._shelve_locked()
                rows = self._read_shelf()
                kept = rows.pop(symbol, None)
                self._write_shelf(rows)
                restored = None
                if isinstance(kept, dict):
                    try:
                        restored = journal_from_dict(kept["journal"])
                    except (KeyError, TypeError, ValueError):
                        restored = None
                self.journal = restored or Journal(symbol, params, len(bars))
            else:
                rows = self._read_shelf()
                if rows.pop(symbol, None) is not None:
                    self._write_shelf(rows)
                self.journal = Journal(symbol, params, len(bars))
            save_journal(self.state_path, self.journal)
            return self._guard(view_journal(self.journal), fresh_start=True)

    def step(self, days: int) -> dict:
        if days < 1 or days > 500:
            raise ValueError("Step must be from 1 to 500 days")
        with self.lock:
            bars = quotes.load_bars(self.journal.symbol, refresh=True)
            self.journal.cursor = len(bars)
            self._work_locked(bars)
            save_journal(self.state_path, self.journal)
            return self._guard(view_journal(self.journal))

    def trade(self, source: str = "") -> dict:
        self._trade_side = "buy"
        try:
            return self._trade(source)
        except ValueError as exc:
            self._refuse(self._trade_side, str(exc), source or "trade")
            raise

    def _trade(self, source: str = "") -> dict:
        with self.lock:
            bars = quotes.load_bars(self.journal.symbol, refresh=True)
            from paper_trader.schwab_auth import live_armed

            if live_armed() and source not in desk_exec.AUTO_SOURCES:
                return self._live_trade(bars, source)
            held = view_journal(self.journal)["shares"] > 0
            side = "sell" if held else "buy"
            self._trade_side = side
            if side == "buy" and self.breaker()["tripped"]:
                raise ValueError(BREAKER_NOTE)
            self._session_block("market")
            key = ""
            if side == "buy":
                if source in desk_exec.AUTO_SOURCES:
                    key = self._auto_preflight(source)
                self._refuse_buy(bars)
                if self._night_futures_active():
                    from paper_trader import night_futures

                    blocked = night_futures.buy_block(self.journal.symbol, bars, self._paper_last(bars))
                    if blocked:
                        raise ValueError(blocked)
                if source == "auto":
                    held_back = self.fill_learn_hold(self.journal.symbol)
                    if held_back:
                        raise ValueError(held_back)
                day = bars[-1].date
                scan = scan_report(self._scan_path())
                walking = int(scan.get("total") or 0) > 0 and not bool(scan.get("done"))
                reason = allow_entry(
                    self.journal.symbol,
                    self._picks(self.journal.symbol, bars),
                    self._already_bought(day),
                    buys_on(self._day_path(), day),
                    not walking,
                )
                if reason:
                    raise ValueError(reason)
            last = self._paper_last(bars)
            price = self._fill_for(side, last)
            before = float(view_journal(self.journal)["shares"])
            if key and self.ledger.claim(key):
                raise ValueError(f"Duplicate {source} buy blocked.")
            try:
                self._book_fill(bars, side, last, price, before, source if key else "trade")
            except Exception:
                self.ledger.mark(key, "REJECTED")
                raise
            if side == "buy":
                remember_day_buy(self._day_path(), self.journal.symbol, day)
                self.ledger.mark(key, "FILLED")
            save_journal(self.state_path, self.journal)
            payload = self._guard(view_journal(self.journal))
            payload["last_action"] = side
            payload["fill"] = fill_note(side, last, price, self.journal.params.fee_bps)
            return payload

    def run_rest(self) -> dict:
        with self.lock:
            bars = quotes.load_bars(self.journal.symbol, refresh=True)
            self.journal.cursor = len(bars)
            self._work_locked(bars)
            save_journal(self.state_path, self.journal)
            return self._guard(view_journal(self.journal))

    def bars(self, symbol: str, frame: str) -> dict:
        return quotes.fetch_frame(symbol, frame)

    def backtest(self, raw: dict) -> dict:
        params = params_from_dict(raw)
        symbol = str(raw.get("symbol") or "BTC-USD")
        bars = quotes.load_bars(symbol)
        result = run_backtest(bars, params)
        payload = present(result, symbol, len(bars), params, len(bars))
        payload["note"] = "Replay of market history. The paper session was left where it is."
        return payload

    def market(self, symbol: str, raw: dict) -> dict:
        remember_focus(self.watch_path, symbol)
        params = params_from_dict(raw)
        return market_view(symbol, params)

    def watch(self, symbols: list) -> None:
        remember_symbols(self.watch_path, symbols)

    def learn_touch(self, body: dict | None = None) -> dict:
        """Score closed bars on watched names, or cycle top Daily scan names on auto/scan."""
        payload = body if isinstance(body, dict) else {}
        tab = str(payload.get("tab") or "")[:40]
        scan_cycle = tab in ("auto", "scan")
        raw_symbols = payload.get("symbols") if isinstance(payload.get("symbols"), list) else []
        cleaned: list[str] = []
        for item in raw_symbols:
            symbol = str(item or "").strip().upper()
            if not symbol or not _ticker_ok(symbol) or symbol in cleaned:
                continue
            cleaned.append(symbol)
            if len(cleaned) >= 24:
                break
        with self.lock:
            focus = str(self.journal.symbol or "")
        if focus:
            remember_focus(self.watch_path, focus)
        watch = []
        if focus:
            watch.append(focus)
        for symbol in cleaned:
            if symbol not in watch:
                watch.append(symbol)
        remember_symbols(self.watch_path, watch[:24])
        limit = 5 if scan_cycle else 3
        targets: list[str] = []
        if scan_cycle:
            # Client rotates through the green/best Daily scan list.
            for symbol in cleaned:
                if symbol not in targets:
                    targets.append(symbol)
                if len(targets) >= limit:
                    break
        else:
            if focus:
                targets.append(focus)
            for symbol in cleaned:
                if symbol not in targets:
                    targets.append(symbol)
                if len(targets) >= limit:
                    break
        scored: list[str] = []
        new_processes: list[dict] = []
        fills_updated = 0
        for symbol in targets:
            try:
                summary = touch_symbol(self.learn_path, symbol, tab=tab)
            except ValueError:
                continue
            scored.append(symbol)
            rule = str(summary.get("rule") or "")
            if summary.get("new_process") and rule:
                previous = str(summary.get("previous_rule") or "")
                new_processes.append(
                    {
                        "symbol": symbol,
                        "rule": rule,
                        "previous": previous,
                        "tab": tab,
                    }
                )
                note_new_process(self.learn_path, symbol, rule, previous, tab=tab, source="desk")
                with self.lock:
                    if symbol == self.journal.symbol:
                        fills_updated += stamp_process_on_fills(self.journal.fills, symbol, rule)
                        if fills_updated:
                            save_journal(self.state_path, self.journal)
        book = self.learn_view()
        book["touched"] = scored
        book["touch_tab"] = tab
        book["new_processes"] = new_processes
        book["fills_updated"] = fills_updated
        book["scan_cycle"] = scan_cycle
        if new_processes:
            first = new_processes[0]
            book["touch_note"] = (
                "New process · "
                + first["rule"]
                + " on "
                + first["symbol"]
                + ". Paper fills updated. Closed bars only. Not a forecast."
            )
        elif scored:
            where = tab or "desk"
            prefix = "Scan learn scored " if scan_cycle else "Scored "
            book["touch_note"] = (
                prefix
                + ", ".join(scored)
                + " from "
                + where
                + ". Closed bars only. Not a forecast."
            )
        else:
            book["touch_note"] = "No closed-bar score was saved for this click."
        return book

    def learn_view(self) -> dict:
        with self.lock:
            symbol = self.journal.symbol
        book = book_view(self.learn_path, expect=self.expect_learner)
        try:
            bars = quotes.load_bars(symbol)
        except ValueError:
            bars = []
        rows = self._board(symbol, bars)
        scan = scan_report(self._scan_path())
        book["picks"] = rank_today(rows)
        finished = int(scan.get("total") or 0) > 0 and bool(scan.get("done"))
        book["pick_note"] = pick_note(book["picks"], finished)
        book["leaders"] = rank_leaders(rows)
        book["scan_note"] = scan["note"]
        book["scanned"] = scan["scanned"]
        book["scan_total"] = scan["total"]
        book["scan_on"] = bool(scan.get("on", True))
        return book

    def set_scan(self, on: bool) -> dict:
        remember_scan_switch(self._scan_path(), on)
        return self.learn_view()

    def _day_path(self) -> Path:
        return self.state_path.with_name("day_buys.json")

    def _already_bought(self, day: str) -> bool:
        symbol = self.journal.symbol
        if any(order_day == day and order_side == "buy" for order_day, order_side, *_ in self.journal.close_orders):
            return True
        return bought_on(self._day_path(), symbol, day)

    def _scan_path(self) -> Path:
        return self.state_path.with_name("scan_state.json")

    def _board(self, symbol: str, bars: list) -> list[dict]:
        scan = scan_report(self._scan_path())
        board = dict(scan.get("rows") or {})
        saved = book_view(self.learn_path, expect=self.expect_learner)
        for name, row in dict(saved.get("symbols") or {}).items():
            if isinstance(row, dict):
                board.setdefault(str(name), row)
        if bars and symbol:
            live = score_row(bars, symbol)
            live["scanned_on"] = desk_day()
            board[symbol] = live
        return symbol_rows(board)

    def _picks(self, symbol: str, bars: list) -> list[dict]:
        return rank_today(self._board(symbol, bars))

    def voice(self, symbols: list[str]) -> dict:
        """Daily squeeze warnings for the markets on the desk. Paper only."""
        items: list[dict[str, str | int]] = []
        seen: set[str] = set()
        for raw in symbols:
            symbol = str(raw or "").strip().upper()
            if not symbol or symbol in seen or not _ticker_ok(symbol):
                continue
            if len(seen) >= 24:
                break
            seen.add(symbol)
            try:
                bars = quotes.load_bars(symbol)
            except ValueError as exc:
                items.append({"symbol": symbol, "side": "", "kind": "", "dots": 0, "date": "", "detail": str(exc)})
                continue
            bars = closed_bars(bars, symbol)
            state = squeeze([bar.high for bar in bars], [bar.low for bar in bars], [bar.close for bar in bars])
            alert = squeeze_alert(state["level"], state["momentum"])
            index = int(alert["index"])
            date = bars[index].date if 0 <= index < len(bars) else ""
            detail = _voice_line(symbol, str(alert["side"]), str(alert["kind"]), int(alert["dots"]))
            items.append({
                "symbol": symbol,
                "side": alert["side"],
                "kind": alert["kind"],
                "dots": alert["dots"],
                "date": date,
                "detail": detail,
            })
        return {"frame": "1D", "items": items}

    def _learning_check(self) -> dict[str, str | bool]:
        # Desk is open — try to keep the Windows score alive before reporting.
        root = self.state_path.parent
        if self.expect_learner:
            try:
                ensure_learner(root, self.learn_path, wait=0.8)
            except OSError:
                pass
        report = book_view(self.learn_path, expect=self.expect_learner)
        running = bool(report.get("running") or report.get("bot_on"))
        if running:
            return {"name": "Learning", "ok": True, "detail": str(report["detail"])}
        # Honest green when the desk window itself is learning (expect set at serve).
        if self.expect_learner:
            return {
                "name": "Learning",
                "ok": True,
                "detail": (
                    "Desk open · page-open learning on. Windows score is restarting or waiting — "
                    "tick Start the score under Windows extras for after-close. Closed bars only."
                ),
            }
        return {"name": "Learning", "ok": bool(report["ok"]), "detail": str(report["detail"])}

    def _process_check(self) -> dict[str, str | bool]:
        report = book_view(self.learn_path, expect=self.expect_learner)
        event = report.get("last_process") if isinstance(report.get("last_process"), dict) else None
        at = float(report.get("last_process_at") or 0)
        fresh = event and at and (time.time() - at) < 3600
        if fresh:
            rule = str(event.get("rule") or "process")
            symbol = str(event.get("symbol") or "")
            detail = rule + ((" on " + symbol) if symbol else "")
            return {"name": "New process", "ok": True, "detail": detail}
        process = current_process(self.learn_path, str(self.journal.symbol or ""))
        if process:
            return {"name": "New process", "ok": True, "detail": "Current · " + process}
        return {"name": "New process", "ok": True, "detail": "Waiting for a closed-bar process change"}

    def _mood_check(self, symbol: str, quote_ok: bool) -> dict[str, str | bool]:
        if not quote_ok or not symbol:
            return {"name": "Fear and greed", "ok": False, "detail": "Waiting on the quote"}
        try:
            row = mood(quotes.load_bars(symbol))
        except ValueError as exc:
            return {"name": "Fear and greed", "ok": False, "detail": str(exc)}
        if row["score"] is None:
            return {"name": "Fear and greed", "ok": False, "detail": str(row["note"])}
        return {"name": "Fear and greed", "ok": True, "detail": f"{row['label']} {row['score']}"}


def _voice_line(symbol: str, side: str, kind: str, dots: int) -> str:
    name = symbol[:-4] if symbol.endswith("-USD") else symbol
    if kind == "steam" and side == "sell":
        return f"Sell warning. {name}. The daily squeeze ran out of steam."
    if kind == "dots" and side == "buy":
        return f"Buy warning. {name}. Five squeeze dots on the daily."
    if kind == "dots" and side == "sell":
        return f"Sell warning. {name}. Five squeeze dots on the daily."
    if side == "buy" and dots > 0:
        return f"Buy warning. {name} has {dots} squeeze dots."
    if side == "sell" and dots > 0:
        return f"Sell warning. {name} has {dots} squeeze dots."
    if dots > 0:
        return f"{name} has {dots} squeeze dots."
    return ""


def _local_host(header: str) -> bool:
    name = header.strip().lower().split(":", 1)[0]
    return name in _LOCAL_HOSTS


def _local_client(addr: tuple) -> bool:
    host = str(addr[0] or "").split("%", 1)[0].lower()
    return host in _LOCAL_CLIENTS


def _local_origin(value: str) -> bool:
    if not value:
        return True
    text = value.strip().lower()
    for prefix in ("http://127.0.0.1", "http://localhost"):
        if text == prefix or text.startswith((prefix + ":", prefix + "/")):
            return True
    return False


def ext_bundle(suffix: str) -> bytes:
    """Join every web/ext_* file of one kind, each script isolated so one fault stays local."""
    parts = []
    for name in sorted(TYPES):
        if name.startswith("ext_") and name.endswith(suffix):
            text = _STATIC_BYTES.get(name, b"").decode("utf-8")
            if suffix == ".js":
                text = "try {\n" + text + "\n} catch (error) { console.error(" + json.dumps(name) + ", error); }\n"
            parts.append(text)
    return "\n".join(parts).encode("utf-8")


def load_static() -> None:
    if _STATIC_BYTES:
        return
    root = WEB_ROOT.resolve()
    for name in TYPES:
        file_path = (WEB_ROOT / name).resolve()
        if file_path.parent != root or not file_path.is_file():
            raise FileNotFoundError(name)
        _STATIC_BYTES[name] = file_path.read_bytes()


# Edge / antivirus often aborts 127.0.0.1 mid-write (WinError 10053 / 10054).
# That is not a desk fault — swallow it so the console stays quiet and Serve keeps running.
_CLIENT_GONE = (BrokenPipeError, ConnectionAbortedError, ConnectionResetError)


def _is_client_gone(exc: BaseException) -> bool:
    if isinstance(exc, _CLIENT_GONE):
        return True
    if isinstance(exc, OSError):
        win = getattr(exc, "winerror", None)
        if win in {10053, 10054, 10058}:
            return True
        if getattr(exc, "errno", None) in {32, 104}:  # EPIPE / ECONNRESET
            return True
    return False


class LocalDeskServer(ThreadingHTTPServer):
    """127.0.0.1 desk server that ignores Edge aborting the socket (WinError 10053)."""

    def handle_error(self, request, client_address) -> None:  # noqa: ANN001
        import sys
        import traceback

        err = sys.exc_info()[1]
        if err is not None and _is_client_gone(err):
            return
        traceback.print_exc()


def create_server(state_path: Path, port: int = 8765) -> ThreadingHTTPServer:
    warm()
    load_static()
    desk = Desk(state_path)
    handler = type("DeskHandler", (DeskHandler,), {"desk": desk})
    server = LocalDeskServer(("127.0.0.1", port), handler)
    if server.server_address[0] != "127.0.0.1":
        server.server_close()
        raise RuntimeError("The desk refused to listen outside this computer")
    server.desk = desk  # type: ignore[attr-defined]
    return server


class DeskHandler(BaseHTTPRequestHandler):
    desk: Desk
    protocol_version = "HTTP/1.1"

    def handle(self) -> None:
        try:
            super().handle()
        except Exception as exc:
            if _is_client_gone(exc):
                return
            raise

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()
        except Exception as exc:
            if _is_client_gone(exc):
                return
            raise

    def finish(self) -> None:
        try:
            super().finish()
        except Exception as exc:
            if _is_client_gone(exc):
                return
            raise

    def _api_fail(self, exc: BaseException, status: int) -> None:
        """Show the real error in the desk UI and the black CMD window (local only)."""
        import traceback

        message = str(exc).strip() or exc.__class__.__name__
        # Keep one familiar lead-in so older notes still match; append the cause.
        if status >= 500:
            shown = "The desk could not complete that request · " + message
        else:
            shown = message
        try:
            if status >= 500:
                print("DESK ERROR:", shown, file=sys.stderr, flush=True)
                traceback.print_exc()
                log_dir = Path(self.desk.state_path).parent / "logs"
                log_dir.mkdir(parents=True, exist_ok=True)
                log = log_dir / "bot_errors.log"
                if log.is_file() and log.stat().st_size > 2_000_000:
                    log.replace(log_dir / "bot_errors.old.log")
                with log.open("a", encoding="utf-8") as out:
                    out.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {self.path.split('?')[0]}\n{traceback.format_exc()}\n")
            else:
                # Expected refusals print once a minute, without a traceback.
                seen = _QUIET_ERRORS.get(shown, 0.0)
                if time.time() - seen > 60:
                    if len(_QUIET_ERRORS) > 500:
                        _QUIET_ERRORS.clear()
                    _QUIET_ERRORS[shown] = time.time()
                    print("Desk note:", shown, file=sys.stderr, flush=True)
        except Exception:
            pass
        self._safe_json({"error": shown}, status)

    def do_GET(self) -> None:  # noqa: N802
        try:
            self._route("GET")
        except ValueError as exc:
            self._api_fail(exc, 400)
        except Exception as exc:
            if _is_client_gone(exc):
                return
            self._api_fail(exc, 500)

    def do_POST(self) -> None:  # noqa: N802
        try:
            self._route("POST")
        except ValueError as exc:
            self._api_fail(exc, 400)
        except Exception as exc:
            if _is_client_gone(exc):
                return
            self._api_fail(exc, 500)

    def log_message(self, fmt: str, *args) -> None:
        return

    def address_string(self) -> str:
        return self.client_address[0]

    def _route(self, method: str) -> None:
        if not _local_client(self.client_address):
            self._json({"error": "Not found"}, 404)
            return
        if not _local_host(self.headers.get("Host", "")):
            self._json({"error": "Not found"}, 404)
            return
        if not _local_origin(self.headers.get("Origin", "")) or not _local_origin(self.headers.get("Referer", "")):
            self._json({"error": "Not found"}, 404)
            return
        parsed = urlparse(self.path)
        if parsed.scheme or parsed.netloc:
            self._json({"error": "Not found"}, 404)
            return
        path = unquote(parsed.path)
        if ".." in path or path.startswith("//"):
            self._json({"error": "Not found"}, 404)
            return
        query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if method == "GET" and path == "/catalog.txt":
            body = (Path(__file__).resolve().parent / "catalog.txt").read_bytes()
            self._send_bytes(body, "text/plain; charset=utf-8")
            return
        if method == "GET" and path in STATIC:
            self._static(STATIC[path])
            return
        if method == "GET" and path == "/ext_bundle.js":
            self._send_bytes(ext_bundle(".js"), "text/javascript; charset=utf-8")
            return
        if method == "GET" and path == "/ext_bundle.css":
            self._send_bytes(ext_bundle(".css"), "text/css; charset=utf-8")
            return
        if method == "GET" and (path == "/terminal" or path.startswith("/terminal/")):
            self._terminal_file(path)
            return
        if method == "GET" and path == "/api/chart":
            try:
                self._json(terminal_feed.load_chart(query.get("symbol") or "SPY", query.get("frame") or "30m"))
            except Exception as exc:
                self._json({"ok": False, "detail": str(exc) or "Chart unread"}, 502)
            return
        if method == "GET" and path == "/api/options":
            try:
                self._json(terminal_feed.load_chain(query.get("symbol") or "SPY"))
            except Exception as exc:
                self._json({
                    "ok": False,
                    "symbol": str(query.get("symbol") or "SPY").upper(),
                    "spot": None,
                    "source": "unread",
                    "contracts": [],
                    "detail": str(exc) or "Option chain unread",
                })
            return
        if method == "GET" and path == "/api/broker":
            try:
                self._json(terminal_feed.read_broker(query.get("provider") or "paper"))
            except Exception as exc:
                self._json({
                    "provider": query.get("provider") or "paper",
                    "connected": False,
                    "equity": None,
                    "buyingPower": None,
                    "cash": None,
                    "daytradeCount": None,
                    "optionsLevel": None,
                    "error": str(exc) or "Broker balance unread",
                    "liveLocked": True,
                })
            return
        if path == "/api/live-order":
            self._json({"ok": False, "liveLocked": True, "detail": "Live stays locked. Orders stay on the paper sandbox."}, 423)
            return
        if method == "GET" and path == "/api/health":
            self._json({"ok": True, "bind": "127.0.0.1", "loopback": True, "version": __version__})
            return
        if method == "GET" and path == "/api/checks":
            self._json(self.desk.checks())
            return
        if method == "GET" and path == "/api/learn":
            self._json(self.desk.learn_view())
            return
        if method == "GET" and path == "/api/voice":
            symbols = [part for part in str(query.get("symbols") or "").split(",")]
            self._json(self.desk.voice(symbols))
            return
        if method == "GET" and path == "/api/symbols":
            try:
                limit = int(query.get("limit", "40"))
            except ValueError:
                limit = 40
            self._json(search_symbols(query.get("q", ""), query.get("category", ""), limit))
            return
        if method == "GET" and path == "/api/paper":
            self._json(self.desk.snapshot())
            return
        if method == "GET" and path == "/api/paper/book":
            self._json(self.desk.export_book())
            return
        if method == "POST" and path == "/api/paper/book":
            body = self._body()
            self._json(self.desk.import_book(body))
            return
        if method == "GET" and path == "/api/paper/sync":
            from paper_trader.sync import status as sync_status

            self._json(sync_status(Path(self.desk.state_path).resolve().parent))
            return
        if method == "POST" and path in {"/api/paper/sync/push", "/api/paper/sync/pull", "/api/schwab/shadow"}:
            # These routes ignore their body. Drain it so the next keep-alive request stays intact.
            try:
                self._body()
            except ValueError:
                self.close_connection = True
        if method == "POST" and path == "/api/paper/sync/push":
            from paper_trader.sync import push_book

            root = Path(self.desk.state_path).resolve().parent
            self._json(push_book(self.desk.export_book(), root))
            return
        if method == "POST" and path == "/api/paper/sync/pull":
            from paper_trader.sync import pull_book

            root = Path(self.desk.state_path).resolve().parent
            pulled = pull_book(root)
            view = self.desk.import_book(pulled["book"])
            self._json({**pulled, "book_loaded": view.get("book_loaded"), "view": view})
            return
        if method == "GET" and path == "/api/market":
            symbol = query.get("symbol") or self.desk.journal.symbol
            raw = {**self.desk.journal.params.to_dict(), **query}
            self._json(self.desk.market(symbol, raw))
            return
        if method == "GET" and path == "/api/windows":
            self._json(self.desk.windows_view())
            return
        if method == "GET" and path == "/api/safe":
            self._json(self.desk.safe_report(str(self.server.server_address[0])))
            return
        if method == "GET" and path == "/api/schwab":
            self._json(schwab_connection_status())
            return
        if method == "GET" and path == "/api/schwab/shadow":
            # Phase B: read-only shadow probes. Never places orders. Live stays locked.
            self._json(schwab_shadow_snapshot())
            return
        if method == "POST" and path == "/api/schwab/shadow":
            self._json(schwab_shadow_snapshot())
            return
        # Phase C — sizing + multi-asset paper sim (never unlocks Live).
        if method == "GET" and path == "/api/sizing":
            self._json(get_sizing())
            return
        if method == "GET" and path == "/api/asset-sim":
            symbol = query.get("symbol") or self.desk.journal.symbol
            try:
                equity = float(query.get("equity") or 10000)
            except (TypeError, ValueError):
                equity = 10000.0
            self._json(asset_sim_view(str(symbol or ""), equity=equity))
            return
        # Phase D — precision gate (Auto-paper reject < 95).
        if method == "GET" and path == "/api/precision/summary":
            self._json(process_memory_summary())
            return
        if method == "GET" and path == "/api/command-center/banner":
            from paper_trader.command_center import startup_banner

            self._json(startup_banner())
            return
        if method == "GET" and path == "/api/bars":
            symbol = query.get("symbol") or self.desk.journal.symbol
            self._json(self.desk.bars(symbol, query.get("frame") or "1D"))
            return
        if method == "GET" and path == "/api/breadth":
            self._json(breadth_snapshot())
            return
        if method == "GET" and path == "/api/backtest":
            raw = {**self.desk.journal.params.to_dict(), **query, "symbol": query.get("symbol", self.desk.journal.symbol)}
            self._json(self.desk.backtest(raw))
            return
        if method == "GET" and path == "/api/desk-pool":
            symbol = query.get("symbol") or self.desk.journal.symbol
            self._json(desk_pool_open(str(symbol or "")))
            return
        if method == "GET" and path == "/api/desk-pool/forms":
            symbol = query.get("symbol") or self.desk.journal.symbol
            try:
                limit = int(query.get("limit", "20"))
            except ValueError:
                limit = 20
            self._json(form_prints(str(symbol or ""), limit))
            return
        if method == "GET" and path == "/api/desk-pool/civic":
            symbol = query.get("symbol") or ""
            try:
                limit = int(query.get("limit", "40"))
            except ValueError:
                limit = 40
            self._json(civic_trades(str(symbol or ""), limit))
            return
        if method == "GET" and path == "/api/desk-pool/gates":
            self._json(pool_gates())
            return
        if method == "GET" and path == "/api/desk-pool/seat-scan":
            try:
                limit = int(query.get("limit", "36"))
            except ValueError:
                limit = 36
            self._json(seat_flow_scan(limit))
            return
        body = self._body() if method == "POST" else {}
        if method == "POST" and path in CONFIRM_PATHS and body.get("confirmed") is not True:
            raise ValueError(CONFIRM_NOTE)
        if method == "POST" and path == "/api/windows":
            self._json(self.desk.windows_set(body))
            return
        if method == "POST" and path == "/api/learn/scan":
            self._json(self.desk.set_scan(bool(body.get("on"))))
            return
        if method == "POST" and path == "/api/learn/watch":
            self.desk.watch(body.get("symbols") or [])
            self._json(self.desk.learn_view())
            return
        if method == "POST" and path == "/api/learn/touch":
            self._json(self.desk.learn_touch(body))
            return
        if method == "POST" and path == "/api/paper/mode":
            mode_guard(str(body.get("mode") or ""))
            self._json(self.desk.snapshot())
            return
        if method == "POST" and path == "/api/sizing":
            mode = str(body.get("mode") or "")
            mult = body.get("stop_atr_mult")
            prefs = set_sizing(mode, stop_atr_mult=float(mult) if mult is not None else None)
            self._json(prefs)
            return
        if method == "POST" and path == "/api/sizing/preview":
            self._json(
                size_buy(
                    float(body.get("equity") or 0),
                    float(body.get("price") or 0),
                    atr=float(body.get("atr") or 0),
                    stop_atr_mult=body.get("stop_atr_mult"),
                    symbol=str(body.get("symbol") or "SPY"),
                )
            )
            return
        if method == "POST" and path == "/api/precision/score":
            result = precision_score_setup(body if isinstance(body, dict) else {})
            self._json(result)
            return
        if method == "POST" and path == "/api/precision/log":
            self._json(precision_log_outcome(body if isinstance(body, dict) else {}))
            return
        if method == "GET" and path == "/api/tools":
            root = Path(__file__).resolve().parents[1]
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            from tools.BOT_TOOLS_REGISTRY import list_tools
            from tools.desk_tools_scan import DESK_TOOLS

            desk = [
                {"id": t["id"], "label": t["label"], "dock": t["dock"], "api": t["api"], "kind": "desk-tab"}
                for t in DESK_TOOLS
            ]
            self._json({"tools": list_tools(), "desk_tools": desk, "version": __version__})
            return
        if method in ("GET", "POST") and path == "/api/tools/desk-scan":
            root = Path(__file__).resolve().parents[1]
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            from tools.desk_tools_scan import run_desk_tools_scan

            safe_ok = None
            try:
                safe_ok = bool(self.desk.safe_report(str(self.server.server_address[0])).get("safe"))
            except Exception:
                safe_ok = None
            self._json(
                run_desk_tools_scan(
                    include_safe=safe_ok is not None,
                    safe_ok=safe_ok,
                )
            )
            return
        # Status probes for each Tools tab: GET /api/tools/<slug>
        if method == "GET" and path.startswith("/api/tools/"):
            slug = path[len("/api/tools/") :].strip("/")
            if slug and slug not in {
                "master-401k",
                "option-finder",
                "options-scanner",
                "k401-scanner",
                "desk-scan",
                "crypto-follow",
                "aegis9",
            }:
                root = Path(__file__).resolve().parents[1]
                if str(root) not in sys.path:
                    sys.path.insert(0, str(root))
                from tools.desk_tools_scan import tool_status

                status = tool_status(slug)
                self._json(status)
                return
            if slug == "crypto-follow":
                from paper_trader.crypto_follow import fetch_markets

                try:
                    limit = int(query.get("limit") or 25)
                except (TypeError, ValueError):
                    limit = 25
                root = Path(__file__).resolve().parents[1]
                self._json(
                    fetch_markets(
                        limit=limit,
                        folder=root,
                        refresh=str(query.get("refresh") or "") in {"1", "true", "yes"},
                    )
                )
                return
            if slug == "aegis9":
                from paper_trader.aegis9 import evaluate_aegis9, evaluate_strategist

                root = Path(__file__).resolve().parents[1]
                # Status probe — empty ctx stays fail-closed / Live locked.
                self._json(
                    evaluate_aegis9(
                        {
                            "folder": root,
                            "paper_on": True,
                            "live_locked": True,
                            "kill_switch": False,
                        }
                    )
                )
                return
        if method == "POST" and path == "/api/tools/aegis9":
            from paper_trader.aegis9 import evaluate_aegis9, evaluate_strategist

            root = Path(__file__).resolve().parents[1]
            payload = body if isinstance(body, dict) else {}
            payload = dict(payload)
            payload.setdefault("folder", root)
            payload["live_locked"] = True  # never honor a client unlock
            payload["paper_on"] = payload.get("paper_on", True) is not False
            mode = str(payload.pop("mode", "monitor") or "monitor").lower()
            if mode in {"strategist", "decide", "decision"}:
                self._json(evaluate_strategist(payload))
            else:
                self._json(evaluate_aegis9(payload))
            return
        if method == "POST" and path == "/api/tools/master-401k":
            root = Path(__file__).resolve().parents[1]
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            from tools.master_401k_planner import evaluate_master_401k

            payload = body if isinstance(body, dict) else {}
            self._json(
                evaluate_master_401k(
                    age=int(payload.get("age") or 45),
                    birth_year=int(payload.get("birth_year") or payload.get("birthYear") or 1981),
                    tax_year=int(payload.get("tax_year") or payload.get("taxYear") or 2026),
                    salary=float(payload.get("salary") or 120000),
                    pay_periods=int(payload.get("pay_periods") or payload.get("payPeriods") or 26),
                    paychecks_remaining=int(
                        payload.get("paychecks_remaining") or payload.get("paychecksRemaining") or 12
                    ),
                    pretax_pct=float(payload.get("pretax_pct") or payload.get("pretaxPct") or 0.06),
                    roth_pct=float(payload.get("roth_pct") or payload.get("rothPct") or 0.04),
                    after_tax_pct=float(payload.get("after_tax_pct") or payload.get("afterTaxPct") or 0.0),
                    match_rate=float(payload.get("match_rate") or payload.get("matchRate") or 0.5),
                    match_cap_pct=float(payload.get("match_cap_pct") or payload.get("matchCapPct") or 0.06),
                    ytd_employee_deferral=float(
                        payload.get("ytd_employee_deferral") or payload.get("ytdEmployeeDeferral") or 12000
                    ),
                    ytd_all_sources=float(payload.get("ytd_all_sources") or payload.get("ytdAllSources") or 15000),
                    prior_year_fica=float(payload.get("prior_year_fica") or payload.get("priorYearFica") or 140000),
                    catchup_roth_share=float(
                        payload.get("catchup_roth_share") or payload.get("catchupRothShare") or 1.0
                    ),
                    pretax_balance=float(payload.get("pretax_balance") or payload.get("pretaxBalance") or 250000),
                    roth_balance=float(payload.get("roth_balance") or payload.get("rothBalance") or 75000),
                    match_balance=float(payload.get("match_balance") or payload.get("matchBalance") or 40000),
                    expected_return=float(payload.get("expected_return") or payload.get("expectedReturn") or 0.07),
                    retire_age=int(payload.get("retire_age") or payload.get("retireAge") or 65),
                    swr=float(payload.get("swr") or 0.04),
                )
            )
            return
        if method == "POST" and path == "/api/tools/option-finder":
            root = Path(__file__).resolve().parents[1]
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            from tools.master_option_finder import find_optimal_option_strike

            payload = body if isinstance(body, dict) else {}
            ticker = str(payload.get("ticker") or payload.get("symbol") or "SPY").upper()
            right = str(payload.get("right") or "CALL").upper()
            if right not in {"CALL", "PUT"}:
                right = "CALL"
            dte = int(payload.get("dte") or 35)
            price = self.desk._option_spot(ticker)
            chain = self.desk._live_option_chain(ticker)
            if (price is None or price <= 0) and chain.get("spot"):
                try:
                    price = float(chain.get("spot") or 0) or None
                except (TypeError, ValueError):
                    price = None
            mapped = self.desk._chain_for_finder(list(chain.get("contracts") or []), right, dte) if chain.get("ok") else []
            if price is None or float(price) <= 0 or not mapped:
                self._json(
                    {
                        "ok": False,
                        "ticker": ticker,
                        "chain_source": "unread",
                        "ladder": [],
                        "green_signals_count": 0,
                        "recommendation": {},
                        "expiration": "",
                        "dte": None,
                        "inputs": {"underlying_price": float(price) if price and float(price) > 0 else None, "dte": dte},
                        "detail": (
                            "Underlying price is unread. No strike was invented."
                            if price is None or float(price) <= 0
                            else "Schwab option chain is unread. No strike was invented."
                        ),
                        "paper_only": True,
                        "live_locked": True,
                    }
                )
                return
            result = find_optimal_option_strike(
                ticker=ticker,
                underlying_price=float(price),
                iv=float(payload.get("iv") or 0.18),
                iv_rank=float(payload.get("iv_rank") or payload.get("ivRank") or 0.45),
                dte=dte,
                account_value=float(payload.get("account_value") or payload.get("accountValue") or 250000),
                max_risk_pct=float(payload.get("max_risk_pct") or payload.get("maxRiskPct") or 0.02),
                strategy_mode="Long Call / Put",
                earnings_days=int(payload.get("earnings_days") or payload.get("earningsDays") or 60),
                ex_div_days=int(payload.get("ex_div_days") or payload.get("exDivDays") or 90),
                dividend_amount=float(payload.get("dividend_amount") or payload.get("dividendAmount") or 0.0),
                atr=payload.get("atr"),
                skew_25d=float(payload.get("skew_25d") or payload.get("skew25d") or 0.05),
                strike_increment=float(payload.get("strike_increment") or payload.get("strikeIncrement") or 5),
                chain=mapped,
                right=right,
            )
            result["ok"] = bool(mapped)
            result["detail"] = "" if mapped else "Schwab option chain is unread. No strike was invented."
            self._json(result)
            return
        if method == "POST" and path == "/api/tools/options-scanner":
            root = Path(__file__).resolve().parents[1]
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            from tools.options_scanner import scan_options

            payload = body if isinstance(body, dict) else {}
            wl = payload.get("watchlist") or payload.get("tickers") or []
            if isinstance(wl, str):
                wl = [x.strip() for x in wl.split(",") if x.strip()]
            right = str(payload.get("right") or "CALL").upper()
            if right not in {"CALL", "PUT"}:
                right = "CALL"
            dte = int(payload.get("dte") or 35)
            symbols = [str(sym).upper().strip() for sym in (wl or []) if str(sym).strip()]
            if not symbols:
                symbols = ["SPY", "QQQ", "IWM", "NVDA", "AAPL", "TSLA", "TQQQ", "GLD"]
            prices: dict[str, float] = {}
            chains: dict[str, list] = {}
            for key in symbols[:16]:
                price = self.desk._option_spot(key)
                chain = self.desk._live_option_chain(key)
                if (price is None or price <= 0) and chain.get("spot"):
                    try:
                        price = float(chain.get("spot") or 0) or None
                    except (TypeError, ValueError):
                        price = None
                if price and price > 0:
                    prices[key] = float(price)
                if chain.get("ok"):
                    chains[key] = self.desk._chain_for_finder(list(chain.get("contracts") or []), right, dte)
            self._json(
                scan_options(
                    watchlist=symbols[:16],
                    prices=prices,
                    iv_map=payload.get("iv_map") if isinstance(payload.get("iv_map"), dict) else None,
                    iv_rank=float(payload.get("iv_rank") or payload.get("ivRank") or 0.45),
                    dte=dte,
                    account_value=float(payload.get("account_value") or payload.get("accountValue") or 250000),
                    max_risk_pct=float(payload.get("max_risk_pct") or payload.get("maxRiskPct") or 0.02),
                    strategy_mode="Long Call / Put",
                    earnings_days=int(payload.get("earnings_days") or payload.get("earningsDays") or 60),
                    ex_div_days=int(payload.get("ex_div_days") or payload.get("exDivDays") or 90),
                    green_only=bool(payload.get("green_only") or payload.get("greenOnly") or False),
                    top_n=int(payload.get("top_n") or payload.get("topN") or 40),
                    chains=chains,
                    live_only=True,
                    right=right,
                )
            )
            return
        if method == "POST" and path == "/api/tools/k401-scanner":
            root = Path(__file__).resolve().parents[1]
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            from tools.k401_scanner import scan_k401

            payload = body if isinstance(body, dict) else {}
            self._json(
                scan_k401(
                    holdings=payload.get("holdings") if isinstance(payload.get("holdings"), list) else None,
                    age=int(payload.get("age") or 45),
                    birth_year=int(payload.get("birth_year") or payload.get("birthYear") or 1981),
                    tax_year=int(payload.get("tax_year") or payload.get("taxYear") or 2026),
                    salary=float(payload.get("salary") or 120000),
                    pay_periods=int(payload.get("pay_periods") or payload.get("payPeriods") or 26),
                    paychecks_remaining=int(
                        payload.get("paychecks_remaining") or payload.get("paychecksRemaining") or 12
                    ),
                    pretax_pct=float(payload.get("pretax_pct") or payload.get("pretaxPct") or 0.06),
                    roth_pct=float(payload.get("roth_pct") or payload.get("rothPct") or 0.04),
                    match_rate=float(payload.get("match_rate") or payload.get("matchRate") or 0.5),
                    match_cap_pct=float(payload.get("match_cap_pct") or payload.get("matchCapPct") or 0.06),
                    prior_year_fica=float(payload.get("prior_year_fica") or payload.get("priorYearFica") or 140000),
                    catchup_roth_share=float(
                        payload.get("catchup_roth_share") or payload.get("catchupRothShare") or 1.0
                    ),
                    ytd_employee_deferral=float(
                        payload.get("ytd_employee_deferral") or payload.get("ytdEmployeeDeferral") or 12000
                    ),
                    ytd_all_sources=float(payload.get("ytd_all_sources") or payload.get("ytdAllSources") or 15000),
                    pretax_balance=float(payload.get("pretax_balance") or payload.get("pretaxBalance") or 250000),
                    roth_balance=float(payload.get("roth_balance") or payload.get("rothBalance") or 75000),
                    match_balance=float(payload.get("match_balance") or payload.get("matchBalance") or 40000),
                    expected_return=float(payload.get("expected_return") or payload.get("expectedReturn") or 0.07),
                    retire_age=int(payload.get("retire_age") or payload.get("retireAge") or 65),
                )
            )
            return
        if method == "POST" and path == "/api/schwab/connect":
            self._json(schwab_authorize_url())
            return
        if method == "POST" and path == "/api/schwab/keys":
            try:
                from paper_trader.schwab_env import merge_modal_credentials
            except ImportError as exc:
                raise ValueError(
                    "This install is missing merge_modal_credentials. "
                    "Extract a fresh Paper-Trader.zip and run FORCE-UPGRADE.bat."
                ) from exc

            # Save App Key / Secret from the Finish box into Documents\\.env
            # so Open Schwab / Save can finish without a separate Notepad step.
            merge_modal_credentials(
                app_key=str(body.get("app_key") or body.get("key") or ""),
                app_secret=str(body.get("app_secret") or body.get("secret") or ""),
            )
            self._json(schwab_connection_status())
            return
        if method == "POST" and path == "/api/schwab/test":
            self._json(schwab_test_connection())
            return
        if method == "POST" and path == "/api/schwab/finish":
            # 2.0.6 path: redirect only. App Key/Secret stay in Documents\\.env.
            # Optional modal keys still accepted when present (older Finish boxes).
            app_key = str(body.get("app_key") or body.get("key") or "").strip()
            app_secret = str(body.get("app_secret") or body.get("secret") or "").strip()
            if app_key or app_secret:
                try:
                    from paper_trader.schwab_env import merge_modal_credentials

                    merge_modal_credentials(app_key=app_key, app_secret=app_secret)
                except ImportError:
                    pass
            schwab_finish_oauth(str(body.get("redirect") or body.get("code") or ""))
            self._json(schwab_connection_status())
            return
        if method == "POST" and path == "/api/schwab/disconnect":
            schwab_disconnect()
            self._json(schwab_connection_status())
            return
        if method == "POST" and path == "/api/schwab/market-data":
            schwab_set_market_data(bool(body.get("enabled")))
            self._json(schwab_connection_status())
            return
        if method == "POST" and path == "/api/schwab/live-trading":
            if body.get("enabled"):
                execution_guard.require_live_mode()
                if self.desk.master_kill_on():
                    raise ValueError("The Master Kill Switch is on. Live stays locked.")
                if self.desk.kill_reason():
                    raise ValueError("The kill switch is on for today. Live stays locked.")
            schwab_set_live_trading(bool(body.get("enabled")), confirmed=body.get("confirmed") is True)
            self._json(schwab_connection_status())
            return
        if method == "GET" and path == "/api/session":
            self._json(session_guard.session_state())
            return
        if method == "GET" and path == "/api/after-hours":
            self._json(self.desk.after_hours_state())
            return
        if method == "GET" and path == "/api/night-futures":
            self._json(self.desk.night_futures_view())
            return
        if method == "GET" and path == "/api/session-price":
            symbol = query.get("symbol") or self.desk.journal.symbol
            self._json(self.desk.session_price(str(symbol)))
            return
        if method == "POST" and path == "/api/after-hours":
            payload = body if isinstance(body, dict) else {}
            self._json(self.desk.set_after_hours(payload.get("enabled") is True))
            return
        if method == "GET" and path == "/api/desk/command":
            self._json(self.desk.command_snapshot())
            return
        if method == "GET" and path == "/api/options/structure":
            self._json(self.desk.options_structure(str(query.get("symbol") or "SPY"), str(query.get("structure") or "LONG_CALL")))
            return
        if method == "GET" and path == "/api/options/scan":
            symbols = [part.strip() for part in str(query.get("symbols") or "SPY").split(",") if part.strip()]
            self._json(self.desk.options_scan(symbols[:32], str(query.get("style") or "AUTO"), str(query.get("right") or "CALL")))
            return
        if method == "GET" and path == "/api/options/book":
            self._json(self.desk.options_book_view())
            return
        if method == "GET" and path == "/api/broker/balance":
            from paper_trader.broker_balance import broker_balance

            paper = view_journal(self.desk.journal)
            self._json(
                broker_balance(
                    str(query.get("provider") or "PAPER"),
                    paper={"equity": paper.get("equity"), "cash": paper.get("cash"), "start": paper.get("start_cash")},
                )
            )
            return
        if method == "GET" and path == "/api/options/chain":
            symbol = str(query.get("symbol") or "SPY").upper()
            try:
                from paper_trader.options_engine import choose_style, rank_contracts, style_window
                from paper_trader.schwab_client import option_chain

                chain = option_chain(symbol)
                requested = str(query.get("style") or "AUTO").strip().upper()
                style = choose_style(requested)
                ranked = rank_contracts(list(chain.get("contracts") or []), style=style)
                if requested not in {"", "AUTO", "AUTO_SELECT"}:
                    dte_lo, dte_hi, _delta_lo, _delta_hi = style_window(style)
                    ranked = [
                        row
                        for row in ranked
                        if row.get("dte") is None or (dte_lo <= float(row.get("dte")) <= dte_hi)
                    ]
                chain["contracts"] = ranked
                scored = [row for row in chain["contracts"] if row.get("score") is not None]
                chain["best_score"] = scored[0].get("score") if scored else None
                chain["style"] = style
                chain["iv_rank"] = None
                self._json(chain)
            except ValueError as exc:
                self._json({"ok": False, "symbol": symbol, "contracts": [], "detail": str(exc)})
            return
        if method == "GET" and path == "/api/schwab/reconcile":
            from paper_trader.schwab_client import reconcile_snapshot

            self._json(reconcile_snapshot())
            return
        if method == "GET" and path == "/api/risk":
            self._json(self.desk.risk_snapshot())
            return
        if method == "POST" and path == "/api/risk/loss":
            pct = risk_manager.save_loss_pct(self.desk.loss_path, body.get("loss_pct"))
            self._json({"ok": True, "loss_pct": pct, "paper_default": True})
            return
        if method == "GET" and path == "/api/alerts":
            self._json({"alerts": alert_dispatcher.recent(), "channels": alert_dispatcher.channel_status(), "paper_only": True})
            return
        if method == "POST" and path == "/api/alerts/test":
            self._json(alert_dispatcher.send_test())
            return
        if method == "POST" and path == "/api/alerts/options":
            text = (
                f"{body.get('symbol') or ''} {body.get('structure') or ''} "
                f"score {body.get('score')} strike {body.get('strike')} "
                f"exp {body.get('expiration')} limit {body.get('limit')} "
                f"vol {body.get('volume')} OI {body.get('open_interest')} "
                f"delta {body.get('delta')} gamma {body.get('gamma')} "
                f"theta {body.get('theta')} vega {body.get('vega')}. "
                "Shadow paper. No order was sent."
            )
            self._json(alert_dispatcher.enqueue("options", {"title": "Options strike", "text": text, "tone": "prespike", "symbol": body.get("symbol")}))
            return
        if method == "GET" and path == "/api/ebook.md":
            self._file_download(Path(__file__).resolve().parents[1] / "docs" / "OPERATOR_EBOOK.md", "text/markdown; charset=utf-8")
            return
        if method == "GET" and path == "/api/ebook.pdf":
            self._file_download(
                Path(__file__).resolve().parents[1] / "docs" / "Institutional_Trading_Bot_Manual.pdf",
                "application/pdf",
                inline=True,
            )
            return
        if method == "GET" and path == "/api/ebook-schwab.pdf":
            self._file_download(
                Path(__file__).resolve().parents[1] / "docs" / "Schwab_Institutional_Bot_Manual.pdf",
                "application/pdf",
            )
            return
        if method == "POST" and path == "/api/paper/halt":
            self._json(self.desk.halt())
            return
        if method == "POST" and path == "/api/options/order":
            self._json(self.desk.options_order(body))
            return
        if method == "POST" and path == "/api/options/cancel":
            self._json(self.desk.options_cancel(body))
            return
        if method == "POST" and path == "/api/options/auto":
            self._json(self.desk.options_auto(body))
            return
        if method == "POST" and path == "/api/paper/reset":
            self._json(self.desk.reset(body))
            return
        if method == "POST" and path == "/api/paper/trade":
            self._json(self.desk.trade(str(body.get("source") or "")))
            return
        if method == "POST" and path == "/api/paper/ticket":
            self._json(self.desk.place(body))
            return
        if method == "POST" and path == "/api/paper/cancel":
            self._json(self.desk.cancel(body))
            return
        if method == "POST" and path == "/api/paper/step":
            self._json(self.desk.step(int(body.get("days", 1))))
            return
        if method == "POST" and path == "/api/paper/run":
            self._json(self.desk.run_rest())
            return
        if method == "POST" and path == "/api/backtest":
            self._json(self.desk.backtest(body))
            return
        if path.startswith("/api/"):
            from paper_trader import ext

            answer = ext.dispatch(self.desk, method, path, query, body)
            if answer is not None:
                self._json(answer)
                return
        self._json({"error": "Not found"}, 404)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > 100_000:
            raise ValueError("Request is too large")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Request must be a JSON object")
        return data

    def _send_bytes(
        self,
        body: bytes,
        content_type: str,
        status: int = 200,
        frame: str = "DENY",
        disposition: str | None = None,
    ) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if disposition:
                self.send_header("Content-Disposition", disposition)
            self._security_headers(frame)
            self.end_headers()
            self.wfile.write(body)
        except Exception as exc:
            if _is_client_gone(exc):
                return
            raise

    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(json_safe(payload), allow_nan=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status)

    def _safe_json(self, payload: dict, status: int = 200) -> None:
        try:
            self._json(payload, status)
        except Exception as exc:
            if _is_client_gone(exc):
                return

    def _security_headers(self, frame: str = "DENY") -> None:
        for name, value in _SECURITY_HEADERS:
            self.send_header(name, frame if name == "X-Frame-Options" else value)

    def _terminal_file(self, path: str) -> None:
        root = Path(__file__).resolve().parents[1] / "web" / "terminal"
        relative = "index.html" if path in {"/terminal", "/terminal/"} else path[len("/terminal/") :]
        target = (root / relative).resolve()
        if root.resolve() not in target.parents and target != root.resolve():
            self._json({"error": "Not found"}, 404)
            return
        if not target.is_file():
            self._json({"error": "Not found"}, 404)
            return
        types = {
            ".html": "text/html; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".svg": "image/svg+xml",
        }
        self._send_bytes(target.read_bytes(), types.get(target.suffix, "application/octet-stream"), frame="SAMEORIGIN")

    def _file_download(self, path: Path, content_type: str, inline: bool = False) -> None:
        if not path.is_file():
            self._json({"error": "Ebook file is not on this desk yet."}, 404)
            return
        disposition = None
        if inline:
            disposition = f'inline; filename="{path.name}"'
        self._send_bytes(path.read_bytes(), content_type, disposition=disposition)

    def _static(self, name: str) -> None:
        body = _STATIC_BYTES.get(name)
        if body is None:
            self._json({"error": "Not found"}, 404)
            return
        self._send_bytes(body, TYPES[name])


def _edge_commands(url: str, platform: str | None = None) -> list[list[str]]:
    system = platform or sys.platform
    commands: list[list[str]] = []
    # Always force a new Edge window so an old 127.0.0.1 tab (2.0.8) is not reused.
    if system == "win32":
        roots = [
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
            os.environ.get("PROGRAMFILES", r"C:\Program Files"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        for root in roots:
            if root:
                exe = os.path.join(root, "Microsoft", "Edge", "Application", "msedge.exe")
                commands.append([exe, "--new-window", url])
        commands.append(["msedge", "--new-window", url])
        commands.append(["cmd", "/c", "start", "", "microsoft-edge:" + url])
        return commands
    for name in ("microsoft-edge", "microsoft-edge-stable", "msedge"):
        commands.append([name, "--new-window", url])
    return commands


def _launch_edge(url: str, commands: list[list[str]], which, popen) -> str:
    import webbrowser

    for command in commands:
        program = command[0]
        named = program in {"msedge", "microsoft-edge", "microsoft-edge-stable"}
        if named and which(program) is None:
            continue
        if not named and program != "cmd" and not os.path.isfile(program):
            continue
        try:
            popen(command, close_fds=True, creationflags=_window_flags(program))
        except (OSError, ValueError):
            continue
        return "Microsoft Edge"
    try:
        webbrowser.open(url)
    except OSError:
        return "the default browser. Microsoft Edge was not found"
    return "the default browser. Microsoft Edge was not found"


def _window_flags(program: str, platform: str | None = None) -> int:
    system = platform or sys.platform
    if system == "win32" and program == "cmd":
        return int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    return 0


def _wait_for_desk(url: str, probe, sleep, tries: int = 25) -> bool:
    health = url.rstrip("/") + "/api/health"
    for _ in range(tries):
        try:
            if probe(health):
                return True
        except OSError:
            pass
        sleep(0.1)
    return False


def open_edge(url: str) -> str:
    return _launch_edge(url, _edge_commands(url), shutil.which, subprocess.Popen)


def _probe_health(url: str) -> bool:
    from urllib.request import urlopen

    with urlopen(url, timeout=0.4) as response:
        return response.status == 200


def _desk_version_on_port(port: int) -> str:
    """Read /api/health version from whatever is already listening (empty if none)."""
    from urllib.request import urlopen

    try:
        with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.5) as response:
            payload = json.loads(response.read().decode("utf-8", errors="ignore") or "{}")
        return str(payload.get("version") or "").strip()
    except Exception:
        return ""


def _kill_listeners_on_port(port: int) -> list[str]:
    """Force-close whatever still holds the desk port so a new seal can bind."""
    killed: list[str] = []
    if os.name != "nt":
        return killed
    try:
        raw = subprocess.check_output(
            ["netstat", "-ano"],
            text=True,
            errors="ignore",
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        return killed
    pids: set[str] = set()
    needle = f":{port}"
    for line in raw.splitlines():
        if needle not in line:
            continue
        upper = line.upper()
        # Kill LISTENING holders and any leftover bound rows for this port.
        if "LISTENING" not in upper and f"0.0.0.0:{port}" not in line and f"127.0.0.1:{port}" not in line:
            continue
        pid = line.split()[-1].strip()
        if pid.isdigit() and int(pid) not in {0, os.getpid()}:
            pids.add(pid)
    for pid in sorted(pids):
        try:
            subprocess.run(
                ["taskkill", "/F", "/PID", pid],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            killed.append(pid)
        except OSError:
            continue
    if killed:
        time.sleep(1.2)
    return killed


def assert_pack_seal(root: Path) -> None:
    """Refuse to serve when Documents web files do not match this package seal."""
    app = root / "web" / "app.js"
    html = root / "web" / "index.html"
    init = root / "paper_trader" / "__init__.py"
    needle = f'const VERSION = "{__version__}"'
    problems: list[str] = []
    if not app.is_file() or needle not in app.read_text(encoding="utf-8", errors="ignore"):
        problems.append(f"web/app.js is not seal {__version__}")
    if not html.is_file() or f'content="{__version__}"' not in html.read_text(encoding="utf-8", errors="ignore"):
        problems.append(f"web/index.html is not seal {__version__}")
    if not init.is_file() or f'__version__ = "{__version__}"' not in init.read_text(encoding="utf-8", errors="ignore"):
        problems.append(f"paper_trader/__init__.py is not seal {__version__}")
    if problems:
        raise RuntimeError(
            "Desk files are mixed (URL seal can lie). "
            + "; ".join(problems)
            + ". Close every Paper Trader window, run FORCE-UPGRADE.bat from a fresh 2.0.11 extract, then Start."
        )


def serve(state_path: Path, port: int = 8765, open_browser: bool = True) -> None:
    root = Path(__file__).resolve().parents[1]
    assert_pack_seal(root)
    learn_path = state_path.with_name("learn_state.json")
    # Always try to clear a stale 2.0.8 (or other) listener before bind.
    held_before = _desk_version_on_port(port)
    if held_before and held_before != __version__:
        print(f"Closing old desk {held_before} on port {port} before starting {__version__}…")
        _kill_listeners_on_port(port)
    server = None
    for attempt in range(5):
        try:
            server = create_server(state_path, port)
            break
        except OSError as exc:
            busy = getattr(exc, "winerror", None) == 10048 or exc.errno in {98, 10048}
            if not busy:
                raise
            held = _desk_version_on_port(port)
            url_busy = f"http://127.0.0.1:{port}/"
            if held == __version__:
                ensure_learner(root, learn_path)
                fresh = f"{url_busy}index.html?v={__version__}&t={int(time.time())}"
                print(f"Paper Trader {__version__} is already open.")
                print(f"Live seal check: {held}")
                if open_browser:
                    print("Opening a NEW Edge window to " + fresh)
                    print("Opening in " + open_edge(fresh) + ".")
                return
            print(
                f"Port {port} still has desk {held or 'unknown'} — closing it so seal {__version__} can open."
            )
            killed = _kill_listeners_on_port(port)
            if not killed and attempt >= 3:
                ensure_learner(root, learn_path)
                print("Could not free the old desk port.")
                print("Close EVERY black Paper Trader cmd window and every Edge tab on 127.0.0.1, then Start again.")
                return
    if server is None:
        raise RuntimeError(f"Could not bind Paper Trader on port {port}")
    ensure_learner(root, learn_path)
    alert_dispatcher.start()
    server.desk.expect_learner = True

    def _reconcile_later() -> None:
        try:
            from paper_trader.schwab_auth import connection_status
            from paper_trader.schwab_client import reconcile_snapshot

            if connection_status().get("connected"):
                reconcile_snapshot()
        except Exception:
            pass

    threading.Thread(target=_reconcile_later, name="schwab-reconcile", daemon=True).start()
    from paper_trader import ext

    ext.start(server.desk)
    try:
        extra = other_copies(Path.home(), root)
    except OSError:
        extra = []
    if extra:
        print("Other Paper Trader folders were found. Nothing was deleted. You can delete them yourself:")
        for folder in extra:
            print("  " + str(folder))
    host, bound = server.server_address[:2]
    stamp = int(time.time())
    url = f"http://{host}:{bound}/index.html?v={__version__}&t={stamp}"
    print(f"Paper Trader {__version__}-AI is running at {url}")
    print("Market quotes. Paper orders only. Leave this window open.")
    print("The score keeps running after this window closes while you are signed in.")
    print("It does not start at sign-in unless you turn that on under Windows extras in the Safe check.")
    worker = threading.Thread(target=server.serve_forever, name="paper-trader-http", daemon=True)
    worker.start()
    # Prove the live port is THIS seal before opening Edge (query string alone is not proof).
    live = ""
    for _ in range(20):
        live = _desk_version_on_port(bound)
        if live == __version__:
            break
        time.sleep(0.1)
    if live != __version__:
        print(f"REFUSING to open Edge — port {bound} reports seal {live or 'unknown'}, expected {__version__}.")
        print("Close all Paper Trader windows and Edge tabs on 127.0.0.1, then Start again.")
        server.shutdown()
        worker.join(2)
        server.server_close()
        return
    print(f"Live seal confirmed: {live}")
    if open_browser and url.startswith("http://127.0.0.1:"):
        if _wait_for_desk(f"http://{host}:{bound}/", _probe_health, time.sleep):
            print("Opening a NEW Edge window. Close any old 127.0.0.1 tab that still says 2.0.8.")
            print("Opening in " + open_edge(url) + ".")
        else:
            print("The desk did not answer. Open " + url + " in Microsoft Edge.")
    try:
        while worker.is_alive():
            worker.join(0.5)
    except KeyboardInterrupt:
        print("\nStopped.")
        server.shutdown()
        worker.join(2)
    finally:
        server.server_close()
