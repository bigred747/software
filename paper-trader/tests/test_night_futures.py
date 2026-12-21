import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from paper_trader.model import Bar
from paper_trader.night_futures import buy_block, night_read, rank_night
from paper_trader.session_guard import futures_night_open, order_block

ET = ZoneInfo("America/New_York")


def rising_bars(start: float = 100.0) -> list[Bar]:
    bars: list[Bar] = []
    day = datetime(2026, 11, 2, tzinfo=timezone.utc)
    price = start
    for index in range(30):
        price = start + index
        stamp = (day + timedelta(days=index)).date().isoformat()
        bars.append(Bar(stamp, price - 0.4, price + 0.3, price - 0.6, price, 1000))
    return bars


def falling_bars() -> list[Bar]:
    bars = rising_bars(140.0)
    out: list[Bar] = []
    price = 140.0
    for bar in bars:
        price -= 1.0
        out.append(Bar(bar.date, price + 0.4, price + 0.6, price - 0.3, price, bar.volume))
    return out


class NightFuturesTests(unittest.TestCase):
    def test_sunday_night_futures_session_is_open_after_six(self) -> None:
        self.assertTrue(futures_night_open(datetime(2026, 12, 20, 20, 52, tzinfo=ET)))
        self.assertFalse(futures_night_open(datetime(2026, 12, 20, 17, 0, tzinfo=ET)))
        self.assertFalse(futures_night_open(datetime(2026, 12, 19, 21, 0, tzinfo=ET)))

    def test_after_hours_button_allows_sunday_futures_and_still_blocks_stock(self) -> None:
        night = datetime(2026, 12, 20, 20, 52, tzinfo=ET)
        self.assertIn("MARKET CLOSED", order_block("ES", "market", now=night))
        self.assertEqual(order_block("ES", "market", now=night, after_hours=True), "")
        self.assertIn("MARKET CLOSED", order_block("AMZN", "market", now=night, after_hours=True))

    def test_green_future_ranks_ahead_and_red_buy_is_blocked(self) -> None:
        green = night_read("ES", rising_bars(), 130.0)
        red = night_read("NQ", falling_bars(), 110.0)
        self.assertTrue(green["green"])
        self.assertFalse(red["green"])
        ranked = rank_night([red, green])
        self.assertEqual(ranked[0]["symbol"], "ES")
        self.assertEqual(ranked[0]["rank"], 1)
        self.assertIn("RED", buy_block("NQ", falling_bars(), 110.0))
        self.assertEqual(buy_block("ES", rising_bars(), 130.0), "")


if __name__ == "__main__":
    unittest.main()
