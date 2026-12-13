"""Phase 2: contract lots, tick-safe prices, gap-aware stops, replay parity, legacy preservation."""

from __future__ import annotations

import tests.quiet_logs  # noqa: F401
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

os.environ["PAPER_TRADER_TEST_HARNESS"] = "1"

from paper_trader import quotes
from paper_trader.backtest import run_backtest
from paper_trader.instruments import InstrumentError, spec_for
from paper_trader.journal import journal_from_dict, journal_to_dict, default_journal
from paper_trader.legacy import archive_legacy, has_legacy
from paper_trader.matching import match_bar_path
from paper_trader.ml_pipeline.pipeline import LOCK_NAME, lock_holder, pid_alive, run_monthly_job
from paper_trader.model import Bar, Params
from paper_trader.oms import PaperOms
from paper_trader.reconcile import reconcile
from paper_trader.replay_harness import make_bars
from paper_trader.risk_gate import RiskGate
from paper_trader.schwab_adapter import SchwabAdapter


def bars_at(price: float, count: int = 60, *, symbol_day: str = "2024-03-") -> list[Bar]:
    rows = []
    for index in range(count):
        day = f"2024-{1 + index // 28:02d}-{1 + index % 28:02d}"
        rows.append(Bar(day, price, price + 5, price - 5, price, 1_000_000.0))
    return rows


class MatchingTests(unittest.TestCase):
    def test_stop_gap_fills_at_the_open_not_the_stop(self) -> None:
        ticket = {"side": "sell", "kind": "stop", "stop": 100.0, "qty": 5, "fill_policy": "path"}
        bar = Bar("2024-02-01", 95.0, 96.0, 90.0, 92.0, 1e6)
        result = match_bar_path(ticket, bar, slip_bps=0.0)
        self.assertTrue(result.fills)
        self.assertAlmostEqual(result.price, 95.0)
        self.assertEqual(result.reason, "stop_gap")

    def test_stop_inside_the_bar_fills_at_the_stop(self) -> None:
        ticket = {"side": "sell", "kind": "stop", "stop": 100.0, "qty": 5, "fill_policy": "path"}
        bar = Bar("2024-02-01", 104.0, 105.0, 98.0, 99.0, 1e6)
        result = match_bar_path(ticket, bar, slip_bps=0.0)
        self.assertAlmostEqual(result.price, 100.0)

    def test_futures_slippage_is_ticks_on_the_grid(self) -> None:
        es = spec_for("ES")
        ticket = {"side": "buy", "kind": "market", "qty": 1, "fill_policy": "path"}
        bar = Bar("2024-02-01", 7600.10, 7610.0, 7590.0, 7605.0, 1e6)
        result = match_bar_path(ticket, bar, slip_bps=5.0, spec=es)
        self.assertEqual(result.price, 7600.5)

    def test_volume_cap_makes_a_partial_fill(self) -> None:
        ticket = {"side": "buy", "kind": "market", "qty": 500, "fill_policy": "path"}
        bar = Bar("2024-02-01", 10.0, 11.0, 9.0, 10.0, 1000.0)
        result = match_bar_path(ticket, bar, slip_bps=0.0, max_participation=0.10)
        self.assertAlmostEqual(result.filled_qty, 100.0)
        self.assertAlmostEqual(result.remaining_qty, 400.0)
        unknown = Bar("2024-02-01", 10.0, 11.0, 9.0, 10.0, 0.0)
        self.assertAlmostEqual(match_bar_path(ticket, unknown, slip_bps=0.0, max_participation=0.10).filled_qty, 500.0)


class OmsContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "event_log.jsonl"
        self.addCleanup(self.tmp.cleanup)

    def oms(self, cash: float = 100_000.0) -> PaperOms:
        return PaperOms(self.path, risk=RiskGate(), starting_cash=cash)

    def test_fractional_future_is_refused_on_new_orders(self) -> None:
        oms = self.oms()
        result = oms.submit(
            {"side": "buy", "kind": "market", "qty": 1.3086, "symbol": "ES", "fill_policy": "path"},
            bars=bars_at(7600.0),
            equity=100_000.0,
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "invalid_quantity")
        self.assertEqual(oms.position.shares, 0.0)

    def test_margin_shortfall_points_at_a_micro(self) -> None:
        oms = self.oms(cash=10_000.0)
        result = oms.submit(
            {"side": "buy", "kind": "market", "qty": 1, "symbol": "ES", "fill_policy": "path"},
            bars=bars_at(7600.0),
            equity=10_000.0,
        )
        self.assertEqual(result["error"], "insufficient_margin")
        self.assertIn("micro", result["reasons"][0])

    def test_whole_contract_round_trip_uses_multiplier_and_survives_restart(self) -> None:
        oms = self.oms()
        bars = bars_at(7600.0)
        bought = oms.submit(
            {"side": "buy", "kind": "market", "qty": 1, "symbol": "MES", "fill_policy": "path"},
            bars=bars,
            equity=100_000.0,
        )
        self.assertTrue(bought["ok"])
        fill = bought["filled"]
        self.assertEqual(fill["accounting"], "contract")
        self.assertEqual(fill["multiplier"], 5.0)
        self.assertEqual(fill["price"], 7600.25)
        self.assertEqual(oms.position.accounting, "contract")
        cash_after_buy = oms.position.cash
        self.assertAlmostEqual(cash_after_buy, 100_000.0 - spec_for("MES").fee_per_contract)

        replayed = self.oms()
        self.assertEqual(replayed.position.shares, 1.0)
        self.assertEqual(replayed.position.accounting, "contract")
        self.assertAlmostEqual(replayed.position.cash, cash_after_buy)
        self.assertAlmostEqual(replayed.position.avg_price, 7600.25)

        higher = bars_at(7610.0)
        sold = replayed.submit(
            {"side": "sell", "kind": "market", "symbol": "MES", "fill_policy": "path"},
            bars=higher,
            equity=100_000.0,
        )
        exit_price = sold["filled"]["price"]
        self.assertEqual(exit_price, 7609.75)
        expected = 5.0 * (exit_price - 7600.25) - spec_for("MES").fee_per_contract
        self.assertAlmostEqual(sold["filled"]["realized_pnl"], expected)
        self.assertEqual(replayed.position.shares, 0.0)
        self.assertAlmostEqual(self.oms().position.cash, cash_after_buy + expected)

    def test_limit_and_stop_prices_snap_to_the_tick(self) -> None:
        oms = self.oms()
        result = oms.submit(
            {"side": "buy", "kind": "limit", "qty": 1, "limit": 7500.13, "symbol": "MES", "fill_policy": "path"},
            bars=bars_at(7600.0),
            equity=100_000.0,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["order"]["limit"], 7500.25)

    def test_legacy_fractional_position_closes_on_legacy_books(self) -> None:
        oms = self.oms(cash=10_000.0)
        oms.log.append(
            "ORDER_NEW",
            {"client_order_id": "old", "side": "buy", "kind": "market", "qty": 1.3086, "symbol": "ES", "state": "OPEN"},
            client_order_id="old",
        )
        oms.log.append(
            "FILL",
            {"qty": 1.3086, "filled_qty": 1.3086, "cum_filled": 1.3086, "price": 7600.0, "symbol": "ES", "side": "buy"},
            client_order_id="old",
        )
        legacy = self.oms(cash=10_000.0)
        self.assertAlmostEqual(legacy.position.shares, 1.3086)
        self.assertEqual(legacy.position.accounting, "cash")
        cost = 1.3086 * 7600.0 * 1.0005
        self.assertAlmostEqual(legacy.position.cost, cost)
        sold = legacy.submit(
            {"side": "sell", "kind": "market", "symbol": "ES", "fill_policy": "path"},
            bars=bars_at(7700.0),
            equity=10_000.0,
        )
        self.assertTrue(sold["ok"])
        self.assertAlmostEqual(sold["filled"]["qty"], 1.3086)
        self.assertEqual(sold["filled"]["accounting"], "cash")
        self.assertEqual(legacy.position.shares, 0.0)

    def test_partial_fills_average_by_quantity(self) -> None:
        oms = self.oms(cash=10_000.0)
        bars = bars_at(100.0)
        out = oms.submit(
            {"side": "buy", "kind": "limit", "qty": 4, "limit": 90.0, "symbol": "SPY", "fill_policy": "path"},
            bars=bars,
            equity=10_000.0,
        )
        order = oms.orders[out["client_order_id"]]
        oms._apply_fill(order, 1.0, 100.0, bars[-1])
        oms._apply_fill(order, 3.0, 96.0, bars[-1])
        self.assertAlmostEqual(order.avg_price, (100.0 + 3 * 96.0) / 4)
        self.assertAlmostEqual(self.oms(cash=10_000.0).orders[order.client_order_id].avg_price, order.avg_price)

    def test_force_exit_flattens_through_the_event_log(self) -> None:
        oms = self.oms()
        bars = bars_at(7600.0)
        oms.submit({"side": "buy", "kind": "market", "qty": 2, "symbol": "MES", "fill_policy": "path"}, bars=bars, equity=100_000.0)
        note = oms.force_exit(price=7590.0, bar=bars[-1])
        self.assertEqual(note["state"], "FILLED")
        self.assertEqual(oms.position.shares, 0.0)
        self.assertEqual(self.oms().position.shares, 0.0)

    def test_quote_age_limit_is_per_product(self) -> None:
        oms = self.oms(cash=10_000.0)
        stale = oms.submit(
            {"side": "buy", "kind": "market", "qty": 1, "symbol": "BTC-USD", "fill_policy": "path"},
            bars=bars_at(100.0),
            equity=10_000.0,
            quote_age_ms=10 * 60_000.0,
        )
        self.assertEqual(stale["error"], "risk_veto")
        self.assertIn("stale_quote", stale["reasons"])
        delayed = oms.submit(
            {"side": "buy", "kind": "market", "qty": 1, "symbol": "SPY", "fill_policy": "path"},
            bars=bars_at(100.0),
            equity=10_000.0,
            quote_age_ms=10 * 60_000.0,
        )
        self.assertTrue(delayed["ok"])


class JournalReplayTests(unittest.TestCase):
    PARAMS = Params(fast=3, slow=5, rsi_period=0, cash=100_000.0, fee_bps=5.0, stop_pct=0.0)

    def test_tagged_contract_fills_use_multiplier_and_untagged_stay_legacy(self) -> None:
        bars = bars_at(7600.0)
        day = bars[-2].date
        later = bars[-1].date
        tagged = run_backtest(
            bars,
            self.PARAMS,
            close_orders=[(day, "buy", 7600.0, 2, "contract"), (later, "sell", 7610.0, 2, "contract")],
            symbol="ES",
        )
        self.assertAlmostEqual(tagged.cash - 100_000.0, 2 * 50 * 10 - 2 * spec_for("ES").fee_per_contract * 2)
        self.assertEqual(tagged.trades[-1].pnl, 2 * 50 * 10 - 2 * spec_for("ES").fee_per_contract)
        legacy = run_backtest(
            bars,
            self.PARAMS,
            close_orders=[(day, "buy", 7600.0, 1.3086), (later, "sell", 7610.0, 1.3086)],
            symbol="ES",
        )
        notional = 1.3086 * 7600.0
        expected = 1.3086 * 7610.0 * (1 - 0.0005) - notional * 1.0005
        self.assertAlmostEqual(legacy.cash - 100_000.0, expected)

    def test_open_contract_position_marks_to_market_with_multiplier(self) -> None:
        bars = bars_at(7600.0)
        bars[-1] = Bar(bars[-1].date, 7600.0, 7620.0, 7590.0, 7610.0, 1e6)
        result = run_backtest(bars, self.PARAMS, close_orders=[(bars[-2].date, "buy", 7600.0, 1, "contract")], symbol="ES")
        fee = spec_for("ES").fee_per_contract
        self.assertAlmostEqual(result.equity_curve[-1][1], 100_000.0 - fee + 50 * 10)
        self.assertTrue(result.contract)

    def test_contract_tag_round_trips_through_the_journal_file(self) -> None:
        journal = default_journal()
        journal.close_orders = [("2024-01-02", "buy", 7600.0, 1.0, "contract"), ("2024-01-03", "sell", 7610.0, 0.5)]
        restored = journal_from_dict(json.loads(json.dumps(journal_to_dict(journal))))
        self.assertEqual(restored.close_orders[0], ("2024-01-02", "buy", 7600.0, 1.0, "contract"))
        self.assertEqual(restored.close_orders[1], ("2024-01-03", "sell", 7610.0, 0.5))


class LegacyArchiveTests(unittest.TestCase):
    def test_archive_is_written_once_and_never_rewritten(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            journal = default_journal()
            journal.symbol = "ES"
            journal.close_orders = [("2024-01-02", "buy", 7600.0, 1.3086)]
            self.assertTrue(has_legacy("ES", journal.close_orders))
            first = archive_legacy(directory, {"ES": journal})
            stamp = first["symbols"]["ES"]["tagged_at"]
            journal.close_orders.append(("2024-01-03", "sell", 7700.0, 1.3086))
            second = archive_legacy(directory, {"ES": journal})
            self.assertEqual(second["symbols"]["ES"]["tagged_at"], stamp)
            self.assertEqual(len(second["symbols"]["ES"]["close_orders"]), 1)

    def test_tagged_fills_and_stocks_are_not_legacy(self) -> None:
        self.assertFalse(has_legacy("ES", [("2024-01-02", "buy", 7600.0, 1.0, "contract")]))
        self.assertFalse(has_legacy("AAPL", [("2024-01-02", "buy", 100.0, 1.5)]))


class ReconcileTests(unittest.TestCase):
    def test_dry_run_never_claims_all_clear(self) -> None:
        report = reconcile(local_positions={"SPY": 1}, broker_positions=[], local_open_orders=[], broker_open_orders=[], dry_run=True)
        self.assertEqual(report.status, "dry_run")

    def test_breaks_are_reported(self) -> None:
        report = reconcile(
            local_positions={"SPY": 10.0, "QQQ": 1.0},
            broker_positions=[{"instrument": {"symbol": "SPY"}, "longQuantity": 8}, {"instrument": {"symbol": "IWM"}, "longQuantity": 2}],
            local_open_orders=["a"],
            broker_open_orders=["b"],
            dry_run=False,
        )
        kinds = sorted(item.kind for item in report.breaks)
        self.assertEqual(
            kinds,
            ["missing_at_broker", "missing_locally", "order_missing_at_broker", "order_unknown_locally", "quantity_mismatch"],
        )
        self.assertEqual(report.status, "breaks")

    def test_matching_books_are_ok(self) -> None:
        report = reconcile(
            local_positions={"SPY": 3.0},
            broker_positions=[{"instrument": {"symbol": "SPY"}, "longQuantity": 3}],
            local_open_orders=["a"],
            broker_open_orders=["a"],
            dry_run=False,
        )
        self.assertEqual(report.status, "ok")


class AdapterTests(unittest.TestCase):
    def ticket(self, **extra: object) -> dict:
        return {"client_order_id": "c-1", "side": "buy", "kind": "limit", "qty": 2, "limit": 100.0, "symbol": "SPY", **extra}

    def test_dry_run_idempotency_survives_a_restart(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            state = Path(raw) / "adapter.json"
            first = SchwabAdapter(access_token="t", account_hash="h", dry_run=True, state_path=state)
            sent = first.submit(self.ticket(), live_armed=True)
            self.assertTrue(sent.ok)
            second = SchwabAdapter(access_token="t", account_hash="h", dry_run=True, state_path=state)
            again = second.submit(self.ticket(), live_armed=True)
            self.assertFalse(again.ok)
            self.assertEqual(again.error, "duplicate_client_order_id")
            self.assertEqual(len(second.reconcile_open_orders()), 1)

    def test_fractional_quantity_is_rejected_not_rounded(self) -> None:
        adapter = SchwabAdapter(access_token="t", account_hash="h", dry_run=True)
        result = adapter.submit(self.ticket(qty=0.3), live_armed=True)
        self.assertFalse(result.ok)
        self.assertTrue(result.error.startswith("invalid_order"))

    def test_futures_order_body_is_whole_contracts_on_the_tick(self) -> None:
        body = SchwabAdapter._schwab_order_body(self.ticket(symbol="ES", qty=2, limit=7600.13))
        self.assertEqual(body["price"], 7600.25)
        leg = body["orderLegCollection"][0]
        self.assertEqual(leg["quantity"], 2)
        self.assertEqual(leg["instrument"]["assetType"], "FUTURE")


class MonthlyLockTests(unittest.TestCase):
    def test_lock_first_line_is_the_pid_while_running(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            seen: dict[str, int] = {}

            def fake_retrain(**_kwargs: object) -> dict:
                seen["pid"] = lock_holder(root / LOCK_NAME)
                return {}

            with mock.patch("paper_trader.ml_pipeline.pipeline.monthly_retrain", fake_retrain):
                result = run_monthly_job(root)
            self.assertTrue(result["ok"])
            self.assertEqual(seen["pid"], os.getpid())
            self.assertFalse((root / LOCK_NAME).exists())

    def test_dead_holder_is_taken_over_and_live_holder_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            lock = root / LOCK_NAME
            lock.write_text("999999999\n2024-01-01T00:00:00Z\n", encoding="utf-8")
            self.assertFalse(pid_alive(999999999))
            with mock.patch("paper_trader.ml_pipeline.pipeline.monthly_retrain", lambda **_k: {}):
                self.assertTrue(run_monthly_job(root)["ok"])
            other = os.getppid()
            lock.write_text(f"{other}\n2024-01-01T00:00:00Z\n", encoding="utf-8")
            with mock.patch("paper_trader.ml_pipeline.pipeline.monthly_retrain", lambda **_k: {}):
                blocked = run_monthly_job(root)
            self.assertFalse(blocked["ok"])
            self.assertEqual(blocked["reason"], "lockfile_held")


class QuoteRetryTests(unittest.TestCase):
    def test_transient_failures_retry_then_succeed(self) -> None:
        calls = {"n": 0}

        class Reply:
            def __enter__(self) -> "Reply":
                return self

            def __exit__(self, *_a: object) -> None:
                return None

            def read(self) -> bytes:
                return b'{"chart": {}}'

        def flaky(*_a: object, **_k: object) -> Reply:
            calls["n"] += 1
            if calls["n"] < 3:
                raise urllib.error.URLError("down")
            return Reply()

        with mock.patch("paper_trader.quotes.urllib.request.urlopen", flaky), mock.patch("paper_trader.quotes.time.sleep"):
            self.assertEqual(quotes._fetch_json("http://x", "SPY"), {"chart": {}})
        self.assertEqual(calls["n"], 3)

    def test_missing_symbol_does_not_retry(self) -> None:
        calls = {"n": 0}

        def missing(*_a: object, **_k: object) -> None:
            calls["n"] += 1
            raise urllib.error.HTTPError("http://x", 404, "nf", {}, None)

        with mock.patch("paper_trader.quotes.urllib.request.urlopen", missing), mock.patch("paper_trader.quotes.time.sleep"):
            with self.assertRaises(ValueError):
                quotes._fetch_json("http://x", "ZZZZ")
        self.assertEqual(calls["n"], 1)

    def test_gives_up_after_bounded_attempts(self) -> None:
        def down(*_a: object, **_k: object) -> None:
            raise TimeoutError()

        with mock.patch("paper_trader.quotes.urllib.request.urlopen", down), mock.patch("paper_trader.quotes.time.sleep"):
            with self.assertRaises(ValueError):
                quotes._fetch_json("http://x", "SPY")


if __name__ == "__main__":
    unittest.main()
