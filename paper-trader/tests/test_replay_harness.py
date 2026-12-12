"""ReplayHarness Suites A–F must be green before strategy changes."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import os

os.environ["PAPER_TRADER_TEST_HARNESS"] = "1"

from paper_trader.replay_harness import (
    ReplayHarness,
    run_all_suites,
    suite_a_idempotency_ghost_fill,
    suite_b_flash_crash,
    suite_c_crash_recovery,
    suite_d_next_open_and_bar_burn,
    suite_e_session_boundaries,
    suite_f_walk_forward_economic,
    suite_g_sovereign_control,
    suite_h_ml_promotion,
    suite_i_security_green_tamper,
)
from paper_trader.oms import PaperOms, new_client_order_id
from paper_trader.regime import classify
from paper_trader.replay_harness import make_bars
from paper_trader.sizing import size_shares


class ReplayHarnessTests(unittest.TestCase):
    def test_suite_a_ghost_fill(self) -> None:
        harness = ReplayHarness()
        try:
            suite_a_idempotency_ghost_fill(harness)
        finally:
            harness.close()

    def test_suite_b_flash_crash(self) -> None:
        harness = ReplayHarness()
        try:
            suite_b_flash_crash(harness)
        finally:
            harness.close()

    def test_suite_c_crash_recovery(self) -> None:
        harness = ReplayHarness()
        try:
            suite_c_crash_recovery(harness)
        finally:
            harness.close()

    def test_suite_d_next_open(self) -> None:
        suite_d_next_open_and_bar_burn()

    def test_suite_e_sessions(self) -> None:
        suite_e_session_boundaries()

    def test_suite_f_walk_forward(self) -> None:
        harness = ReplayHarness()
        try:
            suite_f_walk_forward_economic(harness)
        finally:
            harness.close()

    def test_suite_g_sovereign(self) -> None:
        suite_g_sovereign_control()

    def test_suite_h_ml(self) -> None:
        harness = ReplayHarness()
        try:
            suite_h_ml_promotion(harness)
        finally:
            harness.close()

    def test_suite_i_security(self) -> None:
        harness = ReplayHarness()
        try:
            suite_i_security_green_tamper(harness)
        finally:
            harness.close()

    def test_run_all(self) -> None:
        result = run_all_suites()
        self.assertEqual(set(result), set("ABCDEFGHI"))
        self.assertTrue(all(value == "PASS" for value in result.values()))

    def test_atr_sizing_not_all_in(self) -> None:
        bars = make_bars(40)
        sized = size_shares(equity=10_000, price=bars[-1].close, bars=bars, cash=10_000)
        all_in = 10_000 / (bars[-1].close * 1.0005)
        self.assertGreater(float(sized["qty"] or 0), 0)
        self.assertLess(float(sized["qty"] or 0), all_in)

    def test_regime_labels(self) -> None:
        bars = make_bars(80)
        row = classify(bars)
        self.assertIn(row["regime"], {"TREND", "RANGE", "SHOCK", "UNKNOWN"})

    def test_live_guards_untouched(self) -> None:
        from paper_trader.schwab_auth import set_live_trading
        from paper_trader.server import mode_guard

        with self.assertRaises(ValueError):
            set_live_trading(True, confirmed=True)
        with self.assertRaises(ValueError):
            mode_guard("live")


if __name__ == "__main__":
    unittest.main()
