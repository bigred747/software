import unittest
from datetime import date, datetime, timezone

from paper_trader import clock


class CalendarTests(unittest.TestCase):
    def test_nyse_holidays_2026(self) -> None:
        days = clock.nyse_holidays(2026)
        for expected in (
            date(2026, 1, 1),
            date(2026, 1, 19),
            date(2026, 2, 16),
            date(2026, 4, 3),
            date(2026, 5, 25),
            date(2026, 6, 19),
            date(2026, 7, 3),
            date(2026, 9, 7),
            date(2026, 11, 26),
            date(2026, 12, 25),
        ):
            self.assertIn(expected, days)
        self.assertEqual(len(days), 10)

    def test_saturday_holiday_is_not_observed_the_prior_friday_for_new_year(self) -> None:
        self.assertNotIn(date(2021, 12, 31), clock.nyse_holidays(2021))
        self.assertNotIn(date(2022, 1, 1), clock.nyse_holidays(2022))

    def test_next_session_day_skips_weekends_and_holidays(self) -> None:
        self.assertEqual(clock.next_session_day("AAPL", "2026-07-02"), "2026-07-06")
        self.assertEqual(clock.next_session_day("AAPL", "2026-11-27"), "2026-11-30")
        self.assertEqual(clock.next_session_day("ES", "2026-12-24"), "2026-12-28")
        self.assertEqual(clock.next_session_day("BTC-USD", "2026-12-12"), "2026-12-13")

    def test_equity_session_open_and_closed(self) -> None:
        open_now = clock.session_status("AAPL", datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc))
        self.assertTrue(open_now["open"])
        night = clock.session_status("AAPL", datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc))
        self.assertFalse(night["open"])
        self.assertTrue(night["next_open"].startswith("2026-12-14T14:30"))
        holiday = clock.session_status("AAPL", datetime(2026, 12, 25, 16, 0, tzinfo=timezone.utc))
        self.assertFalse(holiday["open"])
        self.assertEqual(holiday["reason"], "weekend or market holiday")

    def test_early_close_day_ends_at_one(self) -> None:
        self.assertIn(date(2026, 11, 27), clock.nyse_early_close_days(2026))
        after = clock.session_status("AAPL", datetime(2026, 11, 27, 19, 0, tzinfo=timezone.utc))
        self.assertFalse(after["open"])

    def test_futures_have_a_maintenance_break_and_sunday_open(self) -> None:
        sunday_before = clock.session_status("ES", datetime(2026, 12, 13, 22, 0, tzinfo=timezone.utc))
        self.assertFalse(sunday_before["open"])
        self.assertEqual(sunday_before["next_open"], "2026-12-13T23:00:00Z")
        self.assertTrue(clock.session_status("ES", datetime(2026, 12, 13, 23, 30, tzinfo=timezone.utc))["open"])
        break_time = clock.session_status("ES", datetime(2026, 12, 15, 22, 30, tzinfo=timezone.utc))
        self.assertFalse(break_time["open"])
        self.assertEqual(break_time["reason"], "daily maintenance break")

    def test_crypto_never_closes(self) -> None:
        self.assertTrue(clock.session_status("BTC-USD", datetime(2026, 12, 25, 3, 0, tzinfo=timezone.utc))["open"])


if __name__ == "__main__":
    unittest.main()
