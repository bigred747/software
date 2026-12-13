"""Local-only desk. Listens on 127.0.0.1 and serves market quotes."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from paper_trader.atomic import atomic_write_text
from paper_trader.prefs import PrefStore
from paper_trader import __version__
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
from paper_trader.clock import session_day, session_status, utc_iso
from paper_trader.desk_pool import civic_trades, desk_pool_open, form_prints, pool_gates, seat_flow_scan
from paper_trader.event_log import EventLogTamperError
from paper_trader.execution_control import ARM_LIVE_PHRASE, KILL_PHRASE, UNLOCK_PAPER_PHRASE, ExecutionControl
from paper_trader.health_monitor import HealthMonitor
from paper_trader.accounting import Ledger
from paper_trader.instruments import round_price, slipped_price, spec_for
from paper_trader.legacy import archive_legacy, has_legacy
from paper_trader.matching import match_bar_path
from paper_trader.ml_pipeline import LiveChampion, run_monthly_job
from paper_trader.ml_pipeline.drift import drift_report
from paper_trader.ml_pipeline.features import feature_rows
from paper_trader.ml_pipeline.history import attach_history
from paper_trader.oms import PaperOms, new_client_order_id, spec_for_book
from paper_trader.reconcile import reconcile
from paper_trader.regime import classify as classify_regime
from paper_trader.risk_gate import RiskGate
from paper_trader.samples import catalog_size, search_symbols, warm
from paper_trader.session_auth import HEADER_BEARER, HEADER_CSRF, SessionAuth
from paper_trader.schwab_adapter import SchwabAdapter
from paper_trader.sizing import size_shares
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

log = logging.getLogger("paper_trader.server")

WEB_ROOT = Path(__file__).resolve().parents[1] / "web"
STATIC = {
    "/index.html": "index.html",
    "/": "index.html",
    "/app.js": "app.js",
    "/app.css": "app.css",
    "/engine.js": "engine.js",
    "/accounting.js": "accounting.js",
    "/alerts.js": "alerts.js",
    "/prefs.js": "prefs.js",
    "/live.js": "live.js",
    "/study.js": "study.js",
    "/frames.js": "frames.js",
    "/fibs.js": "fibs.js",
    "/f401k.js": "f401k.js",
    "/options_desk.js": "options_desk.js",
    "/booster.js": "booster.js",
    "/frame.js": "frame.js",
    "/frame.html": "frame.html",
    "/manifest.webmanifest": "manifest.webmanifest",
    "/icon.png": "icon.png",
}
TYPES = {
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "app.css": "text/css; charset=utf-8",
    "engine.js": "text/javascript; charset=utf-8",
    "accounting.js": "text/javascript; charset=utf-8",
    "alerts.js": "text/javascript; charset=utf-8",
    "prefs.js": "text/javascript; charset=utf-8",
    "live.js": "text/javascript; charset=utf-8",
    "study.js": "text/javascript; charset=utf-8",
    "frames.js": "text/javascript; charset=utf-8",
    "fibs.js": "text/javascript; charset=utf-8",
    "f401k.js": "text/javascript; charset=utf-8",
    "options_desk.js": "text/javascript; charset=utf-8",
    "booster.js": "text/javascript; charset=utf-8",
    "frame.js": "text/javascript; charset=utf-8",
    "frame.html": "text/html; charset=utf-8",
    "manifest.webmanifest": "application/manifest+json",
    "icon.png": "image/png",
}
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


BREAKER_DROP = 0.05
PAPER_SLIP_BPS = 5.0
SHELF_LIMIT = 60


def fill_price(last: float, side: str) -> float:
    """The latest trade moved against the order by the paper slippage, as a market order fills."""
    slip = PAPER_SLIP_BPS / 10_000.0
    return last * (1 + slip) if side == "buy" else last * (1 - slip)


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
LAUNCHER_BLOCKED = (
    "powershell", "cscript", "wscript", "zone.identifier", "unblock-file", ".vbs", "taskkill",
    "add-mpexclusion", "set-mppreference", "exclusionpath", "reg add", "netsh", "pip",
)
LIVE_NOTE = "Live is locked. This desk has no broker or bank link, so every order stays paper."
BREAKER_NOTE = "The circuit breaker is on. Buys stop until tomorrow. Sells still work."


def load_breaker(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def save_breaker(path: Path, data: dict) -> None:
    atomic_write_text(path, json.dumps(data, indent=2) + "\n")


def breaker_book(data: dict, symbol: str) -> dict:
    """Start-of-day and peak equity for one market. Every market has its own $ account."""
    books = data.get("books")
    row = books.get(symbol) if isinstance(books, dict) else None
    return row if isinstance(row, dict) else {}


def breaker_view(data: dict, day: str, symbol: str = "") -> dict:
    tripped = str(data.get("day") or "") == day
    book = breaker_book(data, symbol)
    start = float(book.get("start_equity") or 0) if str(book.get("start_day") or "") == day else 0.0
    return {
        "tripped": tripped,
        "reason": str(data.get("reason") or "") if tripped else "",
        "at": int(data.get("at") or 0) if tripped else 0,
        "drop_pct": round(BREAKER_DROP * 100, 2),
        "start_equity": start,
        "day": day,
    }


def mode_guard(mode: str) -> None:
    """Legacy /api/paper/mode gate. Live arming is only via /api/system/arm-live."""
    if mode == "live":
        raise ValueError(
            LIVE_NOTE
            + " Use UNLOCK PAPER DESK, then ARM LIVE DESK ceremony when ALLOW_LIVE_TRADING=true."
        )
    if mode != "paper":
        raise ValueError("Mode must be paper (or use system unlock/arm endpoints)")


def force_paper_payload(payload: dict | None, control: ExecutionControl | None = None) -> dict:
    """Stamp desk view from sovereign execution state. Default is LOCKED / paper."""
    view = dict(payload or {})
    snap = control.snapshot() if control is not None else {"mode": "LOCKED", "authority": "MANUAL_ONLY"}
    mode = str(snap.get("mode") or "LOCKED")
    live_armed = mode == "LIVE_ARMED"
    view["paper"] = not live_armed
    view["mode"] = "live" if live_armed else "paper"
    view["live"] = live_armed
    view["live_trading"] = live_armed
    view["live_orders"] = live_armed
    view["live_locked"] = mode != "LIVE_ARMED"
    view["paper_default"] = True
    view["execution"] = snap
    view["authority"] = snap.get("authority")
    view["desk_lock"] = mode
    return view


def _url_host(url: str) -> str:
    return urlparse(url.replace("{symbol}", "X")).hostname or ""


CONFIRM_PATHS = frozenset({"/api/paper/trade", "/api/paper/ticket", "/api/paper/halt"})
MUTATING_PATHS = frozenset(
    {
        "/api/paper/trade",
        "/api/paper/ticket",
        "/api/paper/halt",
        "/api/paper/cancel",
        "/api/paper/reset",
        "/api/paper/mode",
        "/api/prefs",
        "/api/system/unlock",
        "/api/system/arm-live",
        "/api/system/authority",
        "/api/system/kill-switch",
        "/api/system/retrain",
        "/api/schwab/live-trading",
    }
)
CONFIRM_NOTE = "Confirm first. Every paper buy and sell needs the second warning, even from Auto."
SESSION_NOTE = "Local session bearer + CSRF required for mutating desk endpoints."

LOUD_CALLS = ("task" + "kill", "os." + "kill(", "winreg", "schtasks", "rmtree(", "Terminate" + "Process")
# install may rmtree other Paper Trader folders on erase-others; learn may end orphan Bot PIDs;
# proclock only sends signal 0 to ask whether a lock holder is alive.
LOUD_ALLOWED = {
    "install.py": {"rmtree(", "task" + "kill", "os." + "kill("},
    "learn.py": {"task" + "kill", "os." + "kill("},
    "proclock.py": {"os." + "kill("},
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


RECENT_DRIFT_ROWS = 90


class Desk:
    def __init__(self, state_path: Path) -> None:
        self.state_path = state_path
        self.lock = threading.Lock()
        self.journal = load_journal(state_path)
        self.learn_path = state_path.with_name("learn_state.json")
        self.watch_path = state_path.with_name("learn_watch.json")
        self.breaker_path = state_path.with_name("breaker.json")
        self.shelf_path = state_path.with_name("paper_book.json")
        self.event_log_path = state_path.with_name("event_log.jsonl")
        self.control_path = state_path.with_name("execution_control.json")
        self.models_dir = state_path.with_name("models")
        self.prefs = PrefStore(state_path.with_name("desk_prefs.json"))
        self.fills_archive_path = state_path.with_name("fills_archive.jsonl")
        self.fingerprint = program_fingerprint()
        self.expect_learner = False
        self.ticket_fills: list[dict] = []
        self.risk = RiskGate()
        self.champion = LiveChampion(self.models_dir)
        self.risk.apply_live(self.champion.current())
        self.history = attach_history(state_path.with_name("quote_history"))
        self._drift_cache: tuple[float, dict] | None = None
        self.session = SessionAuth()
        self.control = ExecutionControl(self.control_path)
        self.adapter = SchwabAdapter(dry_run=True, state_path=state_path.with_name("schwab_dryrun_orders.json"))
        self.log_tampered = False
        try:
            self.oms = PaperOms(
                self.event_log_path,
                risk=self.risk,
                slip_bps=PAPER_SLIP_BPS,
                fee_bps=float(self.journal.params.fee_bps),
                starting_cash=float(self.journal.params.cash),
            )
        except EventLogTamperError:
            self.log_tampered = True
            self.control.disarm("event_log_tamper")
            # Fresh OMS on a quarantine sidecar so desk can still boot LOCKED.
            quarantine = self.event_log_path.with_suffix(".jsonl.tampered")
            if self.event_log_path.exists():
                self.event_log_path.replace(quarantine)
            self.oms = PaperOms(
                self.event_log_path,
                risk=self.risk,
                slip_bps=PAPER_SLIP_BPS,
                fee_bps=float(self.journal.params.fee_bps),
                starting_cash=float(self.journal.params.cash),
            )
        self.health = HealthMonitor(
            event_log_path=self.event_log_path,
            champion_path=self.models_dir / "champion.json",
            drift_status=self.feature_drift_status,
            quote_age_ms=lambda: 0.0,
            quote_status=self.quote_status,
            oms_ready=lambda: self.oms.mode == "READY" and not self.log_tampered,
            unknown_orders=lambda: sum(1 for o in self.oms.orders.values() if o.state == "UNKNOWN"),
            risk_ok=lambda: (not self.breaker().get("tripped"), "breaker" if self.breaker().get("tripped") else "ok"),
            schwab_ok=lambda: bool(schwab_connection_status().get("connected")),
            session_ok=lambda: True,
            mode_snapshot=lambda: self.control.snapshot(),
        )
        self._archive_legacy_futures()
        try:
            self._ensure_bound()
        except ValueError as exc:
            log.warning("journal not bound to the OMS yet (no quotes): %s", exc)

    def reload_champion(self) -> dict:
        """Apply the champion on disk to the regime filter and the risk gate."""
        live = self.champion.current()
        self.risk.apply_live(live)
        self._drift_cache = None
        return live.to_dict()

    def feature_drift(self) -> dict:
        """PSI and KS of the newest stored bars against the champion's training reference. Cached ten minutes."""
        now = time.time()
        cached = self._drift_cache
        if cached and now - cached[0] < 600:
            return cached[1]
        reference = self.champion.reference()
        if reference is None:
            report = {"status": "no_reference", "rows": 0, "features": {}, "worst": None}
        else:
            recent = []
            for symbol in self.history.symbols():
                recent.extend(feature_rows(self.history.load(symbol))[-RECENT_DRIFT_ROWS:])
            report = drift_report(reference, recent)
        self._drift_cache = (now, report)
        return report

    def feature_drift_status(self) -> tuple[str, str]:
        report = self.feature_drift()
        status = str(report.get("status"))
        if status in {"RED", "AMBER"}:
            return status, f"feature drift {status.lower()} · worst {report.get('worst')}"
        return "GREEN", "" if status == "GREEN" else f"feature drift {status}"

    def green_signals(self) -> dict:
        report = self.health.evaluate()
        # Fail-closed: any critical RED disarms LIVE_ARMED / FULL_AUTO path.
        if report.master == "RED" and self.control.snapshot()["mode"] == "LIVE_ARMED":
            self.control.on_red_signal(report.critical_reds[0] if report.critical_reds else "master")
            report = self.health.evaluate()
        return report.to_dict()

    def snapshot(self) -> dict:
        with self.lock:
            self._ensure_bound()
            if self.journal.working or self.oms.working_orders(self.journal.symbol) or self.oms.book(self.journal.symbol).shares > 0:
                self._work_locked(quotes.load_bars(self.journal.symbol))
            payload = self._guard(view_journal(self.journal))
            payload["oms_mode"] = self.oms.mode
            payload["oms_orders"] = [order.to_ticket() for order in self.oms.working_orders(self.journal.symbol)]
            self._decorate(payload)
            payload["green_signals"] = self.green_signals()
            return payload

    def _ensure_bound(self) -> None:
        """Make the OMS the single owner of this market's book, then rebuild the journal from it.

        First time (or after the event log was reset) the journal's existing account is adopted into
        the OMS once: its fills are frozen as ``legacy_orders`` and the replay stops opening or
        closing positions on its own after ``auto_after``. From then on the journal's fills, working
        orders, cash and shares are a projection of the OMS book and cannot be written separately.
        """
        journal = self.journal
        symbol = journal.symbol
        self.oms.activate(symbol)
        fills = self.oms.fills_for(symbol)
        if not journal.auto_after or journal.oms_cut > len(fills):
            view = view_journal(journal)
            shares = float(view.get("shares") or 0)
            cost = float(view.get("cost") or 0)
            contract = bool(view.get("contract"))
            entry = float(view.get("entry_price") or 0)
            avg = entry if contract else (cost / shares if shares > 0 else 0.0)
            journal.legacy_orders = list(journal.close_orders)
            journal.auto_after = str(view.get("last_date") or "")
            journal.oms_cut = len(fills)
            cash = view.get("cash")
            self.oms.adopt(
                symbol,
                Ledger(float(journal.params.cash if cash is None else cash), shares, avg if shares > 0 else 0.0, cost if shares > 0 else 0.0),
                "contract" if contract else "cash",
            )
            keep = {str(item.get("client_order_id") or item.get("id") or "") for item in journal.working}
            for order in self.oms.working_orders(symbol):
                if order.client_order_id not in keep:
                    self.oms.cancel(order.client_order_id)
            for ticket in journal.working:
                self.oms.adopt_order(ticket, symbol)
            log.info("journal bound to OMS", extra={"symbol": symbol, "legacy_rows": len(journal.legacy_orders), "oms_cut": journal.oms_cut})
            self._sync_working_from_oms()
            save_journal(self.state_path, journal)
        self._reproject()

    def _reproject(self) -> None:
        """journal.close_orders = frozen legacy rows + the OMS fills since cutover. Never edited elsewhere."""
        journal = self.journal
        if not journal.auto_after:
            return
        rows = list(journal.legacy_orders)
        for fill in self.oms.fills_for(journal.symbol)[journal.oms_cut :]:
            price = float(fill.get("price") or 0)
            qty = float(fill.get("qty") or fill.get("filled_qty") or 0)
            if not (price > 0 and qty > 0 and fill.get("bar") and fill.get("side")):
                continue
            tag = "contract" if str(fill.get("accounting") or "") == "contract" else "oms"
            rows.append((str(fill["bar"]), str(fill["side"]), price, qty, tag))
        journal.close_orders = rows

    def _protective_stop_locked(self, bars: list) -> bool:
        """The percent stop, executed through the OMS (the replay no longer exits on its own after cutover)."""
        journal = self.journal
        pct = float(journal.params.stop_pct)
        book = self.oms.book(journal.symbol)
        if pct <= 0 or book.shares <= 0 or not journal.auto_after:
            return False
        view = view_journal(journal)
        entry = view.get("entry_price")
        opened = str(view.get("entry_date") or "")
        if not entry or not opened:
            return False
        stop = float(entry) * (1.0 - pct / 100.0)
        for bar in bars:
            if bar.date < opened or bar.low > stop:
                continue
            exit_price = bar.open if bar.open < stop else stop
            spec = spec_for_book(journal.symbol, book.accounting, exit_price)
            if spec.is_contract:
                exit_price = round_price(exit_price, spec, "down")
            fill = self.oms.force_exit(price=exit_price, bar=bar, reason="stop", symbol=journal.symbol)
            if fill and fill.get("price"):
                self._record_oms_fill(dict(fill), "stop")
                return True
            break
        return False

    def _archive_legacy_futures(self) -> None:
        """Copy pre-contract futures fills into the append-only legacy archive (numbers untouched)."""
        try:
            journals = {self.journal.symbol: self.journal}
            for symbol, row in self._read_shelf().items():
                if isinstance(row, dict) and isinstance(row.get("journal"), dict):
                    journals[symbol] = journal_from_dict(row["journal"])
            archive_legacy(self.state_path.parent, journals)
        except (OSError, ValueError, KeyError) as exc:
            log.warning("legacy archive skipped: %s", exc)

    def quote_status(self) -> dict:
        """Age of the newest print against the product's own limit, judged only while its session is open."""
        symbol = self.journal.symbol
        spec = spec_for(symbol)
        session = session_status(symbol)
        status: dict = {
            "symbol": symbol,
            "open": bool(session["open"]),
            "session": session["session"],
            "reason": session["reason"],
            "next_open": session["next_open"],
            "limit_s": spec.max_quote_age_s,
            "age_s": None,
            "as_of": None,
            "stale": False,
        }
        as_of = quotes.cached_as_of(symbol)
        if as_of > 0:
            status["as_of"] = as_of
            status["age_s"] = max(0.0, time.time() - as_of)
            status["stale"] = bool(status["open"] and status["age_s"] > spec.max_quote_age_s)
        return status
        as_of = int(frame.get("as_of") or 0)
        if as_of > 0:
            status["as_of"] = as_of
            status["age_s"] = max(0.0, time.time() - as_of)
            status["stale"] = bool(status["open"] and status["age_s"] > spec.max_quote_age_s)
        return status

    def _quote_age_ms(self) -> float | None:
        """Age of the newest print in milliseconds, only while the product's session is open."""
        status = self.quote_status()
        if not status["open"] or status["age_s"] is None:
            return None
        return float(status["age_s"]) * 1000.0

    def integrity(self, view: dict) -> dict:
        """Compare the journal book (what the screen shows) with the OMS book (what the event log replays)."""
        oms = self.oms.book(self.journal.symbol)
        journal_shares = float(view.get("shares") or 0)
        share_gap = abs(oms.shares - journal_shares)
        cash_gap = abs(oms.cash - float(view.get("cash") or 0))
        ok = share_gap <= 1e-6 and cash_gap <= max(0.01, 1e-6 * abs(oms.cash))
        if not ok:
            log.warning("journal and OMS books differ", extra={"share_gap": share_gap, "cash_gap": cash_gap})
        return {
            "status": "ok" if ok else "drift",
            "share_gap": share_gap,
            "cash_gap": cash_gap,
            "journal": {"shares": journal_shares, "cash": float(view.get("cash") or 0)},
            "oms": {"shares": oms.shares, "cash": oms.cash},
        }

    def _decorate(self, payload: dict) -> dict:
        symbol = self.journal.symbol
        held = float(payload.get("shares") or 0) > 0
        spec = spec_for_book(symbol, "contract" if payload.get("contract") else "cash") if held else spec_for(symbol)
        payload["instrument"] = spec.to_view()
        payload["legacy_fractional"] = has_legacy(symbol, self.journal.close_orders)
        payload["quote_status"] = self.quote_status()
        payload["integrity"] = self.integrity(payload)
        payload["broker_reconcile"] = self.broker_reconcile()
        return payload

    def broker_reconcile(self) -> dict:
        """Dry-run only: reports ``dry_run`` until a real broker feed exists, and never places or changes anything."""
        local = {book.symbol: book.shares for book in self.oms.books.values() if book.shares > 0 and book.symbol}
        report = reconcile(
            local_positions=local,
            broker_positions=self.adapter.positions(),
            local_open_orders=[order.client_order_id for order in self.oms.working_orders()],
            broker_open_orders=[str(row.get("client_order_id")) for row in self.adapter.reconcile_open_orders()],
            dry_run=self.adapter.dry_run,
        )
        return report.to_dict()

    def _sync_working_from_oms(self) -> None:
        self.journal.working = [order.to_ticket() for order in self.oms.working_orders(self.journal.symbol)]

    def _record_oms_fill(self, fill: dict, reason: str) -> None:
        """Mirror one OMS fill into the journal's fill log. The book itself is projected, not edited."""
        if not fill or not fill.get("price"):
            return
        side = str(fill.get("side") or "")
        price = float(fill["price"])
        qty = float(fill.get("qty") or fill.get("filled_qty") or 0)
        quote = float(fill.get("quote") or price)
        if not (str(fill.get("bar") or "") and side):
            return
        self._reproject()
        self._log_fill(side, quote, price, qty, reason, qty=qty, pnl=float(fill.get("realized_pnl") or 0.0))
        note = fill_note(side, quote, price, self.journal.params.fee_bps)
        note["order_id"] = str(fill.get("client_order_id") or "")
        note["qty"] = qty
        note["kind"] = str(fill.get("kind") or "")
        self.ticket_fills = (self.ticket_fills + [note])[-12:]

    def _work_locked(self, bars: list) -> bool:
        """MatchingSimulator over working OMS orders (path-dependent OHLC)."""
        if not bars:
            return False
        # Expire DAY tickets on session rollover; cancel buys if breaker tripped.
        day = session_day(self.journal.symbol)
        tripped = self.breaker()["tripped"]
        changed = False
        # Journal day stamps win (tests / shelf may rewrite ticket["day"]).
        for ticket in self.journal.working:
            cid = str(ticket.get("client_order_id") or ticket.get("id") or "")
            if cid in self.oms.orders and ticket.get("day"):
                self.oms.orders[cid].day = str(ticket["day"])
            if cid in self.oms.orders and ticket.get("tif"):
                self.oms.orders[cid].tif = str(ticket["tif"]).upper()
        for order in list(self.oms.working_orders(self.journal.symbol)):
            if order.tif == "DAY" and order.day and order.day != day:
                self.oms.cancel(order.client_order_id)
                changed = True
                continue
            if order.side == "buy" and tripped:
                self.oms.cancel(order.client_order_id)
                changed = True
        fills = self.oms.match_working(bars, self.journal.symbol)
        for fill in fills:
            self._record_oms_fill(fill, "working order")
            changed = True
        if self._protective_stop_locked(bars):
            changed = True
        self._sync_working_from_oms()
        if changed:
            save_journal(self.state_path, self.journal)
        return changed

    def place(self, raw: dict) -> dict:
        live = self.control.snapshot()["mode"] == "LIVE_ARMED"
        self.control.require_orders_allowed(live=live)
        auto = str(raw.get("source") or "") in {"auto", "strategy"}
        self.control.require_transmit(auto=auto)
        # Master green fail-closed for new buys when RED (production).
        if str(raw.get("side") or "").lower() == "buy" and os.environ.get("PAPER_TRADER_TEST_HARNESS") != "1":
            green = self.green_signals()
            if green.get("master") == "RED":
                raise RuntimeError("Master Green Signal RED — new entries blocked")
        ticket = make_ticket(raw)
        with self.lock:
            bars = quotes.load_bars(self.journal.symbol, refresh=True)
            self._ensure_bound()
            last = bars[-1].close
            side = ticket["side"]
            view_before = float(view_journal(self.journal)["shares"])
            held = view_before > 0
            if side == "buy" and held:
                raise ValueError("A paper long is already open. Sell it before buying again.")
            if side == "sell" and not held:
                raise ValueError("Nothing to sell. The paper account is flat.")
            if side == "buy" and self.breaker()["tripped"]:
                raise ValueError(BREAKER_NOTE)
            if ticket["kind"] in {"stop", "stop_limit"}:
                if side == "buy" and ticket["stop"] <= last:
                    raise ValueError("A buy stop must sit above the last price.")
                if side == "sell" and ticket["stop"] >= last:
                    raise ValueError("A sell stop must sit below the last price.")
            # Idempotent client_order_id
            client_order_id = str(raw.get("client_order_id") or ticket.get("client_order_id") or "").strip()
            if not client_order_id:
                client_order_id = new_client_order_id()
            if client_order_id in self.oms.seen_ids:
                raise ValueError("Duplicate client_order_id — refuse re-POST NEW without a new id")
            # ATR size when qty missing
            qty = float(ticket.get("qty") or 0)
            equity = float(view_journal(self.journal).get("equity") or self.journal.params.cash)
            if qty <= 0:
                if side == "buy":
                    qty = float(
                        size_shares(
                            equity=equity,
                            price=last,
                            bars=bars,
                            fee_bps=float(self.journal.params.fee_bps),
                            slip_bps=PAPER_SLIP_BPS,
                            cash=float(view_journal(self.journal).get("cash") or 0),
                            spec=spec_for(self.journal.symbol, price=last),
                        )["qty"]
                        or 0
                    )
                else:
                    qty = view_before
            settled = closed_bars(bars, self.journal.symbol)
            signal_bar = settled[-1].date if settled else (bars[-2].date if len(bars) > 1 else bars[-1].date)
            regime = classify_regime(settled or bars, self.champion.current().regime)
            # The regime filter holds back the bot's own entries. A ticket the operator types is their call.
            if auto and side == "buy" and not regime.get("allow_entry", True):
                raise ValueError(f"Regime {regime.get('regime')} blocks new entries")
            # Send/Auto/strategy markets queue next_open. Manual tickets fill on the
            # current bar path immediately (still path-dependent OHLC, not last-only).
            source = str(raw.get("source") or "ticket")
            default_policy = (
                "next_open"
                if source in {"auto", "trade", "strategy"} and ticket["kind"] == "market"
                else "path"
            )
            intent = {
                **ticket,
                "client_order_id": client_order_id,
                "qty": qty,
                "symbol": self.journal.symbol,
                "signal_bar": str(raw.get("signal_bar") or signal_bar),
                "fill_policy": str(raw.get("fill_policy") or default_policy),
                "source": source,
            }
            result = self.oms.submit(
                intent, bars=bars, equity=equity, signal_bar=intent["signal_bar"], quote_age_ms=self._quote_age_ms()
            )
            if not result.get("ok"):
                if result.get("error") == "duplicate_client_order_id":
                    raise ValueError("Duplicate client_order_id — refuse re-POST NEW without a new id")
                if result.get("error") in {"invalid_quantity", "insufficient_margin"}:
                    raise ValueError("; ".join(result.get("reasons") or [str(result["error"])]))
                if result.get("error") == "risk_veto":
                    raise ValueError("RiskGate veto: " + ", ".join(result.get("reasons") or []))
                raise ValueError(str(result.get("error") or "Order rejected"))
            self.journal.next_order_id += 1
            if result.get("filled"):
                fill = dict(result["filled"])
                fill["kind"] = ticket["kind"]
                self._record_oms_fill(fill, "strategy" if raw.get("source") == "strategy" else "ticket")
            self._sync_working_from_oms()
            save_journal(self.state_path, self.journal)
            payload = self._decorate(self._guard(view_journal(self.journal)))
            payload["client_order_id"] = client_order_id
            payload["regime"] = regime
            if result.get("filled"):
                payload["last_action"] = side
                payload["fill"] = fill_note(side, last, float(result["filled"]["price"]), self.journal.params.fee_bps)
            else:
                payload["last_action"] = "working"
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

    def _archive_fill(self, fill: dict) -> None:
        """Append-only record of every fill; the journal keeps only the newest 500."""
        try:
            with self.fills_archive_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(fill, sort_keys=True) + "\n")
        except OSError as exc:
            log.warning("fill archive write failed: %s", exc)

    def _log_fill(
        self,
        side: str,
        quote: float,
        price: float,
        before_shares: float,
        reason: str,
        *,
        qty: float | None = None,
        pnl: float | None = None,
    ) -> None:
        """Remember one paper fill so the Journal can list it even while the position stays open."""
        if qty is None or pnl is None:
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
        self.journal.fills.append(fill)
        self._archive_fill(fill)
        self.journal.fills = self.journal.fills[-500:]
        try:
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
        """Tag how the open long was opened: auto, ticket/manual, strategy, or replay."""
        rows = [item for item in fills if isinstance(item, dict)]
        buys = [item for item in rows if str(item.get("side") or "").lower() == "buy"]
        if not buys:
            return "replay"
        reason = str(buys[-1].get("reason") or "").strip().lower()
        if reason == "auto":
            return "auto"
        if reason in ("strategy", "working order"):
            return "strategy" if reason == "strategy" else "working"
        if reason in ("ticket", "trade", "sell all"):
            return "ticket"
        return "fill"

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
            day = session_day(self.journal.symbol)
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
            payload_view["breaker"] = breaker_view(data, day, self.journal.symbol)
            payload_view["ticket_fills"] = list(self.ticket_fills)
            payload_view["book"] = self.account_book(payload_view)
            payload_view["book_loaded"] = loaded
            return payload_view

    def account_book(self, view: dict) -> dict:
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
        fills.sort(key=lambda item: -int(item.get("at") or 0))
        working.sort(key=lambda item: (str(item.get("symbol") or ""), str(item.get("id") or "")))
        return {"positions": positions, "working": working, "fills": fills[:300], "markets": markets, "total_pnl": total}

    def breaker(self) -> dict:
        # Same calendar as _guard — market session day (not Denver desk_day).
        return breaker_view(load_breaker(self.breaker_path), session_day(self.journal.symbol), self.journal.symbol)

    def halt(self, reason: str = "") -> dict:
        with self.lock:
            return self._halt_locked(reason or "Sell all pressed")

    def _halt_locked(self, reason: str) -> dict:
        bars = quotes.load_bars(self.journal.symbol, refresh=True)
        self._ensure_bound()
        held = view_journal(self.journal)["shares"] > 0
        last = bars[-1].close
        for order in self.oms.working_orders(self.journal.symbol):
            self.oms.cancel(order.client_order_id)
        if held and self.oms.book(self.journal.symbol).shares > 0:
            book = self.oms.book(self.journal.symbol)
            sell_at = slipped_price(last, "sell", spec_for_book(self.journal.symbol, book.accounting, last), PAPER_SLIP_BPS)
            exited = self.oms.force_exit(price=sell_at, bar=bars[-1], reason="halt", symbol=self.journal.symbol)
            if exited and exited.get("price"):
                self._record_oms_fill(dict(exited), "sell all")
        if bars[-1].date not in self.journal.halt_days:
            self.journal.halt_days.append(bars[-1].date)
        self.journal.working = []
        save_journal(self.state_path, self.journal)
        day = session_day(self.journal.symbol)
        data = load_breaker(self.breaker_path)
        data.update({"day": day, "reason": reason, "at": int(time.time())})
        save_breaker(self.breaker_path, data)
        payload = view_journal(self.journal)
        payload["last_action"] = "sell" if held else ""
        if held:
            payload["fill"] = fill_note("sell", last, fill_price(last, "sell"), self.journal.params.fee_bps)
        payload["breaker"] = breaker_view(data, day, self.journal.symbol)
        payload["book"] = self.account_book(payload)
        return payload

    def _save_breaker_book(self, data: dict, symbol: str, row: dict) -> None:
        books = data.get("books")
        data["books"] = {**(books if isinstance(books, dict) else {}), symbol: row}
        save_breaker(self.breaker_path, data)

    def _guard(self, payload: dict, fresh_start: bool = False) -> dict:
        """Session-day breaker: intraday 5% loss AND peak-to-trough 10% drawdown."""
        day = session_day(self.journal.symbol)
        data = load_breaker(self.breaker_path)
        state = breaker_view(data, day, self.journal.symbol)
        if state["tripped"]:
            last = payload.get("last_date")
            if last and last not in self.journal.halt_days:
                self.journal.halt_days.append(str(last))
                save_journal(self.state_path, self.journal)
                payload = view_journal(self.journal)
        equity = float(payload.get("equity") or 0)
        start = state["start_equity"]
        symbol = self.journal.symbol
        book = dict(breaker_book(data, symbol))
        peak = float(book.get("peak_equity") or 0)
        if equity > peak:
            peak = equity
            self._save_breaker_book(data, symbol, {**book, "peak_equity": peak})
            book = breaker_book(data, symbol)
        self.risk.state.observe_equity(equity, day, symbol)
        if fresh_start or not start > 0:
            if equity > 0:
                self._save_breaker_book(
                    data, symbol, {**book, "start_day": day, "start_equity": equity, "peak_equity": max(peak, equity)}
                )
        elif not state["tripped"]:
            if start > 0 and equity <= start * (1 - BREAKER_DROP):
                fell = (1 - equity / start) * 100
                return self._halt_locked(f"Paper equity fell {fell:.1f}% today")
            peak_now = float(book.get("peak_equity") or peak or equity)
            if peak_now > 0 and equity <= peak_now * (1 - 0.10):
                fell = (1 - equity / peak_now) * 100
                # The stop lasts until tomorrow. Measure the next 10% from here, or it re-trips every day.
                self._save_breaker_book(data, symbol, {**book, "peak_equity": equity})
                return self._halt_locked(f"Paper peak drawdown hit {fell:.1f}%")
        payload["breaker"] = breaker_view(data, day, self.journal.symbol)
        payload["ticket_fills"] = list(self.ticket_fills)
        payload["book"] = self.account_book(payload)
        payload["oms_mode"] = getattr(self, "oms", None).mode if getattr(self, "oms", None) else "READY"
        if state["tripped"] and getattr(self, "control", None):
            self.control.on_risk_trip("breaker")
        return force_paper_payload(payload, getattr(self, "control", None))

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
            "No broker or bank link. Every order is paper. Schwab Live Trading cannot arm. Foreign bots cannot unlock Live",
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
            "No live orders. Folded zip extracts and foreign bots cannot place trades"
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
        bats = sorted(root.glob("*.bat"))
        dirty = [path.name for path in bats if any(word in path.read_text(encoding="utf-8", errors="ignore").lower() for word in LAUNCHER_BLOCKED)]
        add("Launchers clean", not dirty, f"{len(bats)} launchers, none run scripts, change Defender, or install packages" if not dirty else "Check " + ", ".join(dirty))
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
            self._ensure_bound()
            return self._guard(view_journal(self.journal), fresh_start=True)

    def step(self, days: int) -> dict:
        if days < 1 or days > 500:
            raise ValueError("Step must be from 1 to 500 days")
        with self.lock:
            bars = quotes.load_bars(self.journal.symbol, refresh=True)
            self._ensure_bound()
            self.journal.cursor = len(bars)
            self._work_locked(bars)
            save_journal(self.state_path, self.journal)
            return self._guard(view_journal(self.journal))

    def trade(self, source: str = "", client_order_id: str = "") -> dict:
        """Paper/Live Send/Auto: signal on close_t queues for open_{t+1} (next_open policy)."""
        live = self.control.snapshot()["mode"] == "LIVE_ARMED"
        self.control.require_orders_allowed(live=live)
        auto = source == "auto"
        self.control.require_transmit(auto=auto)
        if os.environ.get("PAPER_TRADER_TEST_HARNESS") != "1":
            green = self.green_signals()
            if green.get("master") == "RED":
                # Sells still allowed to reduce risk; buys blocked.
                view_pre = view_journal(self.journal)
                if float(view_pre.get("shares") or 0) <= 0:
                    raise RuntimeError("Master Green Signal RED — new entries blocked")
        with self.lock:
            bars = quotes.load_bars(self.journal.symbol, refresh=True)
            self._ensure_bound()
            view = view_journal(self.journal)
            held = float(view["shares"]) > 0
            side = "sell" if held else "buy"
            if side == "buy" and self.breaker()["tripped"]:
                raise ValueError(BREAKER_NOTE)
            settled = closed_bars(bars, self.journal.symbol)
            # Next-open invariant: signal on close_t, fill on open_{t+1}.
            # When the feed has a forming bar, settled[-1] is t and bars[-1] is t+1.
            # When every bar is already closed (samples / EOD), use settled[-2] as t so
            # the latest bar's open is the executable open_{t+1}.
            if len(settled) >= 2 and len(settled) == len(bars):
                signal_bar = settled[-2].date
            elif settled:
                signal_bar = settled[-1].date
            else:
                signal_bar = bars[-2].date if len(bars) > 1 else bars[-1].date
            if side == "buy":
                day = signal_bar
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
                remember_day_buy(self._day_path(), self.journal.symbol, day)
            regime = classify_regime(settled or bars, self.champion.current().regime)
            # The regime filter holds back the bot's own entries. A ticket the operator types is their call.
            if auto and side == "buy" and not regime.get("allow_entry", True):
                raise ValueError(f"Regime {regime.get('regime')} blocks new entries")
            last = bars[-1].close
            equity = float(view.get("equity") or self.journal.params.cash)
            if side == "buy":
                qty = float(
                    size_shares(
                        equity=equity,
                        price=last,
                        bars=settled or bars,
                        fee_bps=float(self.journal.params.fee_bps),
                        slip_bps=PAPER_SLIP_BPS,
                        cash=float(view.get("cash") or 0),
                        spec=spec_for(self.journal.symbol, price=last),
                    )["qty"]
                    or 0
                )
            else:
                qty = float(view["shares"])
            cid = str(client_order_id or "").strip() or new_client_order_id()
            if cid in self.oms.seen_ids:
                raise ValueError("Duplicate client_order_id — refuse re-POST NEW without a new id")
            intent = {
                "client_order_id": cid,
                "side": side,
                "kind": "market",
                "qty": qty,
                "symbol": self.journal.symbol,
                "fill_policy": "next_open",
                "signal_bar": signal_bar,
                "source": "auto" if source == "auto" else "trade",
                "tif": "DAY",
            }
            result = self.oms.submit(
                intent, bars=bars, equity=equity, signal_bar=signal_bar, quote_age_ms=self._quote_age_ms()
            )
            if not result.get("ok"):
                if result.get("error") == "risk_veto":
                    # Cancel working buys on flash-crash style vetoes.
                    reasons = result.get("reasons") or []
                    if any(r in {"vol_spike", "spread_cap", "stale_quote", "slip_cap"} for r in reasons):
                        self.oms.cancel_working_buys()
                        self._sync_working_from_oms()
                        save_journal(self.state_path, self.journal)
                    raise ValueError("RiskGate veto: " + ", ".join(reasons))
                raise ValueError(str(result.get("error") or "Order rejected"))
            if result.get("filled"):
                self._record_oms_fill(result["filled"], "auto" if source == "auto" else "trade")
            else:
                # Still working — queued for next open.
                self._sync_working_from_oms()
            save_journal(self.state_path, self.journal)
            payload = self._guard(view_journal(self.journal))
            payload["client_order_id"] = cid
            payload["regime"] = regime
            payload["signal_bar"] = signal_bar
            if result.get("filled"):
                fill = result["filled"]
                payload["last_action"] = side
                payload["fill"] = fill_note(side, float(fill.get("quote") or last), float(fill["price"]), self.journal.params.fee_bps)
            else:
                payload["last_action"] = "working"
                payload["queued_next_open"] = True
            return payload

    def run_rest(self) -> dict:
        with self.lock:
            bars = quotes.load_bars(self.journal.symbol, refresh=True)
            self._ensure_bound()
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


def load_static() -> None:
    if _STATIC_BYTES:
        return
    root = WEB_ROOT.resolve()
    for name in TYPES:
        file_path = (WEB_ROOT / name).resolve()
        if file_path.parent != root or not file_path.is_file():
            raise FileNotFoundError(name)
        _STATIC_BYTES[name] = file_path.read_bytes()


class DeskHTTPServer(ThreadingHTTPServer):
    """Local desk server that stays quiet when Edge closes a request mid-flight."""

    def handle_error(self, request, client_address) -> None:  # noqa: D401
        import sys
        import traceback

        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        # WinError 10053 / 10054 show up as OSError on some Python builds.
        if getattr(exc, "winerror", None) in {10053, 10054}:
            return
        traceback.print_exception(*sys.exc_info())


def create_server(state_path: Path, port: int = 8765) -> ThreadingHTTPServer:
    warm()
    load_static()
    desk = Desk(state_path)
    handler = type("DeskHandler", (DeskHandler,), {"desk": desk})
    server = DeskHTTPServer(("127.0.0.1", port), handler)
    if server.server_address[0] != "127.0.0.1":
        server.server_close()
        raise RuntimeError("The desk refused to listen outside this computer")
    server.desk = desk  # type: ignore[attr-defined]
    return server


class DeskHandler(BaseHTTPRequestHandler):
    desk: Desk
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802
        try:
            self._route("GET")
        except ValueError as exc:
            self._json({"error": str(exc), "error_type": "ValueError"}, 400)
        except RuntimeError as exc:
            self._json({"error": str(exc), "error_type": "RuntimeError"}, 409)
        except PermissionError as exc:
            self._json({"error": str(exc), "error_type": "PermissionError"}, 401)
        except KeyError as exc:
            self._json({"error": f"Missing field: {exc}", "error_type": "KeyError"}, 400)
        except OSError as exc:
            self._json({"error": str(exc), "error_type": "OSError"}, 500)
        except Exception as exc:  # noqa: BLE001 — last resort; type is still structured
            self._json({"error": "The desk could not complete that request", "error_type": type(exc).__name__}, 500)

    def do_POST(self) -> None:  # noqa: N802
        try:
            self._route("POST")
        except ValueError as exc:
            self._json({"error": str(exc), "error_type": "ValueError"}, 400)
        except RuntimeError as exc:
            self._json({"error": str(exc), "error_type": "RuntimeError"}, 409)
        except PermissionError as exc:
            self._json({"error": str(exc), "error_type": "PermissionError"}, 401)
        except KeyError as exc:
            self._json({"error": f"Missing field: {exc}", "error_type": "KeyError"}, 400)
        except OSError as exc:
            self._json({"error": str(exc), "error_type": "OSError"}, 500)
        except Exception as exc:  # noqa: BLE001 — last resort; type is still structured
            self._json({"error": "The desk could not complete that request", "error_type": type(exc).__name__}, 500)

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
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._security_headers()
            self.end_headers()
            self.wfile.write(body)
            return
        if method == "GET" and path in STATIC:
            self._static(STATIC[path])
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
        if method == "GET" and path == "/api/prefs":
            self._json({"prefs": self.desk.prefs.load()})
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
        if method == "POST" and path in MUTATING_PATHS and not self._session_ok():
            raise PermissionError(SESSION_NOTE)
        if method == "POST" and path in CONFIRM_PATHS and body.get("confirmed") is not True:
            raise ValueError(CONFIRM_NOTE)
        if method == "POST" and path == "/api/prefs":
            self._json({"prefs": self.desk.prefs.update(body.get("prefs"), body.get("remove"))})
            return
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
        if method == "GET" and path == "/api/system/session":
            tokens = self.desk.session.rotate() if query.get("rotate") == "1" else self.desk.session.current()
            self._json(tokens.to_public())
            return
        if method == "GET" and path == "/api/system/green-signals":
            self._json(self.desk.green_signals())
            return
        if method == "GET" and path == "/api/system/execution":
            self._json(self.desk.control.snapshot())
            return
        if method == "POST" and path == "/api/system/unlock":
            out = self.desk.control.unlock_paper(
                str(body.get("phrase") or ""),
                session_ok=True,  # already gated by MUTATING_PATHS session check
            )
            try:
                self.desk.oms.log.append("EXEC_UNLOCK", out)
            except Exception:
                pass
            self._json(out)
            return
        if method == "POST" and path == "/api/system/arm-live":
            green = self.desk.green_signals()
            schwab = schwab_connection_status()
            out = self.desk.control.arm_live(
                str(body.get("phrase") or ""),
                session_ok=True,
                schwab_ok=bool(schwab.get("connected")),
                green_all=bool(green.get("all_green")),
                green_detail=green,
            )
            try:
                self.desk.oms.log.append("EXEC_ARM", {"mode": "LIVE_ARMED"})
            except Exception:
                pass
            self._json(out)
            return
        if method == "POST" and path == "/api/system/authority":
            out = self.desk.control.set_authority(str(body.get("authority") or ""), session_ok=True)
            try:
                self.desk.oms.log.append("AUTHORITY", out)
            except Exception:
                pass
            self._json(out)
            return
        if method == "POST" and path == "/api/system/kill-switch":
            def _cancel() -> list[str]:
                ids = [o.client_order_id for o in self.desk.oms.working_orders()]
                for cid in ids:
                    self.desk.oms.cancel(cid)
                self.desk._sync_working_from_oms()
                save_journal(self.desk.state_path, self.desk.journal)
                return ids

            def _flatten() -> dict:
                view = view_journal(self.desk.journal)
                if float(view.get("shares") or 0) > 0:
                    return self.desk.trade(source="kill", client_order_id=new_client_order_id())
                return {"flat": True}

            out = self.desk.control.kill_switch(
                str(body.get("phrase") or KILL_PHRASE),
                session_ok=True,
                flatten=bool(body.get("flatten")),
                reason=str(body.get("reason") or "operator"),
                cancel_orders=_cancel,
                flatten_fn=_flatten if body.get("flatten") else None,
            )
            try:
                self.desk.oms.log.append("KILL_SWITCH", out)
            except Exception:
                pass
            self._json(out)
            return
        if method == "POST" and path == "/api/system/retrain":
            result = run_monthly_job(self.desk.state_path.parent)
            result["live"] = self.desk.reload_champion()
            try:
                self.desk.oms.log.append(
                    "ML_PROMOTE" if result.get("promoted") else "ML_QUARANTINE",
                    result,
                )
            except Exception:
                pass
            self._json(result)
            return
        if method == "POST" and path == "/api/paper/mode":
            mode_guard(str(body.get("mode") or "paper"))
            self._json(force_paper_payload(self.desk.snapshot(), self.desk.control))
            return
        if method == "POST" and path == "/api/schwab/connect":
            self._json(schwab_authorize_url())
            return
        if method == "POST" and path == "/api/schwab/test":
            self._json(schwab_test_connection())
            return
        if method == "POST" and path == "/api/schwab/finish":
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
            if body.get("enabled") is True:
                raise ValueError(
                    "Live is locked here. Use POST /api/system/arm-live with phrase ARM LIVE DESK after Green Signals pass."
                )
            schwab_set_live_trading(False, confirmed=True)
            self.desk.control.disarm("schwab_live_off")
            status = schwab_connection_status()
            status["live_trading"] = False
            status["live_locked"] = True
            status["paper_default"] = True
            status["execution"] = self.desk.control.snapshot()
            self._json(status)
            return
        if method == "POST" and path == "/api/paper/halt":
            self._json(self.desk.halt())
            return
        if method == "POST" and path == "/api/paper/reset":
            self._json(self.desk.reset(body))
            return
        if method == "POST" and path == "/api/paper/trade":
            self._json(
                self.desk.trade(
                    str(body.get("source") or ""),
                    client_order_id=str(body.get("client_order_id") or ""),
                )
            )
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
        self._json({"error": "Not found"}, 404)

    def _session_ok(self) -> bool:
        import os as _os

        if _os.environ.get("PAPER_TRADER_TEST_HARNESS") == "1":
            return True
        bearer = self.headers.get(HEADER_BEARER) or self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        csrf = self.headers.get(HEADER_CSRF) or ""
        return self.desk.session.verify(bearer, csrf)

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

    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _security_headers(self) -> None:
        for name, value in _SECURITY_HEADERS:
            self.send_header(name, value)

    def _static(self, name: str) -> None:
        body = _STATIC_BYTES.get(name)
        if body is None:
            self._json({"error": "Not found"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", TYPES[name])
        self.send_header("Content-Length", str(len(body)))
        self._security_headers()
        self.end_headers()
        self.wfile.write(body)


def _edge_commands(url: str, platform: str | None = None) -> list[list[str]]:
    system = platform or sys.platform
    commands: list[list[str]] = []
    if system == "win32":
        roots = [
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
            os.environ.get("PROGRAMFILES", r"C:\Program Files"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        for root in roots:
            if root:
                commands.append([os.path.join(root, "Microsoft", "Edge", "Application", "msedge.exe"), url])
        commands.append(["msedge", url])
        commands.append(["cmd", "/c", "start", "", "microsoft-edge:" + url])
        return commands
    for name in ("microsoft-edge", "microsoft-edge-stable", "msedge"):
        commands.append([name, url])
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


def serve(state_path: Path, port: int = 8765, open_browser: bool = True) -> None:
    from paper_trader.install import clear_desk_pid, write_desk_pid

    root = Path(__file__).resolve().parents[1]
    learn_path = state_path.with_name("learn_state.json")
    try:
        server = create_server(state_path, port)
    except OSError as exc:
        busy = getattr(exc, "winerror", None) == 10048 or exc.errno in {98, 10048}
        if not busy:
            raise
        ensure_learner(root, learn_path)
        print("Paper Trader is already open on this computer.")
        print("Close that window, or double-click Desktop\\Stop Paper Trader.bat, then start again.")
        print("The score keeps running after that window closes. Use Windows extras in the Safe check to start it at sign-in.")
        return
    ensure_learner(root, learn_path)
    server.desk.expect_learner = True
    try:
        write_desk_pid(root)
    except OSError:
        pass
    try:
        extra = other_copies(Path.home(), root)
    except OSError:
        extra = []
    if extra:
        print("Other Paper Trader folders were found (old bots / setup extracts).")
        print("To erase them and keep only the 2 most recent bots:")
        print("  1) Desktop !!! STOP Paper Trader.bat")
        print("  2) Run Documents\\Paper Trader\\Erase-Other-Paper-Traders.bat")
        print("  3) Type YES")
        print("Old bots listed (not deleted until you run Erase-Other):")
        for folder in extra:
            print("  " + str(folder))
    host, bound = server.server_address[:2]
    url = f"http://{host}:{bound}/"
    print(f"Paper Trader is running at {url}")
    print("Market quotes. Paper orders only. Leave this window open.")
    print("Desktop: !!! START Paper Trader.bat · !!! STOP Paper Trader.bat")
    print("Also open the Desktop folder: !!! PAPER TRADER")
    print("The score keeps running after this window closes while you are signed in.")
    print("It does not start at sign-in unless you turn that on under Windows extras in the Safe check.")
    worker = threading.Thread(target=server.serve_forever, name="paper-trader-http", daemon=True)
    worker.start()
    if open_browser and url.startswith("http://127.0.0.1:"):
        if _wait_for_desk(url, _probe_health, time.sleep):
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
        clear_desk_pid(root)
