import tempfile
import unittest
from pathlib import Path

from paper_trader.order_lifecycle import reconcile, remember


class OrderLifecycleTests(unittest.TestCase):
    def test_repeated_client_id_does_not_create_a_second_order(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "order_ids.json"
            first = remember("abc-1", {"order_id": "7", "symbol": "SPY", "side": "buy", "state": "FILLED"}, path)
            second = remember("abc-1", {"order_id": "8", "symbol": "SPY", "side": "buy", "state": "FILLED"}, path)
            self.assertFalse(first["duplicate"])
            self.assertTrue(second["duplicate"])
            self.assertEqual(second["order_id"], "7")

    def test_reconcile_drops_duplicate_working_ids(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "order_ids.json"
            report = reconcile(
                [
                    {"id": "1", "client_order_id": "same"},
                    {"id": "2", "client_order_id": "same"},
                ],
                path,
            )
            self.assertEqual(len(report["working"]), 1)
            self.assertEqual(report["duplicates_removed"], 1)


if __name__ == "__main__":
    unittest.main()
