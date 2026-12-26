"""Phase A doctor + refresh-token health. Live stays locked."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paper_trader.doctor import run_doctor
from paper_trader.schwab_auth import refresh_token_health, set_live_trading


class DoctorPhaseATests(unittest.TestCase):
    def setUp(self) -> None:
        set_live_trading(False, confirmed=True)

    def test_live_trading_needs_confirm_and_connection(self) -> None:
        with self.assertRaises(ValueError):
            set_live_trading(True, confirmed=False)
        set_live_trading(False, confirmed=True)

    def test_refresh_token_health_warns_near_expiry(self) -> None:
        import time

        now = int(time.time())
        warn = refresh_token_health(
            {
                "refresh_token": "r",
                "refresh_token_at": now - (6 * 24 * 3600),
                "updated_at": now,
            }
        )
        self.assertEqual(warn["level"], "warn")
        ok = refresh_token_health(
            {
                "refresh_token": "r",
                "refresh_token_at": now - 3600,
                "updated_at": now,
            }
        )
        self.assertEqual(ok["level"], "ok")
        missing = refresh_token_health({"refresh_token": "", "refresh_token_at": 0})
        self.assertEqual(missing["level"], "missing")

    def test_doctor_passes_on_linux_ci(self) -> None:
        report = run_doctor(migrate_vault=False)
        self.assertTrue(report["ok"])
        self.assertTrue(report["live_locked"])
        self.assertTrue(report["paper_only"])
        names = {item["name"] for item in report["items"]}
        self.assertIn("Live-Lock Safety Guardrails", names)
        self.assertIn("Windows Credential Manager", names)
        self.assertIn("Schwab durable vault", names)
        self.assertIn("Schwab REST & Stream Health", names)
        self.assertIn("Zero-breakage installer", names)
        live = next(item for item in report["items"] if item["name"] == "Live-Lock Safety Guardrails")
        self.assertTrue(live["ok"])


if __name__ == "__main__":
    unittest.main()
