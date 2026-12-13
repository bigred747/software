"""The browser's contract table and file wiring must match the Python source of truth."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from paper_trader import instruments

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


class JsParityTests(unittest.TestCase):
    def test_futures_table_matches_python(self) -> None:
        text = (WEB / "accounting.js").read_text(encoding="utf-8")
        found = re.search(r"/\*FUTURES\*/(.*?)/\*END\*/", text, re.S)
        self.assertIsNotNone(found)
        table = json.loads(found.group(1))
        expected = {name: list(row[:4]) for name, row in instruments._FUTURES.items()}
        self.assertEqual(table, expected)
        default = re.search(r"const FUTURE_DEFAULT = (\[.*?\]);", text)
        self.assertEqual(json.loads(default.group(1)), list(instruments._FUTURE_DEFAULT))

    def test_page_loads_accounting_before_engine(self) -> None:
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index("accounting.js"), html.index("engine.js"))
        self.assertIn('id="book-chips"', html)

    def test_server_serves_accounting(self) -> None:
        source = (ROOT / "paper_trader" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"/accounting.js"', source)
        self.assertIn('"accounting.js": "text/javascript', source)

    def test_quote_limits_match(self) -> None:
        text = (WEB / "accounting.js").read_text(encoding="utf-8")
        self.assertIn("const THIN_QUOTE_AGE_S = %d;" % instruments.THIN_QUOTE_AGE_S, text)
        self.assertIn("const DELAYED_QUOTE_AGE_S = %d;" % instruments.DELAYED_QUOTE_AGE_S, text)
        self.assertIn("const CRYPTO_QUOTE_AGE_S = %d;" % instruments.CRYPTO_QUOTE_AGE_S, text)


if __name__ == "__main__":
    unittest.main()
