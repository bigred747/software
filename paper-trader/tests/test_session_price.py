import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from paper_trader.quotes import session_price_from_chart

ET = ZoneInfo("America/New_York")


def _stamp(moment: datetime) -> int:
    return int(moment.timestamp())


class SessionPriceTests(unittest.TestCase):
    def test_after_hours_box_uses_the_last_real_after_hours_print(self) -> None:
        regular = datetime(2026, 12, 18, 15, 59, tzinfo=ET)
        after = datetime(2026, 12, 18, 19, 59, 52, tzinfo=ET)
        now = datetime(2026, 12, 20, 20, 54, tzinfo=ET)
        row = session_price_from_chart(
            "AMZN",
            [_stamp(regular), _stamp(after)],
            [264.38, 266.17],
            {"regularMarketPrice": 264.38},
            now=now,
        )
        self.assertTrue(row["ok"])
        self.assertEqual(row["mode"], "after_hours")
        self.assertEqual(row["label"], "AFTER HOURS")
        self.assertEqual(row["price"], 266.17)
        self.assertFalse(row["live"])
        self.assertIn("switches to regular hours", row["detail"])

    def test_regular_open_switches_the_box_off_the_after_hours_print(self) -> None:
        after = datetime(2026, 12, 18, 19, 59, 52, tzinfo=ET)
        opened = datetime(2026, 12, 21, 9, 31, tzinfo=ET)
        now = datetime(2026, 12, 21, 9, 32, tzinfo=ET)
        row = session_price_from_chart(
            "AMZN",
            [_stamp(after), _stamp(opened)],
            [266.17, 265.10],
            {"regularMarketPrice": 265.10, "regularMarketTime": _stamp(opened)},
            now=now,
        )
        self.assertTrue(row["ok"])
        self.assertEqual(row["mode"], "regular")
        self.assertEqual(row["label"], "REGULAR HOURS")
        self.assertEqual(row["price"], 265.10)

    def test_missing_after_hours_print_stays_unread(self) -> None:
        now = datetime(2026, 12, 21, 16, 30, tzinfo=ET)
        cash = datetime(2026, 12, 21, 15, 59, tzinfo=ET)
        row = session_price_from_chart("AMZN", [_stamp(cash)], [264.38], {}, now=now)
        self.assertFalse(row["ok"])
        self.assertIsNone(row["price"])
        self.assertIn("unread", row["detail"])

    def test_live_after_hours_print_is_marked_live(self) -> None:
        now = datetime(2026, 12, 21, 16, 31, tzinfo=ET)
        printed = datetime(2026, 12, 21, 16, 30, 20, tzinfo=ET)
        row = session_price_from_chart("SPY", [_stamp(printed)], [728.41], {}, now=now)
        self.assertTrue(row["ok"])
        self.assertTrue(row["live"])
        self.assertEqual(row["price"], 728.41)
        self.assertEqual(row["best_buy"], 728.41)


if __name__ == "__main__":
    unittest.main()
