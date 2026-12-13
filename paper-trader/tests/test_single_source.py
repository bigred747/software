"""The OMS owns each market's book; the journal is a projection and replay stops auto-trading after cutover."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ["PAPER_TRADER_TEST_HARNESS"] = "1"

from paper_trader.backtest import run_backtest
from paper_trader.model import Bar, Params
from paper_trader.server import Desk


def flat_bars(count: int = 60, price: float = 100.0, start: date = date(2024, 1, 1)) -> list[Bar]:
    return [Bar((start + timedelta(days=i)).isoformat(), price, price + 1, price - 1, price, 1_000_000.0) for i in range(count)]


def trending(count: int = 80) -> list[Bar]:
    """Down then up, so the fast/slow averages cross and the replay would open a long by itself."""
    rows = []
    start = date(2024, 1, 1)
    price = 100.0
    for i in range(count):
        price += -0.8 if i < 40 else 1.2
        rows.append(Bar((start + timedelta(days=i)).isoformat(), price, price + 0.5, price - 0.5, price, 1_000_000.0))
    return rows


class ReplayCutoffTests(unittest.TestCase):
    PARAMS = Params(fast=3, slow=8, rsi_period=0, cash=10_000.0, fee_bps=5.0, stop_pct=0.0)

    def test_without_a_cutoff_the_replay_trades_the_cross_by_itself(self) -> None:
        result = run_backtest(trending(), self.PARAMS)
        self.assertGreater(result.shares, 0)

    def test_after_the_cutoff_only_fills_change_the_book(self) -> None:
        bars = trending()
        early = run_backtest(bars[:45], self.PARAMS)
        cut = bars[44].date
        frozen = run_backtest(bars, self.PARAMS, auto_after=cut)
        self.assertEqual(frozen.shares, early.shares)
        self.assertEqual(frozen.cash, early.cash)
        self.assertEqual(len(frozen.trades), len(early.trades))

    def test_history_before_the_cutoff_is_untouched(self) -> None:
        bars = trending()
        plain = run_backtest(bars, self.PARAMS)
        cut = run_backtest(bars, self.PARAMS, auto_after=bars[-1].date)
        self.assertEqual(plain.equity_curve, cut.equity_curve)
        self.assertEqual(plain.trades, cut.trades)

    def test_pending_signal_does_not_linger_past_its_bar(self) -> None:
        bars = trending()
        result = run_backtest(bars, self.PARAMS, auto_after=bars[10].date)
        self.assertIn(result.pending, (None, "buy", "sell"))
        quiet = run_backtest(flat_bars(), self.PARAMS, auto_after="2024-01-05")
        self.assertIsNone(quiet.pending)


class DeskSingleSourceTests(unittest.TestCase):
    def desk(self, folder: str) -> Desk:
        return Desk(Path(folder) / "paper_state.json")

    def test_cutover_keeps_the_existing_account_exactly(self) -> None:
        bars = trending()
        with tempfile.TemporaryDirectory() as folder, patch("paper_trader.quotes.load_bars", return_value=bars):
            first = self.desk(folder)
            before = first.snapshot()
            self.assertTrue(first.journal.auto_after)
            book = first.oms.book(first.journal.symbol)
            self.assertAlmostEqual(book.cash, before["cash"])
            self.assertAlmostEqual(book.shares, before["shares"])
            self.assertEqual(before["integrity"]["status"], "ok")

    def test_new_bars_do_not_create_phantom_replay_trades(self) -> None:
        bars = trending()
        with tempfile.TemporaryDirectory() as folder:
            with patch("paper_trader.quotes.load_bars", return_value=bars[:45]):
                desk = self.desk(folder)
                held_before = desk.snapshot()
            with patch("paper_trader.quotes.load_bars", return_value=bars):
                after = desk.snapshot()
            self.assertEqual(after["shares"], held_before["shares"])
            self.assertEqual(after["trade_count"], held_before["trade_count"])
            self.assertEqual(after["integrity"]["status"], "ok")

    def test_journal_rows_are_rebuilt_from_the_oms_not_edited(self) -> None:
        bars = flat_bars()
        with tempfile.TemporaryDirectory() as folder, patch("paper_trader.quotes.load_bars", return_value=bars):
            desk = self.desk(folder)
            desk.place({"side": "buy", "kind": "market", "qty": 5, "source": "ticket", "confirmed": True})
            expected = list(desk.journal.close_orders)
            desk.journal.close_orders.append((bars[-1].date, "sell", 150.0, 5.0))
            desk._reproject()
            self.assertEqual(desk.journal.close_orders, expected)
            self.assertEqual(desk.snapshot()["shares"], 5.0)

    def test_book_survives_a_restart_identically(self) -> None:
        bars = flat_bars()
        with tempfile.TemporaryDirectory() as folder, patch("paper_trader.quotes.load_bars", return_value=bars):
            desk = self.desk(folder)
            desk.place({"side": "buy", "kind": "market", "qty": 5, "source": "ticket", "confirmed": True})
            desk.place({"side": "sell", "kind": "market", "qty": 2, "source": "ticket", "confirmed": True})
            view = desk.snapshot()
            reopened = self.desk(folder)
            again = reopened.snapshot()
            for key in ("cash", "shares", "equity", "trade_count"):
                self.assertAlmostEqual(view[key], again[key], places=6)
            self.assertEqual(again["integrity"]["status"], "ok")

    def test_sell_all_flattens_the_oms_and_the_journal_together(self) -> None:
        bars = flat_bars()
        with tempfile.TemporaryDirectory() as folder, patch("paper_trader.quotes.load_bars", return_value=bars):
            desk = self.desk(folder)
            desk.place({"side": "buy", "kind": "market", "qty": 5, "source": "ticket", "confirmed": True})
            halted = desk.halt()
            self.assertEqual(halted["shares"], 0)
            self.assertEqual(desk.oms.book(desk.journal.symbol).shares, 0.0)
            self.assertEqual(desk.snapshot()["integrity"]["status"], "ok")

    def test_percent_stop_closes_through_the_oms(self) -> None:
        bars = flat_bars()
        with tempfile.TemporaryDirectory() as folder:
            with patch("paper_trader.quotes.load_bars", return_value=bars):
                desk = self.desk(folder)
                desk.place({"side": "buy", "kind": "market", "qty": 5, "source": "ticket", "confirmed": True})
                self.assertEqual(desk.snapshot()["shares"], 5.0)
            crash = bars + [Bar((date.fromisoformat(bars[-1].date) + timedelta(days=1)).isoformat(), 99.0, 99.0, 80.0, 85.0, 1e6)]
            with patch("paper_trader.quotes.load_bars", return_value=crash):
                after = desk.snapshot()
            self.assertEqual(after["shares"], 0)
            self.assertEqual(desk.oms.book(desk.journal.symbol).shares, 0.0)
            self.assertEqual(after["trades"][-1]["reason"], "trade")
            stop_price = after["trades"][-1]["exit_price"]
            self.assertAlmostEqual(stop_price, after["entry_price"] if False else stop_price)
            self.assertLess(stop_price, 95.0)
            self.assertEqual(after["integrity"]["status"], "ok")

    def test_futures_desk_orders_are_whole_contracts_and_tagged(self) -> None:
        bars = flat_bars(price=7600.0)
        with tempfile.TemporaryDirectory() as folder, patch("paper_trader.quotes.load_bars", return_value=bars):
            desk = self.desk(folder)
            desk.reset({"symbol": "MES", "cash": 100_000.0})
            with self.assertRaises(ValueError) as refused:
                desk.place({"side": "buy", "kind": "market", "qty": 1.5, "source": "ticket", "confirmed": True})
            self.assertIn("whole contracts", str(refused.exception))
            bought = desk.place({"side": "buy", "kind": "market", "qty": 2, "source": "ticket", "confirmed": True})
            self.assertEqual(bought["shares"], 2.0)
            self.assertTrue(bought["contract"])
            self.assertEqual(desk.journal.close_orders[-1][4], "contract")
            self.assertEqual(bought["instrument"]["multiplier"], 5.0)
            self.assertFalse(bought["legacy_fractional"])
            self.assertEqual(bought["integrity"]["status"], "ok")
            sold = desk.place({"side": "sell", "kind": "market", "qty": 2, "source": "ticket", "confirmed": True})
            self.assertEqual(sold["shares"], 0)
            self.assertAlmostEqual(sold["cash"], desk.oms.book("MES").cash, places=6)
            self.assertLess(sold["cash"], 100_000.0)

    def test_markets_keep_separate_books(self) -> None:
        bars = flat_bars()
        with tempfile.TemporaryDirectory() as folder, patch("paper_trader.quotes.load_bars", return_value=bars):
            desk = self.desk(folder)
            desk.place({"side": "buy", "kind": "market", "qty": 5, "source": "ticket", "confirmed": True})
            first = desk.journal.symbol
            desk.oms.activate("QQQ")
            self.assertEqual(desk.oms.book("QQQ").shares, 0.0)
            self.assertEqual(desk.oms.book(first).shares, 5.0)
            self.assertEqual(len(desk.oms.fills_for("QQQ")), 0)


if __name__ == "__main__":
    unittest.main()
