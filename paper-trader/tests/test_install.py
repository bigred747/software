"""The newest Paper Trader copy replaces older ones in the home folders."""

from __future__ import annotations

import tests.quiet_logs  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paper_trader.install import (
    canonical_folder,
    collect_ticket_fills,
    erase_other_installs,
    find_installs,
    install_newest,
    is_install,
    other_copies,
    read_install_version,
    remove_desktop_opener,
    rescue_from_temp_zip,
    single_copy_status,
    write_desktop_opener,
)


def make_install(folder: Path, version: str, marker: str = "") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Start-Paper-Trader.bat").write_text("@echo off\r\n", encoding="utf-8")
    package = folder / "paper_trader"
    package.mkdir()
    (package / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    (folder / "VERSION").write_text(version + "\n", encoding="utf-8")
    if marker:
        (folder / marker).write_text("keep\n", encoding="utf-8")


class InstallTests(unittest.TestCase):
    def test_newest_copy_goes_to_documents_and_other_folders_stay(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            old = home / "Downloads" / "paper-trader"
            source = home / "Desktop" / "Paper-Trader" / "paper-trader"
            notes = home / "Downloads" / "notes"
            make_install(old, "1.0.0")
            make_install(source, "1.4.0")
            notes.mkdir(parents=True)
            (notes / "keep.txt").write_text("leave this\n", encoding="utf-8")
            (home / "Documents").mkdir()
            dest, action = install_newest(source, home)
            self.assertEqual(dest, canonical_folder(home).resolve())
            self.assertEqual(action, "remove-source")
            self.assertTrue(is_install(dest))
            self.assertTrue(is_install(old))
            self.assertTrue(source.exists())
            self.assertEqual((notes / "keep.txt").read_text(encoding="utf-8"), "leave this\n")
            self.assertEqual(set(find_installs(home)), {dest, source.resolve(), old.resolve()})

    def test_older_launch_does_not_replace_the_newest_copy(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            source = home / "Downloads" / "paper-trader"
            dest = canonical_folder(home)
            make_install(source, "1.0.0")
            make_install(dest, "9.0.0", marker="KEEP")
            installed, action = install_newest(source, home)
            self.assertEqual(installed, dest.resolve())
            self.assertEqual(action, "remove-source")
            self.assertTrue((dest / "KEEP").is_file())
            self.assertEqual((dest / "VERSION").read_text(encoding="utf-8").strip(), "9.0.0")

    def test_documents_folder_itself_is_not_removed(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            documents = home / "Documents"
            make_install(documents, "1.0.0")
            source = home / "Downloads" / "paper-trader"
            make_install(source, "1.4.0")
            dest, _action = install_newest(source, home)
            self.assertTrue(documents.is_dir())
            self.assertTrue((documents / "Start-Paper-Trader.bat").is_file())
            self.assertTrue(is_install(dest))

    def test_other_copies_are_listed_and_never_deleted(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            setup = home / "Documents" / "PaperTrader-setup" / "paper-trader"
            dest = canonical_folder(home)
            notes = home / "Documents" / "taxes"
            make_install(setup, "1.9.17")
            make_install(dest, "1.9.18")
            notes.mkdir()
            (notes / "keep.txt").write_text("leave\n", encoding="utf-8")
            self.assertEqual(other_copies(home, dest), [setup.resolve()])
            self.assertEqual(other_copies(home, setup), [dest.resolve()])
            self.assertTrue(is_install(setup))
            self.assertTrue(is_install(dest))
            self.assertEqual((notes / "keep.txt").read_text(encoding="utf-8"), "leave\n")

    def test_incomplete_extracts_without_version_do_not_inflate_copy_count(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            dest = canonical_folder(home)
            junk = home / "Downloads" / "paper-trader"
            make_install(dest, "1.10.26")
            junk.mkdir(parents=True)
            (junk / "Start-Paper-Trader.bat").write_text("@echo off\r\n", encoding="utf-8")
            package = junk / "paper_trader"
            package.mkdir()
            (package / "__init__.py").write_text('__version__ = "1.0.0"\n', encoding="utf-8")
            # No VERSION file — leftover unzip debris.
            self.assertFalse(is_install(junk))
            status = single_copy_status(home)
            self.assertTrue(status["ok"])
            self.assertIn("1 of 2 kept", str(status["detail"]))
            self.assertEqual(find_installs(home), [dest.resolve()])

    def test_installing_never_ends_programs_or_deletes_other_folders(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            source = home / "Downloads" / "paper-trader"
            old = home / "Documents" / "paper-trader"
            make_install(source, "1.10.4")
            make_install(old, "1.0.0")
            with patch("subprocess.Popen") as popen, patch("subprocess.run") as run, patch("os.kill") as kill:
                install_newest(source, home)
            popen.assert_not_called()
            run.assert_not_called()
            kill.assert_not_called()
            self.assertTrue(is_install(source))
            self.assertTrue(is_install(old))

    def test_desktop_opener_is_a_plain_file_on_each_desktop(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            dest = canonical_folder(home)
            make_install(dest, "1.9.18")
            (dest / "Start-Paper-Trader.bat").write_text("@echo off\r\n", encoding="utf-8")
            (dest / "2 Open Paper Trader.bat").write_text("@echo off\r\n", encoding="utf-8")
            (dest / "Stop-Paper-Trader.bat").write_text("@echo off\r\n", encoding="utf-8")
            (home / "Desktop").mkdir()
            (home / "OneDrive" / "Desktop").mkdir(parents=True)
            written = write_desktop_opener(dest, home)
            # 2 desktops × (START + STOP + folder START/STOP + README + folder beacon + root beacon)
            self.assertEqual(len(written), 14)
            text = (home / "Desktop" / "!!! START Paper Trader.bat").read_text(encoding="utf-8").lower()
            self.assertIn("start-paper-trader.bat", text)
            self.assertIn("color 0a", text)
            self.assertIn("for %%i in (1 2 3)", text)
            self.assertIn(str(dest).lower(), text)
            self.assertNotIn("powershell", text)
            self.assertNotIn("wscript", text)
            stop = (home / "Desktop" / "!!! STOP Paper Trader.bat").read_text(encoding="utf-8").lower()
            self.assertIn("stop-paper-trader.bat", stop)
            self.assertIn("color 0c", stop)
            self.assertIn(str(dest).lower(), stop)
            box = home / "Desktop" / "!!! PAPER TRADER"
            self.assertTrue(box.is_dir())
            self.assertTrue((box / "!!! START Paper Trader.bat").is_file())
            self.assertTrue((box / "READ ME - CLICK START.txt").is_file())
            beacon = home / "Desktop" / "!!! BLINKS - PAPER TRADER.html"
            self.assertTrue(beacon.is_file())
            self.assertIn("@keyframes blink", beacon.read_text(encoding="utf-8"))

    def test_stop_desk_clears_pid_and_asks_learner_to_close(self) -> None:
        from paper_trader.install import stop_desk, write_desk_pid

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write_desk_pid(root, pid=4242)
            with patch("paper_trader.learn.stop_learner", return_value=5151) as stop_learn, patch(
                "paper_trader.learn.end_learner_pid"
            ) as end_pid, patch("paper_trader.install._pids_listening_on_port", return_value=[]):
                report = stop_desk(root, port=8765)
            stop_learn.assert_called_once()
            end_pid.assert_called_with(4242)
            self.assertEqual(report["closed"], [5151, 4242])
            self.assertFalse((root / "desk.pid").is_file())

    def test_rescue_from_temp_zip_copies_out_and_writes_desktop(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            temp_zip = home / "AppData" / "Local" / "Temp" / "Temp1_Paper-Trader.zip" / "paper-trader"
            make_install(temp_zip, "1.10.55")
            (temp_zip / "web").mkdir(parents=True, exist_ok=True)
            (temp_zip / "web" / "app.js").write_text('const VERSION = "1.10.55";\n', encoding="utf-8")
            landed = rescue_from_temp_zip(temp_zip, home)
            self.assertTrue((landed / "Start-Paper-Trader.bat").is_file())
            self.assertNotIn(".zip.", str(landed).lower().replace("/", "\\"))
            desktop = home / "Desktop" / "!!! START Paper Trader.bat"
            self.assertTrue(desktop.is_file())
            self.assertIn("start-paper-trader.bat", desktop.read_text(encoding="utf-8").lower())
            self.assertTrue((home / "Desktop" / "!!! PAPER TRADER").is_dir())

    def test_a_locked_folder_reports_a_clean_failure(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            source = home / "Desktop" / "paper-trader"
            make_install(source, "1.9.6")
            (home / "Documents").mkdir()
            with patch("paper_trader.install._replace_install", side_effect=PermissionError("locked")):
                with self.assertRaises(ValueError) as caught:
                    install_newest(source, home)
            self.assertIn("Opening the new copy instead.", str(caught.exception))

    def test_artex_folders_cannot_install_or_count_as_paper_trader(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            foreign = home / "Documents" / "Artex" / "paper-trader"
            make_install(foreign, "9.9.9")
            (home / "Documents").mkdir(exist_ok=True)
            self.assertFalse(is_install(foreign))
            with self.assertRaises(ValueError) as blocked:
                install_newest(foreign, home)
            self.assertIn("artex", str(blocked.exception).lower())

    def test_erase_others_keeps_two_most_recent_bots_only(self) -> None:
        from paper_trader.install import KEEP_VERSION, LAB_MARKER, lab_folder

        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            keep = canonical_folder(home)
            lab = lab_folder(home)
            old = home / "Downloads" / "paper-trader"
            mid = home / "Desktop" / "Paper Trader 1.10.50"
            notes = home / "Documents" / "taxes"
            make_install(keep, KEEP_VERSION)
            (keep / "2 Open Paper Trader.bat").write_text("@echo off\r\n", encoding="utf-8")
            make_install(lab, KEEP_VERSION)
            (lab / LAB_MARKER).write_text("Fibs Lab\n", encoding="utf-8")
            (lab / "2 Open Paper Trader.bat").write_text("@echo off\r\n", encoding="utf-8")
            make_install(old, "1.10.39")
            make_install(mid, "1.10.50")
            notes.mkdir(parents=True)
            (notes / "keep.txt").write_text("leave\n", encoding="utf-8")
            (home / "Desktop").mkdir(exist_ok=True)
            old_zip = home / "Downloads" / "Paper-Trader-1.10.50-slim.zip"
            seal_zip = home / "Downloads" / f"Paper-Trader-{KEEP_VERSION}-slim.zip"
            lab_zip = home / "Downloads" / "Paper-Trader-Fibs-Lab.zip"
            old_zip.write_bytes(b"zip")
            seal_zip.write_bytes(b"keep")
            lab_zip.write_bytes(b"labzip")
            setup = home / "Documents" / "PaperTrader-setup"
            setup.mkdir()
            make_install(setup / "paper-trader", "1.10.48")
            closed: list[int] = []

            def fake_killer(pid: int) -> None:
                closed.append(pid)

            with patch("paper_trader.learn.stop_learner", side_effect=lambda state, killer=None, wait=0.0: 4242):
                with patch("paper_trader.install._resume_learner"):
                    report = erase_other_installs(home, keep=keep, killer=fake_killer)
            self.assertEqual(Path(str(report["keep"])), keep.resolve())
            self.assertEqual(Path(str(report["keep_lab"])), lab.resolve())
            self.assertEqual(report["keep_version"], KEEP_VERSION)
            self.assertEqual(report["zips_removed"], [])
            self.assertFalse(old.exists())
            self.assertFalse(mid.exists())
            self.assertFalse(setup.exists(), "PaperTrader-setup-* staging trees must be erased")
            self.assertTrue(is_install(keep))
            self.assertTrue(is_install(lab))
            self.assertEqual((notes / "keep.txt").read_text(encoding="utf-8"), "leave\n")
            # Zips and other files stay — erase only removes older bots + setup staging.
            self.assertTrue(old_zip.is_file())
            self.assertTrue(seal_zip.is_file())
            self.assertTrue(lab_zip.is_file())
            self.assertEqual(set(find_installs(home)), {keep.resolve(), lab.resolve()})
            opener = home / "Desktop" / "!!! START Paper Trader.bat"
            self.assertTrue(opener.is_file())
            self.assertIn(str(keep), opener.read_text(encoding="utf-8"))
            self.assertTrue((home / "Desktop" / "!!! PAPER TRADER").is_dir())
            status = single_copy_status(home)
            self.assertTrue(status["ok"])
            self.assertIn("2 of 2", str(status["detail"]))

    def test_erase_others_keeps_two_newest_when_lab_missing(self) -> None:
        from paper_trader.install import KEEP_VERSION

        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            newest = canonical_folder(home)
            second = home / "Desktop" / "Paper Trader recent"
            older = home / "Downloads" / "paper-trader-old"
            make_install(newest, KEEP_VERSION)
            make_install(second, "1.12.0")
            make_install(older, "1.10.40")
            (home / "Desktop").mkdir(exist_ok=True)
            with patch("paper_trader.learn.stop_learner", side_effect=lambda state, killer=None, wait=0.0: None):
                with patch("paper_trader.install._resume_learner"):
                    report = erase_other_installs(home, keep=newest)
            self.assertTrue(is_install(newest))
            self.assertTrue(is_install(second))
            self.assertFalse(older.exists())
            self.assertEqual(set(Path(p).resolve() for p in report["keeps"]), {newest.resolve(), second.resolve()})
            self.assertEqual(report["zips_removed"], [])

    def test_force_upgrade_replaces_old_documents_desk(self) -> None:
        from paper_trader.install import KEEP_VERSION, force_upgrade

        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            pack = home / "extracted" / "paper-trader"
            make_install(pack, KEEP_VERSION)
            (pack / "web").mkdir(parents=True, exist_ok=True)
            (pack / "web" / "app.js").write_text(f'const VERSION = "{KEEP_VERSION}";\n', encoding="utf-8")
            (pack / "web" / "index.html").write_text(
                f'<meta name="paper-build" content="{KEEP_VERSION}">\n', encoding="utf-8"
            )
            dest = canonical_folder(home)
            make_install(dest, "1.10.40")
            (dest / "web").mkdir(parents=True, exist_ok=True)
            (dest / "web" / "app.js").write_text('const VERSION = "1.10.40";\n', encoding="utf-8")
            (dest / "web" / "index.html").write_text(
                '<meta name="paper-build" content="1.10.40">\n', encoding="utf-8"
            )
            with patch("paper_trader.install._resume_learner"), patch(
                "paper_trader.learn.ask_learners_to_close"
            ), patch("paper_trader.learn.end_learner_pid"), patch(
                "paper_trader.schwab_env.ensure_env_file"
            ), patch("paper_trader.install.erase_other_installs", return_value={
                "keep": str(dest),
                "keep_version": KEEP_VERSION,
                "erased": [],
                "closed": [],
                "zips_removed": [],
            }):
                out = force_upgrade(pack, home)
            self.assertEqual(out, dest.resolve())
            self.assertEqual(read_install_version(dest), KEEP_VERSION)
            self.assertIn(f'const VERSION = "{KEEP_VERSION}"', (dest / "web" / "app.js").read_text(encoding="utf-8"))
            self.assertTrue((dest / "SEAL.txt").is_file())
            olds = list((home / "Documents").glob("Paper Trader-OLD-*"))
            self.assertTrue(olds, "old desk should be renamed aside")

    def test_force_upgrade_keeps_runtime_when_slim_pack_has_none(self) -> None:
        """Slim packs omit runtime — upgrading must not wipe the working python.exe."""
        from paper_trader.install import KEEP_VERSION, force_upgrade

        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            pack = home / "extracted" / "paper-trader"
            make_install(pack, KEEP_VERSION)
            (pack / "web").mkdir(parents=True, exist_ok=True)
            (pack / "web" / "app.js").write_text(f'const VERSION = "{KEEP_VERSION}";\n', encoding="utf-8")
            (pack / "web" / "index.html").write_text(
                f'<meta name="paper-build" content="{KEEP_VERSION}">\n', encoding="utf-8"
            )
            dest = canonical_folder(home)
            make_install(dest, "1.10.40")
            (dest / "web").mkdir(parents=True, exist_ok=True)
            (dest / "web" / "app.js").write_text('const VERSION = "1.10.40";\n', encoding="utf-8")
            (dest / "web" / "index.html").write_text(
                '<meta name="paper-build" content="1.10.40">\n', encoding="utf-8"
            )
            (dest / "runtime").mkdir(parents=True, exist_ok=True)
            (dest / "runtime" / "python.exe").write_bytes(b"fake-python")
            with patch("paper_trader.install._resume_learner"), patch(
                "paper_trader.learn.ask_learners_to_close"
            ), patch("paper_trader.learn.end_learner_pid"), patch(
                "paper_trader.schwab_env.ensure_env_file"
            ), patch("paper_trader.install.erase_other_installs", return_value={
                "keep": str(dest),
                "keep_version": KEEP_VERSION,
                "erased": [],
                "closed": [],
                "zips_removed": [],
            }):
                force_upgrade(pack, home)
            self.assertTrue((dest / "runtime" / "python.exe").is_file())
            self.assertEqual((dest / "runtime" / "python.exe").read_bytes(), b"fake-python")
            self.assertEqual(read_install_version(dest), KEEP_VERSION)

    def test_desktop_opener_can_be_removed_and_only_ours(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            dest = canonical_folder(home)
            make_install(dest, "1.9.18")
            (dest / "2 Open Paper Trader.bat").write_text("@echo off\r\n", encoding="utf-8")
            (dest / "Stop-Paper-Trader.bat").write_text("@echo off\r\n", encoding="utf-8")
            (home / "Desktop").mkdir()
            write_desktop_opener(dest, home)
            removed = remove_desktop_opener(home)
            self.assertGreaterEqual(len(removed), 2)
            self.assertFalse((home / "Desktop" / "!!! START Paper Trader.bat").exists())
            self.assertFalse((home / "Desktop" / "!!! STOP Paper Trader.bat").exists())
            (home / "Desktop" / "!!! START Paper Trader.bat").write_text("someone else's file\n", encoding="utf-8")
            self.assertEqual(remove_desktop_opener(home), [])
            self.assertTrue((home / "Desktop" / "!!! START Paper Trader.bat").exists())

    def test_collect_ticket_fills_scans_every_bot_book(self) -> None:
        import json

        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            main = canonical_folder(home)
            other = home / "Documents" / "PaperTrader-setup-9" / "paper-trader"
            make_install(main, "1.12.20")
            make_install(other, "1.12.15")
            book = {
                "version": 1,
                "sessions": {
                    "AAPL": {
                        "symbol": "AAPL",
                        "shares": 28.1599,
                        "entryPrice": 354.94,
                        "entryDate": "2026-11-12",
                        "last": 353.21,
                        "lastAction": "buy",
                        "working": [],
                        "fills": [
                            {
                                "at": 1794532601,
                                "symbol": "AAPL",
                                "side": "buy",
                                "qty": 28.1599,
                                "price": 354.94,
                                "pnl": 0.0,
                                "reason": "ticket · True momentum",
                            }
                        ],
                    }
                },
            }
            (main / "paper_book.json").write_text(json.dumps(book), encoding="utf-8")
            other_book = json.loads(json.dumps(book))
            other_book["sessions"]["ES"] = {
                "symbol": "ES",
                "shares": 0,
                "working": [{"id": 3, "side": "buy", "type": "limit", "limit": 100}],
                "fills": [
                    {
                        "at": 1794532336,
                        "symbol": "ES",
                        "side": "sell",
                        "qty": 1.3,
                        "price": 7630.68,
                        "pnl": -19.65,
                        "reason": "ticket · Average 55",
                    }
                ],
            }
            (other / "paper_book.json").write_text(json.dumps(other_book), encoding="utf-8")
            out = home / "Desktop" / "rescue-out"
            report = collect_ticket_fills(home, out_dir=out)
            self.assertEqual(len(report["books"]), 2)
            self.assertEqual(len(report["fills"]), 3)
            self.assertEqual(len(report["working"]), 1)
            self.assertTrue(Path(str(report["report"])).is_file())
            text = Path(str(report["report"])).read_text(encoding="utf-8")
            self.assertIn("AAPL", text)
            self.assertIn("ES", text)


if __name__ == "__main__":
    unittest.main()
