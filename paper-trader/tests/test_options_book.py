import os
import unittest

from paper_trader.broker_balance import broker_balance, paper_balance
from paper_trader.options_book import empty_book, find_contract, place_order, work_orders


def contract(**extra):
    row = {
        "symbol": "SPY",
        "right": "CALL",
        "expiration": "2026-12-22",
        "strike": 600,
        "bid": 2.0,
        "ask": 2.2,
    }
    row.update(extra)
    return row


class OptionsBookTests(unittest.TestCase):
    def test_buy_uses_ask_and_sell_uses_bid(self) -> None:
        book = empty_book(10000)
        bought = place_order(
            book,
            symbol="SPY",
            expiration="2026-12-22",
            strike=600,
            right="CALL",
            side="buy",
            contracts=1,
            kind="market",
            limit=None,
            source="manual",
            contract=contract(),
            session_open=True,
            now=1,
        )
        self.assertTrue(bought["ok"])
        self.assertTrue(bought["filled"])
        self.assertEqual(bought["fill"]["price"], 2.2)
        self.assertAlmostEqual(book["cash"], 10000 - 220)
        sold = place_order(
            book,
            symbol="SPY",
            expiration="2026-12-22",
            strike=600,
            right="CALL",
            side="sell",
            contracts=1,
            kind="market",
            limit=None,
            source="manual",
            contract=contract(),
            session_open=True,
            now=2,
        )
        self.assertTrue(sold["filled"])
        self.assertEqual(sold["fill"]["price"], 2.0)
        self.assertAlmostEqual(sold["fill"]["pnl"], -20)
        self.assertEqual(book["positions"], [])

    def test_missing_ask_invents_nothing(self) -> None:
        book = empty_book(10000)
        refused = place_order(
            book,
            symbol="SPY",
            expiration="2026-12-22",
            strike=600,
            right="CALL",
            side="buy",
            contracts=1,
            kind="market",
            limit=None,
            source="manual",
            contract=contract(ask=None),
            session_open=True,
        )
        self.assertFalse(refused["ok"])
        self.assertEqual(book["fills"], [])
        self.assertEqual(book["cash"], 10000)

    def test_closed_session_stays_working_until_quote_fills(self) -> None:
        book = empty_book(10000)
        placed = place_order(
            book,
            symbol="SPY",
            expiration="2026-12-22",
            strike=600,
            right="CALL",
            side="buy",
            contracts=1,
            kind="market",
            limit=None,
            source="auto buy",
            contract=contract(),
            session_open=False,
            now=3,
        )
        self.assertTrue(placed["ok"])
        self.assertFalse(placed["filled"])
        self.assertEqual(len(book["working"]), 1)
        key = book["working"][0]["key"]
        worked = work_orders(book, {key: contract()}, session_open=True, now=4)
        self.assertEqual(worked["filled"], 1)
        self.assertEqual(book["working"], [])
        self.assertEqual(book["fills"][0]["reason"], "option auto buy")

    def test_working_buy_keeps_stop_until_the_fill(self) -> None:
        book = empty_book(10000)
        placed = place_order(
            book,
            symbol="SPY",
            expiration="2026-12-22",
            strike=600,
            right="CALL",
            side="buy",
            contracts=1,
            kind="market",
            limit=None,
            source="manual",
            contract=contract(),
            session_open=False,
            now=5,
            stop=1.4,
            tp1=3.0,
        )
        self.assertFalse(placed["filled"])
        key = book["working"][0]["key"]
        work_orders(book, {key: contract()}, session_open=True, now=6)
        self.assertEqual(book["positions"][0]["stop"], 1.4)
        self.assertEqual(book["positions"][0]["tp1"], 3.0)

    def test_find_contract_requires_the_same_strike(self) -> None:
        found = find_contract([contract()], "2026-12-22", 600, "CALL")
        missing = find_contract([contract()], "2026-12-22", 605, "CALL")
        self.assertIsNotNone(found)
        self.assertIsNone(missing)


class BrokerBalanceTests(unittest.TestCase):
    def test_paper_uses_real_equity_not_a_sample_balance(self) -> None:
        row = paper_balance(9084.92, 9084.92, 10000)
        self.assertTrue(row["connected"])
        self.assertEqual(row["accountEquity"], 9084.92)
        self.assertNotEqual(row["accountEquity"], 25000)

    def test_missing_alpaca_keys_stay_unread(self) -> None:
        os.environ.pop("ALPACA_API_KEY", None)
        os.environ.pop("ALPACA_SECRET_KEY", None)
        row = broker_balance("ALPACA")
        self.assertFalse(row["connected"])
        self.assertIsNone(row["accountEquity"])
        self.assertIn("missing", row["error"])


if __name__ == "__main__":
    unittest.main()
