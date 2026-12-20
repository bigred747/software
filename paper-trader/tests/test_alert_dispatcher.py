import unittest

from paper_trader import alert_dispatcher


class AlertDispatcherTests(unittest.TestCase):
    def test_test_alert_queues_without_channel_secrets(self):
        result = alert_dispatcher.send_test()
        self.assertTrue(result["queued"])
        self.assertTrue(result["alert"]["paper_only"])
        self.assertIn("delivered", result)
        self.assertEqual(result["delivered"]["event"], "test")
        self.assertNotIn("token", str(result).lower())


if __name__ == "__main__":
    unittest.main()
