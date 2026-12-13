import unittest

from paper_trader import instruments as ins
from paper_trader.instruments import InstrumentError


class InstrumentSpecTests(unittest.TestCase):
    def test_futures_roots_carry_multiplier_tick_and_margin(self) -> None:
        es = ins.spec_for("ES")
        self.assertTrue(es.is_contract)
        self.assertEqual((es.multiplier, es.tick_size, es.qty_step), (50.0, 0.25, 1.0))
        self.assertEqual(ins.spec_for("MES").multiplier, 5.0)
        self.assertEqual(ins.spec_for("RTY").tick_size, 0.10)
        self.assertEqual(ins.spec_for("ES=F").symbol, "ES=F")
        self.assertTrue(ins.spec_for("ES=F").is_contract)

    def test_stocks_and_crypto_stay_fractional_cash_products(self) -> None:
        aapl = ins.spec_for("AAPL")
        self.assertFalse(aapl.is_contract)
        self.assertEqual(aapl.accounting, "cash")
        self.assertEqual(aapl.multiplier, 1.0)
        btc = ins.spec_for("BTC-USD", price=47_800)
        self.assertEqual(btc.session, ins.SESSION_24X7)
        self.assertLess(btc.max_quote_age_s, aapl.max_quote_age_s)

    def test_prices_snap_to_tick_without_float_drift(self) -> None:
        es = ins.spec_for("ES")
        self.assertEqual(ins.round_price(7630.69, es), 7630.75)
        self.assertEqual(ins.round_price(7630.69, es, "down"), 7630.5)
        self.assertEqual(ins.round_price(7630.51, es, "up"), 7630.75)
        self.assertTrue(ins.is_on_tick(7630.25, es))
        self.assertFalse(ins.is_on_tick(7630.3, es))
        rty = ins.spec_for("RTY")
        self.assertEqual(ins.round_price(2201.37, rty), 2201.4)

    def test_new_futures_orders_must_be_whole_contracts(self) -> None:
        es = ins.spec_for("ES")
        self.assertEqual(ins.validate_new_order_qty(2.0, es), 2.0)
        with self.assertRaises(InstrumentError):
            ins.validate_new_order_qty(1.3086, es)
        with self.assertRaises(InstrumentError):
            ins.validate_new_order_qty(0.0, es)
        self.assertAlmostEqual(ins.validate_new_order_qty(1.23456789, ins.spec_for("AAPL")), 1.2345)

    def test_margin_fee_and_slippage_use_contract_terms(self) -> None:
        es = ins.spec_for("ES")
        self.assertAlmostEqual(ins.margin_required(7600, 1, es), 7600 * 50 * es.margin_pct)
        self.assertEqual(ins.fee_for(2, 7600, es, 5.0), 2 * es.fee_per_contract)
        self.assertEqual(ins.slipped_price(7638.07, "buy", es, 5.0), 7638.5)
        self.assertEqual(ins.slipped_price(7638.07, "sell", es, 5.0), 7637.75)
        aapl = ins.spec_for("AAPL")
        self.assertAlmostEqual(ins.slipped_price(100.0, "buy", aapl, 5.0), 100.05)
        self.assertAlmostEqual(ins.fee_for(10, 100.0, aapl, 5.0), 0.5)

    def test_legacy_spec_is_fractional_and_unleveraged(self) -> None:
        legacy = ins.legacy_cash_spec(ins.spec_for("ES"))
        self.assertFalse(legacy.is_contract)
        self.assertEqual((legacy.multiplier, legacy.margin_pct), (1.0, 1.0))
        self.assertEqual(ins.fee_for(1.3086, 7600, legacy, 5.0), 1.3086 * 7600 * 5.0 / 10_000)


if __name__ == "__main__":
    unittest.main()
