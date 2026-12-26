import tempfile
import unittest
from pathlib import Path

from paper_trader.quotes import stale_buy_reason
from paper_trader.risk_manager import desk_week, load_loss_pct, save_loss_pct, week_start_equity
from paper_trader.schwab_orders import order_payload, place_equity_order


class PaperGuardTests(unittest.TestCase):
    def test_week_start_holds_across_days_and_resets_next_week(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "risk_week.json"
            first = week_start_equity(path, 10000, "2026-12-14")
            later = week_start_equity(path, 9400, "2026-12-18")
            nxt = week_start_equity(path, 9400, "2026-12-21")
            self.assertEqual(desk_week("2026-12-18"), "2026-12-14")
            self.assertEqual(first, 10000)
            self.assertEqual(later, 10000)
            self.assertEqual(nxt, 9400)

    def test_quants_loss_percent_persists(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "quants_loss.json"
            self.assertEqual(load_loss_pct(path), 5)
            self.assertEqual(save_loss_pct(path, 3), 3)
            self.assertEqual(load_loss_pct(path), 3)

    def test_stale_quote_blocks_session_buy_and_allows_fresh(self) -> None:
        now = 1_800_000_000
        self.assertEqual(stale_buy_reason("SPY", now - 30, now), "")
        self.assertIn("stale", stale_buy_reason("BTC-USD", now - 180, now))
        self.assertIn("missing", stale_buy_reason("SPY", 0, now))

    def test_live_order_needs_confirm_and_builds_equity_payload(self) -> None:
        with self.assertRaises(ValueError):
            place_equity_order("SPY", "buy", 1, confirmed=False)
        payload = order_payload("SPY", "buy", 2, "limit", 101.5, 0)
        self.assertEqual(payload["orderType"], "LIMIT")
        self.assertEqual(payload["price"], "101.50")
        self.assertEqual(payload["orderLegCollection"][0]["quantity"], 2)


if __name__ == "__main__":
    unittest.main()
