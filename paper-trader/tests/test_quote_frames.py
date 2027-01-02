"""Fallback ranges, stale cache, and calendar-correct bars. Offline."""

from __future__ import annotations

import io
import sys
import time
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paper_trader import quote_frames, quotes, zones
from paper_trader.model import Bar

NY = ZoneInfo("America/New_York")


def ts(*args, tz=NY):
    return int(datetime(*args, tzinfo=tz).timestamp())


def chart(stamps, grain="1d", kind="EQUITY", zone="America/New_York", closes=None, volumes=None, when=None, price=None):
    closes = closes or [100.0 + i for i in range(len(stamps))]
    meta = {"gmtoffset": -18000, "exchangeTimezoneName": zone, "dataGranularity": grain, "instrumentType": kind,
            "exchangeName": "X", "regularMarketTime": when or (stamps[-1] if stamps else 0)}
    if price:
        meta["regularMarketPrice"] = price
    q = {"open": list(closes), "high": [c + 1 for c in closes], "low": [c - 1 for c in closes], "close": list(closes),
         "volume": volumes or [10] * len(stamps)}
    return {"chart": {"result": [{"meta": meta, "timestamp": stamps, "indicators": {"quote": [q]}}]}}


def daily(n=60, when=None):
    start = ts(2026, 1, 1, 9, 30)
    return chart([start + i * 86400 for i in range(n)], when=when, price=150.0)


class Base(unittest.TestCase):
    def setUp(self):
        for store in (quotes._CACHE, quotes._GOOD, quotes._FAILED, quotes._ROUTES, quotes._FLIGHTS):
            store.clear()
            self.addCleanup(store.clear)


class ParseTests(Base):
    def test_summer_bars_keep_the_open(self):
        stamps = [ts(2026, 7, 6, 9, 30) + i * 300 for i in range(78)]
        bars, _ = quotes.parse_chart(chart(stamps, "5m"), True, "5m")
        self.assertEqual(bars[0].date, "2026-07-06 09:30")
        self.assertEqual(len(quotes.aggregate_session(bars, 195, "AAPL")), 2)

    def test_futures_daily_and_monthly_dates(self):
        bars, _ = quotes.parse_chart(chart([ts(2026, 7, 6), ts(2026, 7, 7)], kind="FUTURE"), False, "1d")
        self.assertEqual([b.date for b in bars], ["2026-07-06", "2026-07-07"])
        bars, _ = quotes.parse_chart(chart([ts(2026, 7, 1), ts(2026, 8, 1)], "1mo"), False, "1mo")
        self.assertEqual([b.date for b in bars], ["2026-07-01", "2026-08-01"])

    def test_trailing_duplicates_fold(self):
        raw = chart([ts(2026, 12, 21), ts(2026, 12, 28), ts(2026, 12, 30, 11)], "1wk", volumes=[50, 40, 15])
        bars, _ = quotes.parse_chart(raw, False, "1wk")
        self.assertEqual([b.date for b in bars], ["2026-12-21", "2026-12-28"])
        self.assertEqual((bars[-1].close, bars[-1].volume), (102.0, 40))
        raw = chart([ts(2026, 11, 1), ts(2026, 12, 1), ts(2026, 12, 30, 11)], "1mo")
        self.assertEqual(len(quotes.parse_chart(raw, False, "1mo")[0]), 2)
        start = ts(2026, 12, 30, 10)
        bars, _ = quotes.parse_chart(chart([start, start + 300, start + 437], "5m"), True, "5m")
        self.assertEqual([b.date for b in bars], ["2026-12-30 10:00", "2026-12-30 10:05"])
        self.assertEqual(bars[-1].close, 102.0)
        close = ts(2026, 12, 30, 15, 55)
        bars, _ = quotes.parse_chart(chart([close, close + 300], "5m", volumes=[10, 0]), True, "5m")
        self.assertEqual(len(bars), 1)

    def test_weekly_grain_is_regrouped_into_months(self):
        start = ts(2026, 6, 1, tz=timezone.utc)
        raw = chart([start + i * 7 * 86400 for i in range(8)], "1wk", "CRYPTOCURRENCY", "UTC")
        bars, _ = quotes.parse_chart(raw, False, "1mo")
        self.assertEqual([b.date for b in bars], ["2026-06-01", "2026-07-01"])

    def test_explicit_periods(self):
        self.assertTrue(quote_frames.span_query("all", 1000).startswith("period1=0&period2="))
        self.assertIn("period1=", quote_frames.span_query("5y-cal", time.time()))

    def test_24h_sessions(self):
        def series(start, n):
            return [Bar((start + timedelta(minutes=5 * i)).strftime("%Y-%m-%d %H:%M"), 1, 2, 1, 2, 1) for i in range(n)]
        out = quotes.aggregate_session(series(datetime(2026, 12, 27, 18), 23 * 12), 195, "ES")
        self.assertEqual(len(out), 7)
        self.assertEqual(out[1].date, "2026-12-28 00:25")  # crosses midnight
        out = quotes.aggregate_session(series(datetime(2026, 12, 26), 288), 39, "BTC-USD")
        self.assertEqual(len(out), 37)
        self.assertEqual(sum(b.volume for b in out), 288)

    def test_bundled_zones(self):
        for key in ("America/Chicago", "America/Los_Angeles", "America/Toronto", "Europe/London", "UTC"):
            with open(zones._ZONE_ROOT / key, "rb") as handle:
                ZoneInfo.from_file(handle, key=key)


class FetchTests(Base):
    def test_empty_range_falls_back_and_is_remembered(self):
        calls = []
        start = ts(2026, 12, 30, 10)

        def fake(yahoo, interval, span, refresh=False):
            calls.append(span)
            return chart([] if span == "5d" else [start, start + 60], "1m")

        with patch.object(quotes, "_request", fake):
            self.assertEqual(len(quotes.fetch_frame("AAPL", "1m")["bars"]), 2)
            quotes.fetch_frame("AAPL", "1m")
        self.assertEqual(calls, ["5d", "7d", "7d"])

    def test_futures_without_daily_use_hourly(self):
        start = datetime(2026, 6, 1, tzinfo=NY)
        stamps = [int((start + timedelta(hours=i)).timestamp()) for i in range(24 * 90)
                  if (start + timedelta(hours=i)).weekday() < 5]

        def fake(yahoo, interval, span, refresh=False):
            return chart(stamps, "1h", "FUTURE") if interval == "60m" else chart([], interval, "FUTURE")

        with patch.object(quotes, "_request", fake):
            out = quotes.fetch_frame("MCL", "1D")
            self.assertEqual(out["source"], "hourly")
            self.assertGreater(len(quotes.load_bars("MCL")), 40)
            self.assertTrue(quotes.fetch_frame("MCL", "1M")["bars"][0]["date"].endswith("-01"))

    def test_intraday_cap(self):
        start = ts(2026, 12, 1, tz=timezone.utc)
        raw = chart([start + i * 300 for i in range(3000)], "5m", "CRYPTOCURRENCY", "UTC")
        with patch.object(quotes, "_request", lambda *a, **k: raw):
            self.assertEqual(len(quotes.fetch_frame("BTC-USD", "5m")["bars"]), quote_frames.MAX_INTRADAY_BARS)

    def test_stale_bars_never_enable_a_buy(self):
        raw = daily(when=int(time.time()))
        with patch.object(quotes, "_request", lambda *a, **k: raw):
            good = quotes.fetch_frame("AAPL", "1D")
            self.assertEqual(quotes.buy_quote_block("AAPL"), "")
        with patch.object(quotes, "_request", side_effect=quotes.FeedDown("down")):
            old = quotes.fetch_frame("AAPL", "1D", refresh=True)
            self.assertTrue(old["stale"])
            self.assertEqual(old["bars"], good["bars"])
            self.assertFalse(good["stale"])
            self.assertIn("stale", quotes.buy_quote_block("AAPL"))
            self.assertIn("stale", quotes.buy_quote_block("AAPL", refresh=False))
            with self.assertRaises(ValueError):
                quotes.load_bars("AAPL")
            with self.assertRaises(ValueError):
                quotes.quote_as_of("AAPL")
            with self.assertRaises(ValueError):
                quotes.fetch_frame("MSFT", "1D")
        with patch.object(quotes, "_request", lambda *a, **k: raw):
            self.assertFalse(quotes.fetch_frame("AAPL", "1D", refresh=True)["stale"])

    def test_retry_once(self):
        busy = urllib.error.HTTPError("u", 503, "busy", {}, io.BytesIO())
        with patch.object(quotes, "_RETRY_WAIT", 0), patch.object(quotes, "_get_json", side_effect=[busy, {"ok": 1}]) as get:
            self.assertEqual(quotes._request("AAPL", "1d", "2y", True), {"ok": 1})
            self.assertEqual(get.call_count, 2)
        with patch.object(quotes, "_RETRY_WAIT", 0), patch.object(quotes, "_get_json", side_effect=ConnectionResetError()):
            with self.assertRaises(quotes.FeedDown):
                quotes._request("AAPL", "1d", "2y", True)

    def test_share_class_symbol(self):
        self.assertEqual(quotes.yahoo_symbol("BRK.B"), "BRK-B")


class SessionTests(Base):
    def test_futures_box(self):
        meta = {"regularMarketPrice": 7000.0, "regularMarketTime": ts(2026, 12, 31, 16, 59)}
        row = quotes.session_price_from_chart("ES", [], [], meta, now=datetime(2027, 1, 2, 12, tzinfo=NY))
        self.assertEqual((row["ok"], row["label"], row["price"], row["live"]), (True, "FUTURES CLOSED", 7000.0, False))
        now = datetime(2026, 12, 29, 22, tzinfo=NY)
        row = quotes.session_price_from_chart("ES", [int(now.timestamp()) - 30], [7001.0], {}, now=now)
        self.assertEqual((row["label"], row["live"]), ("FUTURES SESSION", True))
        self.assertFalse(quotes.session_price_from_chart("ES", [], [], {}, now=now)["ok"])


if __name__ == "__main__":
    unittest.main()
