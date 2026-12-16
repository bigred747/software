"""Phase B shadow read path — Live locked, no orders."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paper_trader.schwab_shadow import shadow_snapshot


class SchwabShadowTests(unittest.TestCase):
    def test_shadow_idle_when_disconnected(self) -> None:
        with patch(
            "paper_trader.schwab_shadow.connection_status",
            return_value={
                "connected": False,
                "credentials": True,
                "market_data": False,
                "refresh": {"level": "missing", "detail": "none"},
            },
        ):
            snap = shadow_snapshot()
        self.assertTrue(snap["live_locked"])
        self.assertFalse(snap["orders"])
        self.assertEqual(snap["mode"], "shadow_read")
        self.assertEqual(snap["transport"], "https_poll")
        self.assertIn(snap["stream"]["state"], {"armed", "idle", "blocked"})

    def test_shadow_never_unlocks_live(self) -> None:
        with patch(
            "paper_trader.schwab_shadow.connection_status",
            return_value={
                "connected": True,
                "credentials": True,
                "market_data": True,
                "refresh": {"level": "ok", "detail": "ok"},
            },
        ), patch(
            "paper_trader.schwab_shadow.ensure_session",
            return_value={"access_token": "tok"},
        ), patch(
            "paper_trader.schwab_shadow._probe_quotes",
            return_value={"ok": True, "latency_ms": 12, "detail": "quotes ok", "symbols_ok": ["SPY"]},
        ), patch(
            "paper_trader.schwab_shadow._probe_accounts",
            return_value={"ok": True, "latency_ms": 20, "detail": "accounts ok", "account_count": 1},
        ), patch(
            "paper_trader.schwab_shadow._probe_markets",
            return_value={"ok": True, "latency_ms": 15, "detail": "sessions", "sessions": {"equity": "open"}},
        ), patch(
            "paper_trader.schwab_shadow.fetch_breadth_quotes",
            return_value={"TICK": {"value": 1.0}},
        ):
            snap = shadow_snapshot()
        self.assertTrue(snap["live_locked"])
        self.assertFalse(snap["orders"])
        self.assertFalse(snap["websocket"])
        self.assertTrue(snap["stream"]["healthy"])
        self.assertEqual(snap["quotes"]["ok"], True)


if __name__ == "__main__":
    unittest.main()
