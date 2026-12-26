"""Zip picker must see Install-prefixed downloads and skip an older Paper-Trader.zip."""

from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from tools.pick_upgrade_zip import KEEP_SEAL, pick


def write_zip(path: Path, version: str) -> None:
    html = (
        '<button type="button" data-dock="f401k">Master 401k</button>'
        '<button type="button" data-dock="optionsdesk">Options</button>'
    )
    with zipfile.ZipFile(path, "w") as packed:
        packed.writestr("paper-trader/VERSION", version + "\n")
        packed.writestr("paper-trader/web/index.html", html)


class PickUpgradeZipTests(unittest.TestCase):
    def test_install_prefixed_keep_seal_beats_old_paper_trader_zip(self) -> None:
        keep = ".".join(str(part) for part in KEEP_SEAL)
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            downloads = home / "Downloads"
            downloads.mkdir()
            old = downloads / "Paper-Trader.zip"
            named = downloads / f"Install Paper-Trader-{keep}.zip"
            write_zip(old, "1.10.12")
            write_zip(named, keep)
            chosen = pick(home)
            self.assertIsNotNone(chosen)
            self.assertEqual(chosen.resolve(), named.resolve())


if __name__ == "__main__":
    unittest.main()
