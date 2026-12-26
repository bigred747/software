import os
import sys
import unittest
from pathlib import Path

from paper_trader.broker_balance import broker_balance, paper_balance
from paper_trader.options_book import collapse_duplicate_working, contract_key, empty_book, find_contract, journal_rows, place_order, place_structure, record_fire, work_orders
from paper_trader.options_engine import pick_structure, rank_structures

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.master_option_finder import find_optimal_option_strike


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
        self.assertEqual(len(worked.get("fills_new") or []), 1)
        self.assertEqual(worked["fills_new"][0]["symbol"], "SPY")
        self.assertEqual(book["working"], [])
        self.assertEqual(book["fills"][0]["reason"], "option auto buy")

    def test_second_closed_session_buy_does_not_duplicate(self) -> None:
        book = empty_book(10000)
        first = place_order(
            book,
            symbol="SPY",
            expiration="2027-01-08",
            strike=725,
            right="CALL",
            side="buy",
            contracts=1,
            kind="market",
            limit=None,
            source="auto buy",
            contract=contract(expiration="2027-01-08", strike=725),
            session_open=False,
            now=3,
        )
        second = place_order(
            book,
            symbol="SPY",
            expiration="2027-01-08",
            strike=725,
            right="CALL",
            side="buy",
            contracts=1,
            kind="market",
            limit=None,
            source="auto buy",
            contract=contract(expiration="2027-01-08", strike=725),
            session_open=False,
            now=4,
        )
        self.assertTrue(first["ok"])
        self.assertTrue(second["ok"])
        self.assertEqual(len(book["working"]), 1)
        self.assertIn("already working", second["detail"])
        book["working"].append(dict(book["working"][0], id=99))
        self.assertEqual(collapse_duplicate_working(book), 1)
        self.assertEqual(len(book["working"]), 1)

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

    def test_fire_lands_in_journal_even_when_refused(self) -> None:
        book = empty_book(10000)
        record_fire(
            book,
            source="manual",
            symbol="AMZN",
            expiration="2027-01-15",
            strike=265,
            right="CALL",
            status="working",
            detail="options hours closed",
            price=4.2,
            now=10,
        )
        record_fire(
            book,
            source="auto buy",
            symbol="AMZN",
            status="refused",
            detail="Schwab option chain is unread.",
            now=11,
        )
        rows = journal_rows(book)
        reasons = [row["reason"] for row in rows["fills"]]
        self.assertTrue(any(reason.startswith("option manual fired · working") for reason in reasons))
        self.assertTrue(any(reason.startswith("option auto buy fired · refused") for reason in reasons))
        self.assertEqual(book["fills"], [])

    def test_find_contract_requires_the_same_strike(self) -> None:
        found = find_contract([contract()], "2026-12-22", 600, "CALL")
        missing = find_contract([contract()], "2026-12-22", 605, "CALL")
        self.assertIsNotNone(found)
        self.assertIsNone(missing)


class StrikeEngineTests(unittest.TestCase):
    def test_live_chain_keeps_expiry_and_real_strike(self) -> None:
        chain = [
            {
                "strike": 265,
                "type": "CALL",
                "bid": 4.0,
                "ask": 4.2,
                "oi": 800,
                "volume": 200,
                "delta": 0.58,
                "expiration": "2027-01-15",
                "dte": 26,
            }
        ]
        out = find_optimal_option_strike(
            ticker="AMZN",
            underlying_price=264.38,
            dte=26,
            strategy_mode="Long Call / Put",
            chain=chain,
            right="CALL",
        )
        self.assertEqual(out["chain_source"], "live")
        self.assertEqual(out["expiration"], "2027-01-15")
        self.assertEqual(out["dte"], 26)
        self.assertEqual(out["ladder"][0]["strike"], 265)
        self.assertTrue(out["ladder"][0]["buy_ok"])
        self.assertNotEqual(out["inputs"]["underlying_price"], 450)

    def test_empty_chain_stays_unread(self) -> None:
        out = find_optimal_option_strike(
            ticker="AMZN",
            underlying_price=264.38,
            strategy_mode="Long Call / Put",
            chain=[],
            right="PUT",
        )
        self.assertEqual(out["chain_source"], "unread")
        self.assertEqual(out["ladder"], [])
        self.assertEqual(out["option_type"], "PUT")


class BrokerBalanceTests(unittest.TestCase):
    def test_paper_uses_real_equity_not_a_sample_balance(self) -> None:
        row = paper_balance(9084.92, 9084.92, 10000)
        self.assertTrue(row["connected"])
        self.assertEqual(row["accountEquity"], 9084.92)
        self.assertNotEqual(row["accountEquity"], 25000)

    def test_credit_spread_and_butterfly_use_real_leg_quotes(self) -> None:
        def leg(strike, right, bid, ask, expiration="2027-01-15"):
            return {
                "symbol": "SPY",
                "right": right,
                "expiration": expiration,
                "strike": strike,
                "bid": bid,
                "ask": ask,
                "dte": 26,
                "delta": 0.28 if right == "PUT" else 0.50,
                "open_interest": 500,
                "volume": 80,
            }

        chain = [
            leg(590, "PUT", 1.4, 1.5),
            leg(580, "PUT", 0.6, 0.7),
            leg(600, "CALL", 4.0, 4.2),
            leg(610, "CALL", 2.0, 2.2),
            leg(620, "CALL", 0.8, 1.0),
            leg(595, "CALL", 5.5, 5.7),
            leg(605, "CALL", 3.0, 3.2),
        ]
        put_pick = pick_structure(chain, structure="PUT_CREDIT_SPREAD", spot=600)
        self.assertTrue(put_pick["ok"], put_pick)
        self.assertEqual(put_pick["expiration"], "2027-01-15")
        quotes = {contract_key("SPY", row["expiration"], row["strike"], row["right"]): row for row in chain}
        book = empty_book(10000)
        opened = place_structure(
            book,
            structure="PUT_CREDIT_SPREAD",
            symbol="SPY",
            expiration=put_pick["expiration"],
            legs=put_pick["legs"],
            side="sell",
            contracts=1,
            source="manual",
            quotes=quotes,
            session_open=True,
            now=8,
        )
        self.assertTrue(opened["filled"], opened)
        self.assertGreater(book["cash"], 10000)
        refused = place_structure(
            book,
            structure="CALL_BUTTERFLY",
            symbol="SPY",
            expiration="2027-01-15",
            legs=put_pick["legs"],
            side="sell",
            contracts=1,
            source="manual",
            quotes=quotes,
            session_open=True,
            now=9,
        )
        self.assertFalse(refused["ok"])
        self.assertIn("buy only", refused["detail"])
        fly = pick_structure(chain, structure="CALL_BUTTERFLY", spot=600)
        self.assertTrue(fly["ok"], fly)
        bought = place_structure(
            book,
            structure="CALL_BUTTERFLY",
            symbol="SPY",
            expiration=fly["expiration"],
            legs=fly["legs"],
            side="buy",
            contracts=1,
            source="manual",
            quotes=quotes,
            session_open=True,
            now=10,
        )
        self.assertTrue(bought["filled"], bought)
        missing = dict(quotes)
        missing.pop(next(iter(missing)))
        unread = place_structure(
            empty_book(10000),
            structure="PUT_CREDIT_SPREAD",
            symbol="SPY",
            expiration=put_pick["expiration"],
            legs=put_pick["legs"],
            side="sell",
            contracts=1,
            source="manual",
            quotes={},
            session_open=True,
            now=11,
        )
        self.assertFalse(unread["ok"])
        self.assertIn("unread", unread["detail"])
        ranked = rank_structures(chain, spot=600)
        self.assertTrue(ranked)
        self.assertEqual(ranked[0]["rank"], 1)
        self.assertLessEqual(len(ranked), 3)
        self.assertTrue(all(row.get("ok") for row in ranked))

    def test_missing_alpaca_keys_stay_unread(self) -> None:
        os.environ.pop("ALPACA_API_KEY", None)
        os.environ.pop("ALPACA_SECRET_KEY", None)
        row = broker_balance("ALPACA")
        self.assertFalse(row["connected"])
        self.assertIsNone(row["accountEquity"])
        self.assertIn("missing", row["error"])


if __name__ == "__main__":
    unittest.main()
