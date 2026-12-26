"""AEGIS-9 Green Signal monitor — paper only · Live locked."""

from __future__ import annotations

import unittest

from paper_trader.aegis9 import evaluate_aegis9, evaluate_strategist
from paper_trader.aegis9.graduation import progress_from_paper_trades


class Aegis9Tests(unittest.TestCase):
    def test_live_stages_always_red(self) -> None:
        out = evaluate_aegis9(
            {
                "account_state": {
                    "equity_usd": 50000,
                    "daily_pnl_pct": -0.4,
                    "weekly_pnl_pct": 1.8,
                    "consecutive_losses": 0,
                },
                "market_data": {
                    "asset": "BTC-USD",
                    "price": 94250,
                    "rvol": 1.45,
                    "htf_4h_structure": "BULLISH_HIGHER_HIGHS",
                    "upcoming_macro_events_60m": None,
                    "key_levels": {"recent_liquidity_sweep": "Swept lows and reclaimed VWAP"},
                },
                "elite": {"bias": "LONG", "allowed": True, "entropy": 0.5},
                "trap_probability": 0.2,
                "risk_reward": 2.5,
                "paper_on": True,
                "live_locked": True,
            }
        )
        self.assertTrue(out["live_locked"])
        self.assertEqual(out["state"], "STATE_0_PAPER")
        self.assertFalse(out["process_4_live_canary"]["auto_promote"])
        self.assertFalse(out["process_5_live_production"]["auto_promote"])
        for sig in out["process_4_live_canary"]["signals"]:
            self.assertFalse(sig["ok"])
            self.assertIn("LIVE_LOCKED", sig["detail"])
        self.assertFalse(out["process_2_paper_learning"]["sig_2d_infrastructure"]["ok"])

    def test_client_cannot_unlock_live_via_strategist(self) -> None:
        decision = evaluate_strategist(
            {
                "live_locked": False,  # hostile client flag — ignored by monitor invariants
                "account_state": {
                    "daily_pnl_pct": -0.1,
                    "weekly_pnl_pct": 1.0,
                    "consecutive_losses": 0,
                },
                "market_data": {
                    "asset": "BTC-USD",
                    "rvol": 1.5,
                    "htf_4h_structure": "BULLISH_HIGHER_HIGHS",
                    "key_levels": {"recent_liquidity_sweep": "reclaim"},
                },
                "elite": {"bias": "LONG", "allowed": True},
                "trap_probability": 0.2,
                "risk_reward": 2.5,
            }
        )
        self.assertTrue(decision["live_locked"])
        self.assertTrue(decision["paper_only"])
        self.assertIn(decision["action"], {"NO_TRADE", "PAPER_BUY"})
        self.assertNotEqual(decision["action"], "LIVE_BUY")

    def test_graduation_from_trades_fail_closed_thin(self) -> None:
        progress = progress_from_paper_trades([])
        self.assertEqual(progress["paper_trades"], 0)
        self.assertIn("fail closed", progress["detail"].lower())

    def test_risk_veto_on_daily_drawdown(self) -> None:
        out = evaluate_aegis9(
            {
                "account_state": {
                    "daily_pnl_pct": -2.5,
                    "weekly_pnl_pct": 0.0,
                    "consecutive_losses": 0,
                },
                "market_data": {"rvol": 1.5, "htf_4h_structure": "BULLISH_HIGHER_HIGHS"},
                "elite": {"bias": "LONG", "allowed": True},
                "paper_on": True,
                "live_locked": True,
            }
        )
        self.assertFalse(out["process_1_execution"]["sig_1a_risk"]["ok"])
        self.assertFalse(out["master_execution_green"])


if __name__ == "__main__":
    unittest.main()
