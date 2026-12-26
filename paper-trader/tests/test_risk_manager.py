import unittest

from paper_trader.risk_manager import check_entry, load_prefs_from_dict, position_size


class RiskManagerTests(unittest.TestCase):
    def test_daily_drawdown_blocks_new_buys(self):
        prefs = load_prefs_from_dict({"daily_drawdown_pct": 0.02})
        result = check_entry(
            {"equity": 9700, "day_start_equity": 10000, "week_start_equity": 10000, "price": 100, "trades": []},
            prefs,
        )
        self.assertFalse(result["ok"])
        self.assertTrue(any("Daily drawdown" in reason for reason in result["reasons"]))
        self.assertTrue(result["paper_only"])
        self.assertTrue(result["live_locked"])

    def test_wide_spread_blocks_only_when_bid_and_ask_exist(self):
        prefs = load_prefs_from_dict({"max_spread_bps": 15})
        blocked = check_entry(
            {"equity": 10000, "day_start_equity": 10000, "price": 100, "bid": 99, "ask": 101, "trades": []},
            prefs,
        )
        unread = check_entry(
            {"equity": 10000, "day_start_equity": 10000, "price": 100, "trades": []},
            prefs,
        )
        self.assertFalse(blocked["ok"])
        self.assertEqual(unread["spread_status"], "unread")
        self.assertTrue(unread["ok"])

    def test_position_size_uses_atr_risk_not_cash_all_in(self):
        sized = position_size(10000, 100, 2, load_prefs_from_dict({}))
        self.assertGreater(sized["shares"], 0)
        self.assertLess(sized["shares"] * 100, 10000)


if __name__ == "__main__":
    unittest.main()
