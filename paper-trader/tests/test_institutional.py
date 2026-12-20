import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from paper_trader.brackets import plan
from paper_trader.options_engine import choose_style, expected_move, liquidity_reason, parse_schwab_chain, select_best
from paper_trader.session_guard import options_window_open, order_block, session_state
from paper_trader.shadow_exec import adaptive_limit, shadow_fill
from paper_trader.schwab_client import cancel_order, option_chain, quote, token_countdown

ET = ZoneInfo("America/New_York")


def liquid(right="CALL", strike=100, delta=0.55, dte=3, bid=2.0, ask=2.1):
    return {
        "symbol": "SPY",
        "right": right,
        "expiration": "2026-12-22",
        "dte": dte,
        "strike": strike,
        "bid": bid,
        "ask": ask,
        "delta": delta if right == "CALL" else -delta,
        "gamma": 0.02,
        "theta": -0.04,
        "vega": 0.1,
        "rho": 0.01,
        "iv": 0.18,
        "open_interest": 800,
        "volume": 120,
    }


class InstitutionalTests(unittest.TestCase):
    def test_core_allows_market_and_weekend_blocks(self) -> None:
        core = datetime(2026, 12, 16, 11, 0, tzinfo=ET)  # Wednesday
        weekend = datetime(2026, 12, 20, 1, 0, tzinfo=ET)  # Sunday morning
        overnight = datetime(2026, 12, 16, 22, 0, tzinfo=ET)
        self.assertEqual(session_state(core)["pill"], "CORE OPEN")
        self.assertEqual(order_block("SPY", "market", now=core), "")
        self.assertIn("MARKET CLOSED", order_block("SPY", "limit", now=weekend))
        self.assertIn("limit-only", order_block("SPY", "market", now=overnight))
        self.assertEqual(order_block("SPY", "limit", now=overnight), "")
        self.assertEqual(order_block("BTC-USD", "market", now=weekend), "")

    def test_options_close_after_regular_hours(self) -> None:
        late = datetime(2026, 12, 16, 16, 5, tzinfo=ET)
        self.assertFalse(options_window_open("AAPL", late))
        self.assertTrue(options_window_open("SPY", late))
        self.assertIn("Options stay closed", order_block("AAPL", "limit", asset="option", now=late))

    def test_shadow_fill_uses_bid_ask_and_does_not_invent(self) -> None:
        measured = shadow_fill("buy", 100, 99.5, 100.5)
        self.assertEqual(measured["spread_status"], "measured")
        self.assertGreater(measured["price"], 100.5)
        unread = shadow_fill("buy", 100, None, None)
        self.assertEqual(unread["spread_status"], "unread")
        self.assertIsNone(unread["bid"])
        self.assertAlmostEqual(adaptive_limit(99.0, 101.0, "buy"), 99.8)

    def test_options_engine_gates_and_styles(self) -> None:
        self.assertIn("Open interest", liquidity_reason({"open_interest": 10, "volume": 80, "bid": 1, "ask": 1.02}))
        self.assertEqual(choose_style("AUTO", iv_rank=62), "SPREADS")
        self.assertEqual(choose_style("AUTO", rvol=2.6, squeeze_break=True), "SCALP")
        self.assertAlmostEqual(expected_move(100, 0.2, 365), 20)
        scalp = select_best([liquid(dte=3, delta=0.55)], style="SCALP", spot=100, equity=10000)
        self.assertTrue(scalp["ok"])
        self.assertEqual(scalp["dte"], 3)
        swing = select_best([liquid(dte=21, delta=0.60)], style="SWING", spot=100, equity=10000)
        self.assertTrue(swing["ok"])
        wide = liquid(dte=3, bid=1.0, ask=1.5)
        refused = select_best([wide], style="SCALP", spot=100, equity=10000)
        self.assertFalse(refused["ok"])

    def test_chain_parser_keeps_missing_greeks_unread(self) -> None:
        payload = {
            "callExpDateMap": {
                "2026-12-22:3": {
                    "100.0": [{"strikePrice": 100, "bid": 2.0, "ask": 2.1, "openInterest": 400, "totalVolume": 80}]
                }
            }
        }
        rows = parse_schwab_chain(payload, "SPY")
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["delta"])
        self.assertEqual(rows[0]["dte"], 3)

    def test_token_countdown_hides_secrets_and_client_reads_quote(self) -> None:
        snap = token_countdown({"access_token": "secret-token", "refresh_token": "secret-refresh", "expires_at": 0, "refresh_token_at": 0})
        blob = str(snap)
        self.assertNotIn("secret-token", blob)
        self.assertNotIn("secret-refresh", blob)

        def transport(method, url, token, body):
            if "quotes" in url:
                return 200, '{"SPY":{"quote":{"lastPrice":10,"bidPrice":9.9,"askPrice":10.1,"totalVolume":5}}}', ""
            if "chains" in url:
                return 200, '{"underlyingPrice":10,"callExpDateMap":{"2026-12-22:3":{"10.0":[{"strikePrice":10,"bid":1,"ask":1.05,"delta":0.55,"openInterest":400,"totalVolume":90,"volatility":20}]}}}', ""
            if method == "DELETE":
                return 200, "", ""
            if "accountNumbers" in url:
                return 200, '[{"hashValue":"abc"}]', ""
            return 200, "[]", ""

        quoted = quote("SPY", token="t", transport=transport)
        self.assertTrue(quoted["ok"])
        self.assertEqual(quoted["bid"], 9.9)
        chain = option_chain("SPY", token="t", transport=transport)
        self.assertTrue(chain["ok"])
        self.assertEqual(chain["contracts"][0]["iv"], 0.2)
        canceled = cancel_order("55", token="t", transport=transport)
        self.assertEqual(canceled["state"], "CANCELED")

    def test_bracket_plan_sets_stop_and_targets(self) -> None:
        row = plan(100, 2, 1.5)
        self.assertEqual(row["stop"], 97)
        self.assertEqual(row["tp1"], 103)
        self.assertEqual(row["tp2"], 106)


if __name__ == "__main__":
    unittest.main()
