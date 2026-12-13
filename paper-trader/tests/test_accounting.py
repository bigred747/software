import unittest

from paper_trader.accounting import Ledger, affordable_qty, apply_fill, drawdown, mark_equity, unrealized_pnl
from paper_trader.instruments import legacy_cash_spec, spec_for


class CashAccountingTests(unittest.TestCase):
    def test_round_trip_charges_fee_both_sides(self) -> None:
        spec = spec_for("AAPL")
        opened = apply_fill(Ledger(10_000.0), "buy", 10, 100.0, spec, 5.0)
        self.assertAlmostEqual(opened.fee, 0.5)
        self.assertAlmostEqual(opened.ledger.cash, 10_000 - 1000.5)
        self.assertAlmostEqual(opened.ledger.avg_price, 100.05)
        closed = apply_fill(opened.ledger, "sell", 10, 110.0, spec, 5.0)
        self.assertAlmostEqual(closed.realized_pnl, (1100 - 0.55) - 1000.5)
        self.assertAlmostEqual(closed.ledger.cash, 10_000 + closed.realized_pnl)
        self.assertEqual(closed.ledger.shares, 0.0)

    def test_partial_sell_releases_cost_pro_rata(self) -> None:
        spec = spec_for("AAPL")
        opened = apply_fill(Ledger(10_000.0), "buy", 10, 100.0, spec, 0.0)
        half = apply_fill(opened.ledger, "sell", 4, 110.0, spec, 0.0)
        self.assertAlmostEqual(half.realized_pnl, 40.0)
        self.assertAlmostEqual(half.ledger.cost, 600.0)
        self.assertAlmostEqual(half.ledger.avg_price, 100.0)
        self.assertAlmostEqual(mark_equity(half.ledger, 110.0, spec), 10_100.0, places=6)

    def test_sell_never_exceeds_position(self) -> None:
        spec = spec_for("AAPL")
        opened = apply_fill(Ledger(1000.0), "buy", 1, 100.0, spec, 0.0)
        closed = apply_fill(opened.ledger, "sell", 5, 100.0, spec, 0.0)
        self.assertEqual(closed.qty, 1.0)
        none = apply_fill(Ledger(1000.0), "sell", 1, 100.0, spec, 0.0)
        self.assertEqual(none.qty, 0.0)

    def test_recorded_fee_wins_over_recomputed_fee(self) -> None:
        spec = spec_for("AAPL")
        done = apply_fill(Ledger(1000.0), "buy", 1, 100.0, spec, 5.0, fee=1.25)
        self.assertEqual(done.fee, 1.25)
        self.assertAlmostEqual(done.ledger.cash, 1000 - 100 - 1.25)

    def test_affordable_qty_includes_fee(self) -> None:
        spec = spec_for("AAPL")
        qty = affordable_qty(1000.0, 100.0, spec, 10.0)
        done = apply_fill(Ledger(1000.0), "buy", qty, 100.0, spec, 10.0)
        self.assertAlmostEqual(done.ledger.cash, 0.0, places=6)


class ContractAccountingTests(unittest.TestCase):
    def test_es_point_is_fifty_dollars(self) -> None:
        es = spec_for("ES")
        opened = apply_fill(Ledger(50_000.0), "buy", 2, 7600.0, es, 5.0)
        self.assertAlmostEqual(opened.fee, 5.0)
        self.assertAlmostEqual(opened.ledger.cash, 50_000 - 5.0)
        self.assertAlmostEqual(opened.ledger.avg_price, 7600.0)
        self.assertAlmostEqual(mark_equity(opened.ledger, 7610.0, es), 50_000 - 5.0 + 2 * 50 * 10)
        self.assertAlmostEqual(unrealized_pnl(opened.ledger, 7610.0, es), 1000.0)
        closed = apply_fill(opened.ledger, "sell", 2, 7610.0, es, 5.0)
        self.assertAlmostEqual(closed.realized_pnl, 1000.0 - 5.0)
        self.assertAlmostEqual(closed.ledger.cash, 50_000 - 5.0 + 995.0)

    def test_partial_close_keeps_entry_price(self) -> None:
        mes = spec_for("MES")
        opened = apply_fill(Ledger(20_000.0), "buy", 4, 7600.0, mes, 5.0)
        part = apply_fill(opened.ledger, "sell", 1, 7590.0, mes, 5.0)
        self.assertAlmostEqual(part.realized_pnl, 1 * 5 * -10 - mes.fee_per_contract)
        self.assertEqual(part.ledger.shares, 3.0)
        self.assertAlmostEqual(part.ledger.avg_price, 7600.0)

    def test_contract_affordability_is_whole_contracts_on_margin(self) -> None:
        es = spec_for("ES")
        self.assertEqual(affordable_qty(10_000.0, 7600.0, es, 5.0), 0.0)
        self.assertEqual(affordable_qty(100_000.0, 7600.0, es, 5.0), 4.0)
        self.assertGreaterEqual(affordable_qty(10_000.0, 7600.0, spec_for("MES"), 5.0), 4.0)

    def test_legacy_fractional_book_matches_old_math_exactly(self) -> None:
        legacy = legacy_cash_spec(spec_for("ES"))
        qty = 1.3086
        opened = apply_fill(Ledger(10_000.0), "buy", qty, 7600.0, legacy, 5.0)
        notional = qty * 7600.0
        fee = notional * 0.0005
        self.assertAlmostEqual(opened.ledger.cash, 10_000 - notional - fee)
        closed = apply_fill(opened.ledger, "sell", qty, 7700.0, legacy, 5.0)
        self.assertAlmostEqual(closed.ledger.cash, 10_000 - notional - fee + qty * 7700.0 * (1 - 0.0005))


class DrawdownTests(unittest.TestCase):
    def test_peak_to_trough(self) -> None:
        self.assertAlmostEqual(drawdown([100, 120, 90, 110]), 0.25)
        self.assertEqual(drawdown([]), 0.0)
        self.assertEqual(drawdown([100, 110, 120]), 0.0)


if __name__ == "__main__":
    unittest.main()
