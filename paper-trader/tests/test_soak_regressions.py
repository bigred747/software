"""Defects the multi-week soak simulation found, each pinned so it cannot come back."""

from __future__ import annotations

import tests.quiet_logs  # noqa: F401

import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from paper_trader.matching import match_bar_path
from paper_trader.model import Bar
from paper_trader.replay_harness import make_bars
from paper_trader.risk_gate import RiskState
from paper_trader.server import Desk, breaker_book

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import soak_sim  # noqa: E402


class RestingLimitTests(unittest.TestCase):
    def test_buy_limit_inside_the_bar_prints_at_the_limit_not_the_low(self) -> None:
        ticket = {"side": "buy", "kind": "limit", "limit": 100.0, "qty": 5, "fill_policy": "path"}
        bar = Bar("2024-02-01", 104.0, 105.0, 96.0, 101.0, 1e6)
        result = match_bar_path(ticket, bar, slip_bps=0.0)
        self.assertTrue(result.fills)
        self.assertAlmostEqual(result.price, 100.0)

    def test_sell_limit_inside_the_bar_prints_at_the_limit_not_the_high(self) -> None:
        ticket = {"side": "sell", "kind": "limit", "limit": 105.0, "qty": 5, "fill_policy": "path"}
        bar = Bar("2024-02-01", 100.0, 110.0, 99.0, 106.0, 1e6)
        result = match_bar_path(ticket, bar, slip_bps=0.0)
        self.assertAlmostEqual(result.price, 105.0)

    def test_a_gap_through_the_limit_still_fills_at_the_better_open(self) -> None:
        ticket = {"side": "buy", "kind": "limit", "limit": 100.0, "qty": 5, "fill_policy": "path"}
        bar = Bar("2024-02-01", 97.0, 99.0, 95.0, 98.0, 1e6)
        self.assertAlmostEqual(match_bar_path(ticket, bar, slip_bps=0.0).price, 97.0)


class SeparateBooksTests(unittest.TestCase):
    def test_risk_state_keeps_each_market_peak_apart(self) -> None:
        state = RiskState()
        state.observe_equity(12_000.0, "2024-02-01", "AAA")
        state.observe_equity(10_000.0, "2024-02-01", "BBB")
        self.assertEqual(state.peak_equity, 10_000.0)
        state.observe_equity(11_000.0, "2024-02-01", "AAA")
        self.assertEqual(state.peak_equity, 12_000.0)

    def test_breaker_does_not_trip_when_the_screen_switches_to_a_poorer_market(self) -> None:
        start = date(2024, 1, 1)
        bars = [Bar((start + timedelta(days=i)).isoformat(), 100.0, 101.0, 99.0, 100.0, 1.0) for i in range(60)]
        with tempfile.TemporaryDirectory() as folder, patch("paper_trader.quotes.load_bars", return_value=bars):
            desk = Desk(Path(folder) / "paper_state.json")
            desk.journal.symbol = "SPY"
            desk._guard({"equity": 12_000.0}, fresh_start=True)
            desk.journal.symbol = "QQQ"
            out = desk._guard({"equity": 9_000.0}, fresh_start=True)
            self.assertFalse(out["breaker"]["tripped"])
            desk.journal.symbol = "SPY"
            again = desk._guard({"equity": 11_900.0})
            self.assertFalse(again["breaker"]["tripped"])
            from paper_trader.server import load_breaker

            data = load_breaker(desk.breaker_path)
            self.assertEqual(breaker_book(data, "SPY")["start_equity"], 12_000.0)
            self.assertEqual(breaker_book(data, "QQQ")["start_equity"], 9_000.0)


    def test_a_peak_drawdown_stop_lasts_until_tomorrow_not_forever(self) -> None:
        start = date(2024, 1, 1)
        bars = [Bar((start + timedelta(days=i)).isoformat(), 100.0, 101.0, 99.0, 100.0, 1.0) for i in range(60)]
        with tempfile.TemporaryDirectory() as folder, patch("paper_trader.quotes.load_bars", return_value=bars):
            from paper_trader.server import load_breaker, save_breaker

            desk = Desk(Path(folder) / "paper_state.json")
            desk.journal.symbol = "SPY"
            desk._guard({"equity": 10_000.0}, fresh_start=True)
            data = load_breaker(desk.breaker_path)
            row = breaker_book(data, "SPY")
            save_breaker(desk.breaker_path, {**data, "books": {"SPY": {**row, "start_equity": 8_800.0, "peak_equity": 10_000.0}}})
            out = desk._guard({"equity": 8_850.0, "last_date": bars[-1].date})
            self.assertIn("peak drawdown", out["breaker"]["reason"])
            self.assertEqual(breaker_book(load_breaker(desk.breaker_path), "SPY")["peak_equity"], 8_850.0)


class FullyInvestedAdoptionTests(unittest.TestCase):
    def test_zero_cash_is_adopted_as_zero_not_as_the_starting_balance(self) -> None:
        view = {"cash": 0.0, "shares": 10.0, "cost": 1_000.0, "entry_price": 100.0, "last_date": "2024-02-01", "contract": False, "equity": 1_000.0}
        with tempfile.TemporaryDirectory() as folder, patch("paper_trader.server.view_journal", return_value=dict(view)), patch(
            "paper_trader.quotes.load_bars", return_value=make_bars(60)
        ):
            desk = Desk(Path(folder) / "paper_state.json")
            book = desk.oms.book(desk.journal.symbol)
            self.assertEqual(book.cash, 0.0)
            self.assertEqual(book.shares, 10.0)


class RegimeFilterTests(unittest.TestCase):
    def test_a_shock_regime_holds_back_auto_entries_but_not_a_ticket_you_type(self) -> None:
        import os

        from paper_trader.execution_control import UNLOCK_PAPER_PHRASE

        start = date(2024, 1, 1)
        bars = [Bar((start + timedelta(days=i)).isoformat(), 100.0, 101.0, 99.0, 100.0, 1.0) for i in range(60)]
        shock = {"regime": "SHOCK", "allow_entry": False}
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"PAPER_TRADER_TEST_HARNESS": "1"}), patch(
            "paper_trader.quotes.load_bars", return_value=bars
        ), patch("paper_trader.server.classify_regime", return_value=shock):
            desk = Desk(Path(folder) / "paper_state.json")
            desk.control.unlock_paper(UNLOCK_PAPER_PHRASE, session_ok=True)
            desk.control.set_authority("FULL_AUTO", session_ok=True)
            with self.assertRaisesRegex(ValueError, "Regime SHOCK"):
                desk.place({"side": "buy", "kind": "limit", "limit": 95, "tif": "GTC", "source": "auto"})
            placed = desk.place({"side": "buy", "kind": "limit", "limit": 95, "tif": "GTC"})
            self.assertEqual(placed["last_action"], "working")
            self.assertEqual(len(placed["working"]), 1)


class SoakSmokeTests(unittest.TestCase):
    def test_a_short_soak_on_stored_history_finds_nothing(self) -> None:
        symbols = ("SPY", "QQQ")
        history = {
            "SPY": make_bars(160, start="2024-01-02", start_px=100.0, drift=0.002, vol=1.2),
            "QQQ": make_bars(160, start="2024-01-02", start_px=80.0, drift=-0.001, vol=1.5),
            "MSFT": make_bars(160, start="2024-01-02", start_px=200.0, drift=0.0, vol=2.0),
            "BTC-USD": make_bars(160, start="2024-01-02", start_px=300.0, drift=0.001, vol=3.0),
        }
        report = soak_sim.simulate(days=8, symbols=symbols, history=history)
        self.assertEqual(report["findings"], [])
        self.assertTrue(report["restart_recovered"])
        self.assertTrue(report["kill_switch_held"])
        self.assertTrue(report["event_log"]["ok"])
        self.assertGreater(report["checks_run"], 20)


if __name__ == "__main__":
    unittest.main()


class PeriodBarTests(unittest.TestCase):
    def test_weekly_and_monthly_history_do_not_list_the_forming_period_twice(self) -> None:
        from paper_trader.quotes import merge_duplicate_period

        weekly = [
            Bar("2026-11-30", 345.0, 350.0, 340.0, 345.87, 100.0),
            Bar("2026-12-07", 348.84, 354.70, 338.15, 338.65, 181.0),
            Bar("2026-12-11", 341.13, 342.35, 338.17, 338.65, 40.0),
        ]
        out = merge_duplicate_period(weekly, "1wk")
        self.assertEqual([bar.date for bar in out], ["2026-11-30", "2026-12-07"])
        self.assertEqual(out[-1].volume, 181.0)
        self.assertEqual(out[-1].close, 338.65)
        monthly = [Bar("2026-11-01", 1, 2, 1, 1.5, 9.0), Bar("2026-12-01", 1.5, 3, 1, 2.0, 5.0), Bar("2026-12-11", 2, 4, 2, 3.0, 1.0)]
        merged = merge_duplicate_period(monthly, "1mo")
        self.assertEqual(len(merged), 2)
        self.assertEqual((merged[-1].high, merged[-1].close), (4, 3.0))

    def test_monthly_frames_ask_for_a_span_that_keeps_monthly_bars(self) -> None:
        from paper_trader.quotes import _FRAMES

        self.assertNotEqual(_FRAMES["1M"][1], "max")
        self.assertEqual(_FRAMES["1M"], _FRAMES["1Q"])

    def test_a_summer_time_month_stamp_keeps_its_own_month(self) -> None:
        from paper_trader.quotes import parse_chart

        winter = -5 * 3600
        # 2026-07-01 04:00 UTC is local midnight in summer, but the feed reports the winter offset.
        july = int(datetime(2026, 7, 1, 4, 0, tzinfo=timezone.utc).timestamp())
        august = int(datetime(2026, 8, 1, 4, 0, tzinfo=timezone.utc).timestamp())
        payload = {
            "chart": {
                "result": [
                    {
                        "meta": {"gmtoffset": winter, "regularMarketPrice": 11.0, "regularMarketTime": august},
                        "timestamp": [july, august],
                        "indicators": {"quote": [{"open": [10, 11], "high": [12, 12], "low": [9, 10], "close": [11, 11], "volume": [1, 1]}]},
                    }
                ]
            }
        }
        bars, _ = parse_chart(payload, intraday=False, symbol="AAPL", period=True)
        self.assertEqual([bar.date for bar in bars], ["2026-07-01", "2026-08-01"])

    def test_a_finished_period_is_left_alone(self) -> None:
        from paper_trader.quotes import merge_duplicate_period

        weekly = [Bar("2026-11-30", 1, 2, 1, 1.5, 1.0), Bar("2026-12-07", 1.5, 2, 1, 1.8, 1.0)]
        self.assertEqual(merge_duplicate_period(weekly, "1wk"), weekly)
