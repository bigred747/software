"""A new bot copy keeps the products, journal and settings of the one before it."""

from __future__ import annotations

import tests.quiet_logs  # noqa: F401

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from paper_trader import atomic, quotes
from paper_trader.carry_over import MARKER, carry_over, has_history, pick_source
from paper_trader.install import KEEP_DIRS, SKIP_FILES, _replace_install
from paper_trader.prefs import PrefStore, wanted
from paper_trader.server import create_server

ROOT = Path(__file__).resolve().parents[1]


def desk_folder(base: Path, name: str, *, fills: bool = False, prefs: bool = False, watch: bool = False) -> Path:
    folder = base / name
    folder.mkdir(parents=True)
    state = {"version": 1, "symbol": "NVDA", "orders": {}, "working": [], "fills": [{"qty": 1}] if fills else []}
    (folder / "paper_state.json").write_text(json.dumps(state), encoding="utf-8")
    if fills:
        (folder / "event_log.jsonl").write_text('{"seq":1}\n', encoding="utf-8")
    if prefs:
        (folder / "desk_prefs.json").write_text(json.dumps({"prefs": {"paperTraderPins": "[\"NVDA\"]"}}), encoding="utf-8")
    if watch:
        (folder / "learn_watch.json").write_text(json.dumps({"focus": "NVDA", "symbols": ["NVDA", "AMD"]}), encoding="utf-8")
    return folder


class CarryOverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_a_fresh_copy_adopts_the_journal_watch_list_and_models_of_the_previous_one(self) -> None:
        old = desk_folder(self.base, "old", fills=True, watch=True, prefs=True)
        (old / "models").mkdir()
        (old / "models" / "champion.json").write_text("{}", encoding="utf-8")
        (old / "execution_control.json").write_text('{"authority": "FULL_AUTO"}', encoding="utf-8")
        (old / "learn_state.json").write_text('{"pid": 4242}', encoding="utf-8")
        new = desk_folder(self.base, "new")
        result = carry_over(new, [old, new])
        self.assertTrue(result["carried"])
        self.assertEqual(json.loads((new / "learn_watch.json").read_text())["symbols"], ["NVDA", "AMD"])
        self.assertTrue((new / "event_log.jsonl").is_file())
        self.assertTrue((new / "models" / "champion.json").is_file())
        self.assertEqual(json.loads((new / "paper_state.json").read_text())["fills"], [{"qty": 1}])
        self.assertFalse((new / "execution_control.json").exists(), "every start stays LOCKED")
        self.assertFalse((new / "learn_state.json").exists(), "process ids never travel")
        self.assertTrue((new / MARKER).is_file())

    def test_it_never_mixes_two_journals_or_repeats(self) -> None:
        old = desk_folder(self.base, "old", fills=True)
        mine = desk_folder(self.base, "mine", fills=True)
        mine_state = (mine / "paper_state.json").read_text()
        (old / "paper_state.json").write_text(json.dumps({"fills": [{"qty": 9}, {"qty": 8}]}), encoding="utf-8")
        self.assertFalse(carry_over(mine, [old, mine])["carried"])
        self.assertEqual((mine / "paper_state.json").read_text(), mine_state)
        fresh = desk_folder(self.base, "fresh")
        self.assertTrue(carry_over(fresh, [old, fresh])["carried"])
        (fresh / "paper_state.json").write_text("{}", encoding="utf-8")
        self.assertFalse(carry_over(fresh, [old, fresh])["carried"])

    def test_it_picks_the_most_recently_used_copy_with_data(self) -> None:
        import os

        older = desk_folder(self.base, "older", fills=True)
        newer = desk_folder(self.base, "newer", fills=True)
        empty = desk_folder(self.base, "empty")
        for name in ("paper_state.json", "event_log.jsonl"):
            os.utime(older / name, (1_000, 1_000))
            os.utime(newer / name, (2_000, 2_000))
        os.utime(empty / "paper_state.json", (9_000, 9_000))
        me = desk_folder(self.base, "me")
        self.assertEqual(pick_source(me, [older, newer, empty, me]), newer.resolve())
        self.assertFalse(has_history(empty))

    def test_nothing_happens_when_no_earlier_copy_has_data(self) -> None:
        me = desk_folder(self.base, "me")
        result = carry_over(me, [me, desk_folder(self.base, "blank")])
        self.assertFalse(result["carried"])
        self.assertFalse((me / MARKER).exists(), "tries again next start")

    def test_an_upgrade_in_place_keeps_the_order_history_and_models(self) -> None:
        for name in ("event_log.jsonl", "scan_state.json", "desk_prefs.json", "day_buys.json", "fills_archive.jsonl"):
            self.assertIn(name, SKIP_FILES)
        self.assertEqual(KEEP_DIRS, {"models", "quote_history"})
        source = self.base / "source"
        (source / "paper_trader").mkdir(parents=True)
        (source / "paper_trader" / "__init__.py").write_text("new", encoding="utf-8")
        dest = desk_folder(self.base, "dest", fills=True, prefs=True)
        (dest / "models").mkdir()
        (dest / "models" / "m.json").write_text("{}", encoding="utf-8")
        (dest / "old_code.py").write_text("x", encoding="utf-8")
        _replace_install(source, dest)
        self.assertTrue((dest / "event_log.jsonl").is_file())
        self.assertTrue((dest / "desk_prefs.json").is_file())
        self.assertTrue((dest / "models" / "m.json").is_file())
        self.assertFalse((dest / "old_code.py").exists())
        self.assertEqual((dest / "paper_trader" / "__init__.py").read_text(), "new")


class AtomicWriteTests(unittest.TestCase):
    def test_a_locked_target_is_retried_then_written_anyway(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "learn_watch.json"
            target.write_text("old", encoding="utf-8")
            real = Path.replace
            calls = {"n": 0}

            def flaky(self, destination):
                calls["n"] += 1
                if calls["n"] < 3:
                    raise PermissionError(5, "Access is denied")
                return real(self, destination)

            with patch.object(Path, "replace", flaky), patch("paper_trader.atomic.time.sleep"):
                atomic.atomic_write_text(target, "new")
            self.assertEqual(target.read_text(), "new")
            self.assertEqual(list(Path(folder).glob("*.tmp")), [])

    def test_a_target_that_never_unlocks_still_receives_the_data(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "x.json"
            with patch.object(Path, "replace", side_effect=PermissionError(5, "denied")), patch("paper_trader.atomic.time.sleep"):
                atomic.atomic_write_text(target, "kept")
            self.assertEqual(target.read_text(), "kept")
            self.assertEqual(list(Path(folder).glob("*.tmp")), [])


class PrefStoreTests(unittest.TestCase):
    def test_only_desk_settings_are_kept_and_secrets_are_refused(self) -> None:
        self.assertTrue(wanted("paperTraderPins"))
        self.assertTrue(wanted("paper_trader_strategy_v1"))
        self.assertTrue(wanted("paper.deskSyncUrl"))
        for key in ("paper.deskSyncToken", "paperTraderSchwabAppKey", "paperTraderSessionV1", "other", "paper_trader_probe", "paper_trader_learn_v1", "paper_trader_product_scan_v1", "paperTraderBreaker"):
            self.assertFalse(wanted(key), key)
        with tempfile.TemporaryDirectory() as folder:
            store = PrefStore(Path(folder) / "desk_prefs.json")
            rows = store.update({"paperTraderPins": "[1]", "paper.deskSyncToken": "x", "junk": "y", "paperTraderSymbol": 5})
            self.assertEqual(rows, {"paperTraderPins": "[1]"})
            self.assertEqual(PrefStore(Path(folder) / "desk_prefs.json").load(), rows)
            self.assertEqual(store.update({"paperTraderSymbol": "x" * 30_000}), rows, "large values are refused")
            self.assertEqual(store.update({}, ["paperTraderPins"]), {})


class PrefsRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.server = create_server(Path(self.folder.name) / "paper_state.json", 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        quotes.set_history_sink(None)
        self.folder.cleanup()

    def call(self, path: str, body: dict | None = None, headers: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(self.base + path, data, {"Content-Type": "application/json", **(headers or {})}, method="POST" if data else "GET")
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except HTTPError as exc:
            return exc.code, {}

    def test_settings_round_trip_through_the_desk_with_a_session(self) -> None:
        with patch.dict("os.environ", {"PAPER_TRADER_TEST_HARNESS": "0"}):
            self.assertEqual(self.call("/api/prefs"), (200, {"prefs": {}}))
            self.assertEqual(self.call("/api/prefs", {"prefs": {"paperTraderPins": "[1]"}})[0], 401)
            _, tokens = self.call("/api/system/session")
            headers = {"X-Paper-Session": tokens["bearer"], "X-Paper-CSRF": tokens["csrf"]}
            status, saved = self.call("/api/prefs", {"prefs": {"paperTraderPins": "[1]", "paper.deskSyncToken": "no"}}, headers)
            self.assertEqual((status, saved), (200, {"prefs": {"paperTraderPins": "[1]"}}))
            self.assertEqual(self.call("/api/prefs")[1], {"prefs": {"paperTraderPins": "[1]"}})
        self.assertTrue((Path(self.folder.name) / "desk_prefs.json").is_file())


if __name__ == "__main__":
    unittest.main()
