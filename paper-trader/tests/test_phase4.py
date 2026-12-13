"""Phase 4: PID lock, live drift through the health monitor over HTTP, version seal, and source audits."""

from __future__ import annotations

import tests.quiet_logs  # noqa: F401
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from urllib.request import urlopen

os.environ["PAPER_TRADER_TEST_HARNESS"] = "1"

from paper_trader import __version__, proclock, quotes
from paper_trader.install import stop_monthly_lock
from paper_trader.ml_pipeline.drift import FeatureReference
from paper_trader.ml_pipeline.features import feature_rows
from paper_trader.ml_pipeline.history import QuoteHistory
from paper_trader.ml_pipeline.pipeline import LOCK_NAME, PromotionGate, rule_based_bundle, run_monthly_job, sign_bundle
from paper_trader.model import Bar
from paper_trader.server import create_server
from tests.test_ml_phase3 import make_series

ROOT = Path(__file__).resolve().parents[1]
DRIFT = "Model & Process Drift"


def wild_series(count: int, seed: int) -> list[Bar]:
    """A market unlike the calm fixtures: no persistence and several times the volatility."""
    rng = random.Random(seed)
    price = 100.0
    out: list[Bar] = []
    day, made = date(2022, 1, 3), 0
    while made < count:
        if day.weekday() < 5:
            move = rng.gauss(0, 0.035)
            open_ = price * (1 + rng.gauss(0, 0.02))
            close = price * (1 + move)
            high = max(open_, close) * (1 + abs(rng.gauss(0, 0.02)))
            low = min(open_, close) * (1 - abs(rng.gauss(0, 0.02)))
            out.append(Bar(day.isoformat(), open_, high, low, close, 4_000_000 * (1 + rng.random() * 3)))
            price = close
            made += 1
        day += timedelta(days=1)
    return out


class MonthlyLockTests(unittest.TestCase):
    def test_lock_names_this_process_and_a_second_starter_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            lock = Path(raw) / LOCK_NAME
            acquired, holder, _age = proclock.acquire(lock)
            self.assertTrue(acquired)
            self.assertEqual(holder, os.getpid())
            lines = lock.read_text(encoding="utf-8").splitlines()
            self.assertEqual(int(lines[0]), os.getpid())
            self.assertRegex(lines[1], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            try:
                lock.write_text(f"{child.pid}\n2024-01-01T00:00:00Z\n", encoding="utf-8")
                again, other, _ = proclock.acquire(lock)
                self.assertFalse(again)
                self.assertEqual(other, child.pid)
                self.assertFalse(proclock.release(lock), "a lock owned by another process is never released")
                self.assertTrue(lock.exists())
            finally:
                child.kill()
                child.wait()

    def test_stopping_a_monthly_job_finds_and_ends_the_named_process(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            lock = Path(raw) / LOCK_NAME
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            try:
                lock.write_text(f"{child.pid}\n2024-01-01T00:00:00Z\n", encoding="utf-8")
                ended: list[int] = []

                def killer(pid: int) -> None:
                    ended.append(pid)
                    child.kill()

                self.assertEqual(stop_monthly_lock(lock, killer), child.pid)
                child.wait(timeout=10)
                self.assertEqual(ended, [child.pid])
                self.assertFalse(lock.exists())
                self.assertFalse(proclock.pid_alive(child.pid))
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()

    def test_a_lock_with_no_pid_or_a_dead_pid_is_handled(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            lock = Path(raw) / LOCK_NAME
            lock.write_text("2024-01-01T00:00:00Z\n", encoding="utf-8")
            self.assertEqual(proclock.lock_holder(lock), 0)
            self.assertEqual(stop_monthly_lock(lock, lambda pid: self.fail("nothing to end")), 0)
            lock.write_text("999999999\nx\n", encoding="utf-8")
            self.assertEqual(stop_monthly_lock(lock, lambda pid: self.fail("dead pid must not be signalled")), 999999999)
            self.assertFalse(lock.exists())

    def test_the_job_holds_its_pid_while_running_and_frees_the_lock_after_a_failure(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            seen: list[int] = []

            def boom(**_kwargs: object) -> dict:
                seen.append(proclock.lock_holder(root / LOCK_NAME))
                raise RuntimeError("retrain failed")

            with mock.patch("paper_trader.ml_pipeline.pipeline.monthly_retrain", boom):
                with self.assertRaises(RuntimeError):
                    run_monthly_job(root)
            self.assertEqual(seen, [os.getpid()])
            self.assertFalse((root / LOCK_NAME).exists())

    def test_two_threads_cannot_both_take_the_lock(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            lock = Path(raw) / LOCK_NAME
            results: list[bool] = []
            gate = threading.Barrier(8)

            def attempt() -> None:
                gate.wait()
                results.append(proclock.acquire(lock)[0])

            threads = [threading.Thread(target=attempt) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(sum(results), 1)
            self.assertEqual(proclock.lock_holder(lock), os.getpid())


class LiveDriftThroughHealthTests(unittest.TestCase):
    """drift.py -> LiveChampion -> Desk -> HealthMonitor -> /api/system/green-signals, over HTTP."""

    def run_desk(self, recent: dict[str, list[Bar]], reference_bars: list[Bar]) -> dict:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            history = QuoteHistory(root / "quote_history")
            (root / "quote_history").mkdir()
            for symbol, bars in recent.items():
                history.record(symbol, bars)
            reference = FeatureReference.build(feature_rows(reference_bars))
            gate = PromotionGate(root / "models")
            bundle = rule_based_bundle()
            bundle.source = "tuned_rules"
            bundle.drift_reference = reference.to_dict()
            gate.save_champion(sign_bundle(bundle, gate.key))
            server = create_server(root / "paper_state.json", 0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_address[1]}"
                with urlopen(base + "/api/system/green-signals", timeout=10) as response:
                    return json.loads(response.read())
            finally:
                server.shutdown()
                server.server_close()
                quotes.set_history_sink(None)

    def drift_signal(self, report: dict) -> dict:
        return next(item for item in report["signals"] if item["name"] == DRIFT)

    def test_a_stable_market_does_not_raise_a_drift_alert(self) -> None:
        recent = {f"C{i}": make_series(300, 40 + i) for i in range(3)}
        report = self.run_desk(recent, make_series(600, 7))
        self.assertIn(self.drift_signal(report)["level"], ("GREEN", "AMBER"), report)
        self.assertNotEqual(self.drift_signal(report)["level"], "RED")

    def test_a_market_that_moved_raises_a_red_drift_alert_and_the_master_light(self) -> None:
        recent = {f"W{i}": wild_series(300, 60 + i) for i in range(3)}
        report = self.run_desk(recent, make_series(600, 7))
        signal = self.drift_signal(report)
        self.assertEqual(signal["level"], "RED", signal)
        self.assertIn("drift", signal["detail"])
        self.assertEqual(report["master"], "RED")
        self.assertFalse(report["all_green"])

    def test_without_a_reference_the_signal_says_so_instead_of_passing_silently(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            server = create_server(Path(folder) / "paper_state.json", 0)
            try:
                level, detail = server.desk.feature_drift_status()
            finally:
                server.server_close()
                quotes.set_history_sink(None)
            self.assertEqual(level, "GREEN")
            self.assertIn("no_reference", detail)


class ReleaseSealTests(unittest.TestCase):
    def test_every_surface_carries_the_same_version(self) -> None:
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(version, __version__)
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        self.assertGreaterEqual(int(version.split(".")[0]), 2)
        checks = {
            "web/app.js": f'const VERSION = "{version}"',
            "web/index.html": f'content="{version}"',
            "iphone/index.html": f'const VERSION = "{version}"',
            "paper_trader/install.py": f'KEEP_VERSION = "{version}"',
            "paper_trader/sync.py": f"PaperTrader-Desk/{version}",
            "paper_trader/desk_pool.py": f'"version": "{version}"',
        }
        for relative, needle in checks.items():
            self.assertIn(needle, (ROOT / relative).read_text(encoding="utf-8"), relative)
        self.assertTrue((ROOT / f"Paper-Trader-{version}-slim.txt").exists())


class SourceAuditTests(unittest.TestCase):
    PRODUCTION = [path for path in sorted((ROOT / "paper_trader").rglob("*.py")) if "__pycache__" not in path.parts]
    NEW_MODULES = [
        "instruments", "clock", "accounting", "legacy", "reconcile", "stats", "proclock",
        "ml_pipeline/features", "ml_pipeline/validation", "ml_pipeline/training", "ml_pipeline/pipeline",
        "ml_pipeline/calibration", "ml_pipeline/signal_model", "ml_pipeline/drift", "ml_pipeline/history",
        "ml_pipeline/store", "ml_pipeline/live",
    ]

    def test_no_binary_object_loading_anywhere_in_production(self) -> None:
        pattern = re.compile(r"\b(import pickle|from pickle|pickle\.loads?|marshal\.loads?|shelve\.open|dill\.)")
        for path in self.PRODUCTION + sorted((ROOT / "tools").glob("*.py")):
            self.assertIsNone(pattern.search(path.read_text(encoding="utf-8")), str(path))
        for path in self.PRODUCTION:
            self.assertNotIn("pickle", path.read_text(encoding="utf-8").lower(), str(path))

    def test_synthetic_bars_are_not_used_by_production_training(self) -> None:
        for path in self.PRODUCTION:
            if path.name == "replay_harness.py":
                continue
            self.assertNotIn("make_bars", path.read_text(encoding="utf-8"), str(path))

    def test_new_modules_are_typed_and_free_of_placeholders(self) -> None:
        import ast

        for name in self.NEW_MODULES:
            path = ROOT / "paper_trader" / f"{name}.py"
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if node.name not in {"__init__", "__post_init__"}:
                        self.assertIsNotNone(node.returns, f"{name}.{node.name} lacks a return annotation")
                    for arg in node.args.args + node.args.kwonlyargs:
                        if arg.arg not in {"self", "cls"}:
                            self.assertIsNotNone(arg.annotation, f"{name}.{node.name}({arg.arg}) lacks a type")
                self.assertNotIsInstance(node, ast.Pass, f"{name}: bare pass at line {getattr(node, 'lineno', 0)}")
            self.assertIsNone(re.search(r"\b(TODO|FIXME|XXX|NotImplementedError)\b", source), name)
            self.assertNotRegex(source, r"(?m)^\s*print\(", name)

    def test_new_modules_use_structured_logging_where_they_do_work(self) -> None:
        for name in ("proclock", "ml_pipeline/pipeline", "ml_pipeline/store", "ml_pipeline/history", "ml_pipeline/live", "ml_pipeline/training"):
            source = (ROOT / "paper_trader" / f"{name}.py").read_text(encoding="utf-8")
            self.assertIn("logging.getLogger", source, name)


if __name__ == "__main__":
    unittest.main()
