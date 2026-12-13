"""Soak simulation: run the real desk for N market days in Auto mode, one day at a time.

The desk code is the production code: ExecutionControl, the OMS, the event log, RiskGate, the regime
filter, the breaker and the journal. Only two things are time-shifted: the quote feed hands the desk
history up to the simulated day (so the newest bar is "today"), and the session clock reports the
simulated day. Prices are real cached history, never synthetic bars. Live stays locked and the
broker adapter stays in dry run for the whole run.

    PYTHONPATH=. python3 tools/soak_sim.py --days 20 --out /opt/cursor/artifacts/soak-20d
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Callable
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from paper_trader import quotes  # noqa: E402
from paper_trader.backtest import run_backtest  # noqa: E402
from paper_trader.event_log import verify_log_file  # noqa: E402
from paper_trader.execution_control import KILL_PHRASE, UNLOCK_PAPER_PHRASE  # noqa: E402
from paper_trader.journal import view_journal  # noqa: E402
from paper_trader.model import Bar, Params  # noqa: E402
from paper_trader.server import Desk, load_breaker  # noqa: E402

log = logging.getLogger("paper_trader.soak")

DEFAULT_SYMBOLS = ("NVDA", "SPY", "QQQ", "AAPL", "GLD", "BTC-USD")
LIMIT_SYMBOL = "MSFT"
DESK_DEFAULT = "BTC-USD"
RESTART_AT = 0.5
KILL_AT = 0.7


class Soak:
    def __init__(self, bars: dict[str, list[Bar]], symbols: tuple[str, ...], days: int, folder: Path) -> None:
        self.bars = bars
        self.symbols = symbols
        self.folder = folder
        reference = bars[symbols[0]]
        self.dates = [bar.date for bar in reference][-days:]
        self.today = self.dates[0]
        self.params = Params()
        self.findings: list[dict] = []
        self.blocked: dict[str, int] = {}
        self.fills = 0
        self.daily: list[dict] = []
        self.checks = 0
        self.limit_test: dict = {}
        self.breaker_trips: list[dict] = []

    def view_for(self, symbol: str) -> list[Bar]:
        return [bar for bar in self.bars[symbol] if bar.date <= self.today]

    def load_bars(self, symbol: str, refresh: bool = False) -> list[Bar]:
        return self.view_for(symbol)

    def finding(self, kind: str, detail: str) -> None:
        self.findings.append({"day": self.today, "kind": kind, "detail": detail})
        log.warning("finding %s: %s", kind, detail)

    def check(self, ok: bool, kind: str, detail: str) -> None:
        self.checks += 1
        if not ok:
            self.finding(kind, detail)

    def block(self, reason: str) -> None:
        key = reason.split(":")[0][:70]
        self.blocked[key] = self.blocked.get(key, 0) + 1

    def unlock(self, desk: Desk) -> None:
        desk.control.unlock_paper(UNLOCK_PAPER_PHRASE, session_ok=True)
        desk.control.set_authority("FULL_AUTO", session_ok=True)

    def switch(self, desk: Desk, symbol: str) -> None:
        desk.reset({"symbol": symbol, "switch": True})

    def books(self, desk: Desk) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for symbol in (*self.symbols, LIMIT_SYMBOL):
            self.switch(desk, symbol)
            view = view_journal(desk.journal)
            out[symbol] = {
                "equity": round(float(view["equity"]), 2),
                "cash": round(float(view["cash"]), 2),
                "shares": round(float(view["shares"]), 6),
                "trades": len(view.get("trades") or []),
            }
        return out

    def auto_day(self, desk: Desk, symbol: str) -> None:
        bars = self.view_for(symbol)
        if not bars or bars[-1].date != self.today:
            return
        self.switch(desk, symbol)
        desk.step(1)
        view = view_journal(desk.journal)
        held = float(view["shares"]) > 0
        pending = run_backtest(bars[:-1], self.params, symbol=symbol).pending
        if (pending == "buy" and not held) or (pending == "sell" and held):
            try:
                result = desk.trade("auto")
                if result.get("last_action") in {"buy", "sell"}:
                    self.fills += 1
            except (ValueError, RuntimeError) as exc:
                self.block(str(exc))
        view = view_journal(desk.journal)
        self.audit(desk, view, symbol)

    def audit(self, desk: Desk, view: dict, symbol: str) -> None:
        integrity = desk.integrity(view)
        self.check(integrity["status"] == "ok", "journal-vs-oms", f"{symbol}: {integrity}")
        self.check(float(view["cash"]) >= -0.01, "negative-cash", f"{symbol}: {view['cash']}")
        self.check(float(view["shares"]) >= -1e-9, "negative-shares", f"{symbol}: {view['shares']}")
        mark = self.view_for(symbol)[-1].close
        expected = float(view["cash"]) + float(view["shares"]) * mark * float(view.get("multiplier") or 1.0)
        if not view.get("contract"):
            self.check(abs(expected - float(view["equity"])) <= max(1.0, 1e-4 * abs(expected)), "equity-identity", f"{symbol}: {expected:.2f} vs {view['equity']}")
        self.audit_open_positions(desk)
        snapshot = desk.control.snapshot()
        self.check(snapshot["mode"] != "LIVE_ARMED", "live-armed", "desk entered LIVE_ARMED")
        self.check(bool(desk.adapter.dry_run), "adapter-live", "broker adapter left dry run")

    def audit_open_positions(self, desk: Desk) -> None:
        """The Journal's Open positions list must show every market the OMS says is held, and nothing else."""
        book = desk.account_book(view_journal(desk.journal))
        listed = {row["symbol"]: float(row["shares"]) for row in book["positions"]}
        held = {}
        for symbol in list(self.bars):
            try:
                shares = float(desk.oms.book(symbol).shares)
            except Exception:  # noqa: BLE001 - a market the OMS never saw holds nothing
                continue
            if shares > 1e-9:
                held[symbol] = shares
        for symbol, shares in held.items():
            self.check(abs(listed.get(symbol, 0.0) - shares) <= max(1e-6, 1e-6 * shares), "journal-lists-position", f"{symbol}: OMS holds {shares}, Journal lists {listed.get(symbol, 0.0)}")
        for symbol, shares in listed.items():
            self.check(symbol in held, "journal-lists-flat-market", f"{symbol}: Journal lists {shares} but OMS is flat")

    def recover_lock(self, desk: Desk) -> None:
        """What the operator does when the desk falls to LOCKED: read why, then unlock."""
        control = desk.control.snapshot()
        if control["mode"] != "LOCKED":
            return
        data = load_breaker(desk.breaker_path)
        reason = str(control.get("last_disarm_reason") or "")
        if reason == "risk:breaker":
            self.breaker_trips.append({"day": self.today, "reason": data.get("reason"), "screen": desk.journal.symbol})
        else:
            self.finding("desk-locked", f"locked mid-run: {reason}")
        self.unlock(desk)

    def limit_scenario(self, desk: Desk, index: int) -> None:
        """A resting GTC limit buy must fill on the first later bar whose low reaches it, and not before."""
        bars = self.view_for(LIMIT_SYMBOL)
        if not bars or bars[-1].date != self.today:
            return
        self.switch(desk, LIMIT_SYMBOL)
        desk.step(1)
        self.recover_lock(desk)
        state = self.limit_test
        view = view_journal(desk.journal)
        if index == 0:
            future = [bar for bar in self.bars[LIMIT_SYMBOL] if bar.date > self.today][:4]
            window = [bar for bar in self.bars[LIMIT_SYMBOL] if bar.date > self.today]
            if not window:
                return
            level = round(min(bar.low for bar in window[:4]) * 1.002, 2)
            if level >= bars[-1].close:
                level = round(bars[-1].close * 0.97, 2)
            first = next((bar for bar in window if bar.low <= level), None)
            cid = "soak-limit-1"
            desk.place({"side": "buy", "kind": "limit", "limit": level, "tif": "GTC", "client_order_id": cid})
            state.update({"level": level, "expected_date": first.date if first else None, "placed": self.today, "future_checked": len(future)})
            try:
                desk.place({"side": "buy", "kind": "limit", "limit": level, "tif": "GTC", "client_order_id": cid})
                self.finding("duplicate-order-accepted", "same client_order_id placed twice")
            except (ValueError, RuntimeError):
                state["duplicate_refused"] = True
            return
        if "filled_date" not in state and float(view["shares"]) > 0:
            state["filled_date"] = self.today
            entry = float(view.get("entry_price") or 0)
            state["fill_price"] = entry
            if entry and entry > state["level"] * 1.0001:
                self.finding("limit-filled-above-limit", f"filled {entry} above limit {state['level']}")
            fill_bar = next((bar for bar in self.bars[LIMIT_SYMBOL] if bar.date == self.today), None)
            if fill_bar and entry:
                want = min(fill_bar.open, state["level"])
                self.check(abs(entry - want) <= 0.01 * max(1.0, want) * 0.001 + 0.011, "limit-fill-price", f"filled {entry}, a resting limit should print {want}")
            expected = state.get("expected_date")
            self.check(expected == self.today, "limit-fill-date", f"expected {expected}, filled {self.today}")
        elif "filled_date" not in state and state.get("expected_date") == self.today:
            self.finding("limit-missed-fill", f"low reached {state['level']} on {self.today} but nothing filled")
        self.audit(desk, view, LIMIT_SYMBOL)

    def run(self) -> dict:
        started = time.time()
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {"PAPER_TRADER_TEST_HARNESS": "0"}))
            stack.enter_context(patch.object(quotes, "load_bars", self.load_bars))
            stack.enter_context(patch("paper_trader.server.session_day", lambda symbol, now=None: self.today))
            stack.enter_context(patch("paper_trader.oms.session_day", lambda symbol, now=None: self.today))
            stack.enter_context(patch.object(Desk, "quote_status", _fresh_quote))
            desk = Desk(self.folder / "paper_state.json")
            self.check(desk.control.snapshot()["mode"] == "LOCKED", "boot-not-locked", "a fresh desk did not boot LOCKED")
            self.unlock(desk)
            start_books = self.books(desk)
            restart_day = self.dates[int(len(self.dates) * RESTART_AT)]
            kill_day = self.dates[min(len(self.dates) - 1, int(len(self.dates) * KILL_AT))]
            restart_ok = None
            kill_ok = None
            for index, day in enumerate(self.dates):
                self.today = day
                if day == restart_day and index:
                    before = self.books(desk)
                    desk = Desk(self.folder / "paper_state.json")
                    locked_at_boot = desk.control.snapshot()["mode"] == "LOCKED"
                    self.check(locked_at_boot, "restart-not-locked", "restarted desk did not come back LOCKED")
                    self.unlock(desk)
                    after = self.books(desk)
                    restart_ok = before == after
                    self.check(restart_ok, "restart-recovery", f"before {before} after {after}")
                if day == kill_day:
                    kill_ok = self.kill_drill(desk)
                    self.unlock(desk)
                self.recover_lock(desk)
                for symbol in self.symbols:
                    self.auto_day(desk, symbol)
                    self.recover_lock(desk)
                self.limit_scenario(desk, index)
                green = desk.green_signals()
                self.daily.append({"day": day, "master": green.get("master"), "mode": desk.control.snapshot()["mode"]})
            books = self.books(desk)
            fill_gaps = self.fill_audit(desk)
            ok, detail, events = verify_log_file(desk.event_log_path)
            self.check(ok, "event-log-chain", str(detail))
            self.check(desk.control.snapshot()["mode"] != "LIVE_ARMED", "live-armed", "ended LIVE_ARMED")
        window_open = {s: next((b.open for b in self.bars[s] if b.date >= self.dates[0]), 0.0) for s in self.symbols}
        hold = {
            s: round((self.bars[s][-1].close / window_open[s] - 1.0) * 100.0, 2) if window_open[s] else 0.0
            for s in self.symbols
        }
        start_total = sum(start_books[s]["equity"] for s in self.symbols)
        total = sum(books[s]["equity"] for s in self.symbols)
        return {
            "days": len(self.dates),
            "window": [self.dates[0], self.dates[-1]],
            "symbols": list(self.symbols),
            "auto_orders_filled": self.fills,
            "books": books,
            "window_return_pct": round((total / start_total - 1.0) * 100.0, 2),
            "window_start_equity": start_total,
            "window_end_equity": round(total, 2),
            "fill_gap_bps_max": fill_gaps,
            "buy_and_hold_pct": hold,
            "blocked": self.blocked,
            "checks_run": self.checks,
            "findings": self.findings,
            "restart_recovered": restart_ok,
            "kill_switch_held": kill_ok,
            "limit_test": self.limit_test,
            "breaker_trips": self.breaker_trips,
            "event_log": {"ok": ok, "events": events},
            "master_by_day": self.daily,
            "seconds": round(time.time() - started, 1),
        }

    def fill_audit(self, desk: Desk) -> float:
        """Every fill in the window lands on the next bar's open, plus slippage, never somewhere else."""
        worst = 0.0
        window = set(self.dates)
        for symbol in (*self.symbols, LIMIT_SYMBOL):
            by_date = {bar.date: bar for bar in self.bars[symbol]}
            for fill in desk.oms.fills_for(symbol):
                bar = by_date.get(str(fill.get("bar") or ""))
                price = float(fill.get("price") or 0)
                if bar is None or bar.date not in window or price <= 0:
                    continue
                inside = bar.low * 0.995 <= price <= bar.high * 1.005
                self.check(inside, "fill-outside-bar", f"{symbol} {bar.date}: {price} not inside {bar.low}-{bar.high}")
                if symbol != LIMIT_SYMBOL:
                    # A signal fill lands on the open; a sell-all lands on the last print. Both carry slippage.
                    gap = min(abs(price / bar.open - 1.0), abs(price / bar.close - 1.0)) * 1e4
                    if fill.get("side") == "sell" and float(fill.get("qty") or 0) > 0:
                        # The percent stop sells at entry less stop_pct, wherever that falls inside the bar.
                        average = price - (float(fill.get("realized_pnl") or 0) + float(fill.get("fee") or 0)) / float(fill["qty"])
                        stop = average * (1.0 - self.params.stop_pct / 100.0)
                        if abs(price / stop - 1.0) <= 0.003:
                            continue
                    self.check(gap <= 25.0, "fill-off-price", f"{symbol} {bar.date}: {price} is {gap:.0f} bps from both the open and the close")
                    worst = max(worst, gap)
        return round(worst, 1)

    def kill_drill(self, desk: Desk) -> bool:
        desk.control.kill_switch(KILL_PHRASE, session_ok=True, reason="soak drill")
        held = True
        for attempt in ("auto", ""):
            try:
                self.switch(desk, self.symbols[0])
                desk.trade(attempt)
                held = False
            except (ValueError, RuntimeError):
                pass
        try:
            desk.place({"side": "buy", "kind": "market", "qty": 1})
            held = False
        except (ValueError, RuntimeError):
            pass
        self.check(held, "kill-switch-leak", "an order went through while the kill switch was tripped")
        return held


def _fresh_quote(desk: Desk) -> dict:
    return {
        "symbol": desk.journal.symbol,
        "open": True,
        "session": "regular",
        "reason": "",
        "next_open": "",
        "limit_s": 900,
        "age_s": 0.0,
        "as_of": int(time.time()),
        "stale": False,
    }


def load_history(symbols: tuple[str, ...]) -> dict[str, list[Bar]]:
    return {symbol: quotes.load_bars(symbol, refresh=True) for symbol in symbols}


def simulate(
    days: int = 20,
    symbols: tuple[str, ...] = DEFAULT_SYMBOLS,
    history: dict[str, list[Bar]] | None = None,
    folder: Path | None = None,
    limit_symbol: str = LIMIT_SYMBOL,
) -> dict:
    global LIMIT_SYMBOL
    LIMIT_SYMBOL = limit_symbol
    wanted = tuple(dict.fromkeys((*symbols, limit_symbol, DESK_DEFAULT)))
    bars = history or load_history(wanted)
    if folder is None:
        with tempfile.TemporaryDirectory(prefix="soak-") as temporary:
            return Soak(bars, symbols, days, Path(temporary)).run()
    folder.mkdir(parents=True, exist_ok=True)
    return Soak(bars, symbols, days, folder).run()


def render(report: dict) -> str:
    lines = [
        f"# Soak simulation: {report['days']} market days ({report['window'][0]} to {report['window'][1]})",
        "",
        f"- Auto orders filled: {report['auto_orders_filled']}",
        f"- Return inside the window across {len(report['symbols'])} books: {report['window_return_pct']}% (${report['window_start_equity']:.2f} to ${report['window_end_equity']:.2f}); history before the window is not counted",
        f"- Largest gap between a desk fill and the open (or, for sell-all, the close): {report['fill_gap_bps_max']} bps",
        f"- Invariant checks run: {report['checks_run']}; findings: {len(report['findings'])}",
        f"- Restart recovery identical: {report['restart_recovered']}; kill switch held: {report['kill_switch_held']}",
        f"- Event log chain intact: {report['event_log']['ok']} ({report['event_log']['events']} events)",
        f"- Circuit-breaker trips (desk locked until the next unlock): {len(report['breaker_trips'])}",
        f"- Limit order scenario: {report['limit_test']}",
        "",
        "| Symbol | Equity | Shares | Trades | Buy and hold % |",
        "|---|---|---|---|---|",
    ]
    for symbol in report["symbols"]:
        book = report["books"][symbol]
        lines.append(f"| {symbol} | {book['equity']} | {book['shares']} | {book['trades']} | {report['buy_and_hold_pct'][symbol]} |")
    if report["blocked"]:
        lines += ["", "Auto entries the desk refused:"] + [f"- {reason}: {count}" for reason, count in sorted(report["blocked"].items())]
    if report["findings"]:
        lines += ["", "Findings:"] + [f"- {f['day']} {f['kind']}: {f['detail']}" for f in report["findings"]]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=20)
    parser.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    report = simulate(args.days, tuple(s for s in args.symbols.split(",") if s))
    text = render(report)
    print(text)
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "soak-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (out / "soak-report.md").write_text(text + "\n", encoding="utf-8")
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
