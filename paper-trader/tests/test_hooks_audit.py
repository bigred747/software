"""Every hook between the feed, the OMS, the broker adapter, the lock, the monitor, and the page still connects."""

from __future__ import annotations

import tests.quiet_logs  # noqa: F401

import json
import re
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import patch
from urllib.request import Request, urlopen

from paper_trader import quotes
from paper_trader.execution_control import ExecutionControl
from paper_trader.schwab_adapter import SchwabAdapter
from paper_trader.server import create_server

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
# The sync bridge is a separate hosted service that the page signs requests for; it is not a desk route.
EXTERNAL_PATHS = {"/api/book"}


class DeskHarness(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.server = create_server(Path(self.folder.name) / "paper_state.json", 0)
        self.desk = self.server.desk
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        quotes.set_history_sink(None)
        self.folder.cleanup()

    def get(self, path: str) -> tuple[int, bytes, str]:
        try:
            with urlopen(self.base + path, timeout=10) as response:
                return response.status, response.read(), response.headers.get("Content-Type", "")
        except HTTPError as exc:
            return exc.code, exc.read(), exc.headers.get("Content-Type", "")


class FrontendHookTests(DeskHarness):
    def test_every_script_the_page_loads_is_served_as_javascript(self) -> None:
        page = (WEB / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r'<script src="([^"?]+)', page)
        self.assertIn("alerts.js", scripts)
        self.assertGreaterEqual(len(scripts), 10)
        for name in scripts:
            status, body, kind = self.get("/" + name)
            self.assertEqual(status, 200, name)
            self.assertIn("javascript", kind, name)
            self.assertEqual(body, (WEB / name).read_bytes(), name)

    def test_every_api_path_the_page_calls_exists_on_the_desk(self) -> None:
        source = "".join((WEB / name).read_text(encoding="utf-8") for name in ("app.js", "frames.js", "fibs.js", "f401k.js", "booster.js", "live.js"))
        server = (ROOT / "paper_trader" / "server.py").read_text(encoding="utf-8")
        paths = set(re.findall(r"""["'`](/api/[A-Za-z0-9_\-/]+)""", source)) - EXTERNAL_PATHS
        self.assertGreater(len(paths), 30)
        missing = sorted(path for path in paths if path not in server)
        self.assertEqual(missing, [])

    def test_the_polled_health_and_session_endpoints_answer(self) -> None:
        status, body, _ = self.get("/api/system/session")
        self.assertEqual(status, 200)
        self.assertIn("bearer", json.loads(body))
        status, body, _ = self.get("/api/system/green-signals")
        self.assertEqual(status, 200)
        report = json.loads(body)
        names = {row["name"] for row in report["signals"]}
        for name in ("Data Feed Integrity", "OMS & EventLog Sync", "RiskGate & Breakers", "Model & Process Drift", "Security & Lock Posture", "Master Composite Green Signal"):
            self.assertIn(name, names)
        self.assertIn(report["mode"], ("LOCKED", "PAPER_ACTIVE", "LIVE_ARMED"))
        self.assertIn("authority", report)
        status, body, _ = self.get("/api/system/execution")
        self.assertEqual(status, 200)
        self.assertIn("mode", json.loads(body))

    def test_the_alert_triggers_the_page_depends_on_match_what_the_desk_sends(self) -> None:
        alerts = (WEB / "alerts.js").read_text(encoding="utf-8")
        health = (ROOT / "paper_trader" / "health_monitor.py").read_text(encoding="utf-8")
        server = (ROOT / "paper_trader" / "server.py").read_text(encoding="utf-8")
        for name in re.findall(r'^\s*"([A-Z][^"]+)": "(?:drift|risk|oms|feed|lock)"', alerts, re.M):
            self.assertIn(name, health)
        self.assertIn('"RiskGate veto: "', server)
        self.assertRegex(alerts, r"RiskGate veto")
        self.assertIn("The circuit breaker is on", server)
        self.assertRegex(alerts, r"circuit breaker is on")
        self.assertIn("Desk is LOCKED", (ROOT / "paper_trader" / "execution_control.py").read_text(encoding="utf-8"))
        self.assertRegex(alerts, r"Desk is LOCKED")

    def test_the_phone_page_carries_the_alert_module_and_the_speech_hooks(self) -> None:
        phone = (ROOT / "iphone" / "index.html").read_text(encoding="utf-8")
        self.assertIn("root.PaperAlerts = api", phone)
        self.assertIn("speechSynthesis", phone)
        self.assertNotIn('src="alerts.js', phone)


class ProductionSessionTests(DeskHarness):
    """The page must reach the mutating routes the way a real browser does, with the test bypass off."""

    def post(self, path: str, body: dict, headers: dict[str, str] | None = None) -> int:
        request = Request(self.base + path, json.dumps(body).encode(), {"Content-Type": "application/json", **(headers or {})}, method="POST")
        try:
            with urlopen(request, timeout=30) as response:
                return response.status
        except HTTPError as exc:
            return exc.code

    def test_a_ticket_with_the_page_session_headers_is_not_refused_as_unauthenticated(self) -> None:
        with patch.dict("os.environ", {"PAPER_TRADER_TEST_HARNESS": "0"}):
            status, body, _ = self.get("/api/system/session")
            tokens = json.loads(body)
            headers = {"X-Paper-Session": tokens["bearer"], "X-Paper-CSRF": tokens["csrf"]}
            ticket = {"side": "buy", "kind": "limit", "tif": "GTC", "limit": 1.0, "stop": 0, "confirmed": True}
            self.assertEqual(self.post("/api/paper/ticket", ticket), 401)
            self.assertNotEqual(self.post("/api/paper/ticket", ticket, headers), 401)

    def test_every_post_the_page_makes_carries_the_session_headers(self) -> None:
        source = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertRegex(source, r"function post\(url, body\) \{\s*return postJSON\(url, body\);")
        block = source[source.index("async function postWithTimeout"):]
        block = block[: block.index("\n}\n")]
        self.assertIn("sessionHeaders()", block)
        self.assertIn("ensureDeskSession", block)


class DeskWiringTests(DeskHarness):
    def test_the_health_monitor_reads_live_desk_state_through_every_callback(self) -> None:
        report = self.desk.green_signals()
        by_name = {row["name"]: row for row in report["signals"]}
        self.assertEqual(by_name["Security & Lock Posture"]["level"], "GREEN")
        self.assertIn("mode=", by_name["Security & Lock Posture"]["detail"])
        self.assertIn("READY", by_name["OMS & EventLog Sync"]["detail"])
        self.assertEqual(by_name["RiskGate & Breakers"]["level"], "GREEN")

    def test_a_tripped_breaker_turns_the_risk_light_red_and_locks_the_desk(self) -> None:
        self.desk.control.state.mode = "PAPER_ACTIVE"
        self.desk.control.on_risk_trip("breaker")
        self.assertEqual(self.desk.control.snapshot()["mode"], "LOCKED")
        self.assertEqual(self.desk.green_signals()["mode"], "LOCKED")

    def test_live_arm_drops_to_locked_when_the_master_light_goes_red(self) -> None:
        self.desk.control.state.mode = "LIVE_ARMED"
        self.desk.health.oms_ready = lambda: False
        report = self.desk.green_signals()
        self.assertEqual(report["master"], "RED")
        self.assertEqual(self.desk.control.snapshot()["mode"], "LOCKED")

    def test_the_broker_adapter_stays_dry_run_and_refuses_unarmed_unsafe_and_duplicate_orders(self) -> None:
        adapter = self.desk.adapter
        self.assertTrue(adapter.dry_run)
        limit = {"client_order_id": "audit-1", "symbol": "SPY", "side": "buy", "kind": "limit", "qty": 1, "limit_price": 100.0}
        self.assertEqual(adapter.submit(limit, live_armed=False).error, "not_live_armed")
        self.assertIn("unbounded_market_forbidden", adapter.submit({**limit, "kind": "market"}, live_armed=True).error)
        self.assertEqual(adapter.submit(limit, live_armed=True).error, "missing_schwab_credentials")

    def test_a_credentialed_adapter_only_ever_dry_runs(self) -> None:
        adapter = SchwabAdapter(dry_run=True, access_token="t", account_hash="h")
        ticket = {"client_order_id": "audit-2", "symbol": "SPY", "side": "buy", "kind": "limit", "qty": 1, "limit_price": 100.0}
        first = adapter.submit(ticket, live_armed=True)
        self.assertTrue(first.ok, first)
        self.assertTrue(first.venue_order_id.startswith("DRY-"))
        self.assertEqual(adapter.submit(ticket, live_armed=True).error, "duplicate_client_order_id")

    def test_orders_are_refused_while_the_desk_is_locked(self) -> None:
        control = ExecutionControl(Path(self.folder.name) / "audit_control.json")
        control.disarm("audit")
        with self.assertRaises(RuntimeError):
            control.require_orders_allowed()

    def test_the_quote_feed_hands_closed_bars_to_the_history_sink(self) -> None:
        from unittest.mock import patch

        from tests.test_ml_phase3 import make_series

        bars = make_series(80, 5)
        payload = {
            "bars": [
                {"date": bar.date, "open": bar.open, "high": bar.high, "low": bar.low, "close": bar.close, "volume": bar.volume}
                for bar in bars
            ]
        }
        seen: list[tuple[str, int]] = []
        quotes.set_history_sink(lambda symbol, rows: seen.append((symbol, len(rows))))
        with patch("paper_trader.quotes.fetch_frame", return_value=payload):
            quotes.load_bars("SPY")
        self.assertEqual(seen, [("SPY", 80)])


if __name__ == "__main__":
    unittest.main()
