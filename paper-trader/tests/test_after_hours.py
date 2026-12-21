import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from paper_trader.quotes import after_hours_print
from paper_trader.session_guard import after_hours_window, order_block

ET = ZoneInfo("America/New_York")


class AfterHoursTests(unittest.TestCase):
    def test_window_is_weekday_four_to_eight(self) -> None:
        self.assertTrue(after_hours_window(datetime(2026, 12, 21, 16, 30, tzinfo=ET)))
        self.assertFalse(after_hours_window(datetime(2026, 12, 21, 15, 59, tzinfo=ET)))
        self.assertFalse(after_hours_window(datetime(2026, 12, 21, 20, 0, tzinfo=ET)))
        self.assertFalse(after_hours_window(datetime(2026, 12, 20, 16, 30, tzinfo=ET)))

    def test_button_allows_paper_market_only_inside_the_window(self) -> None:
        late = datetime(2026, 12, 21, 16, 30, tzinfo=ET)
        weekend = datetime(2026, 12, 20, 16, 30, tzinfo=ET)
        self.assertIn("limit-only", order_block("SPY", "market", now=late))
        self.assertEqual(order_block("SPY", "market", now=late, after_hours=True), "")
        self.assertIn("MARKET CLOSED", order_block("SPY", "market", now=weekend, after_hours=True))
        self.assertIn("Options stay closed", order_block("AAPL", "market", asset="option", now=late, after_hours=True))

    def test_print_uses_a_fresh_after_hours_bar_and_refuses_a_missing_one(self) -> None:
        now = datetime(2026, 12, 21, 16, 31, tzinfo=ET)
        stamp = int(datetime(2026, 12, 21, 16, 30, 30, tzinfo=ET).timestamp())
        fresh = after_hours_print([stamp], [101.25], now=now)
        self.assertTrue(fresh["ok"])
        self.assertEqual(fresh["price"], 101.25)
        missing = after_hours_print([], [], now=now)
        self.assertFalse(missing["ok"])
        self.assertIn("unread", missing["detail"])
        old = after_hours_print([stamp - 600], [101.25], now=now)
        self.assertFalse(old["ok"])
        cash_close = int(datetime(2026, 12, 21, 15, 59, tzinfo=ET).timestamp())
        self.assertFalse(after_hours_print([cash_close], [100.0], now=now)["ok"])


if __name__ == "__main__":
    unittest.main()
