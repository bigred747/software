import unittest

from paper_trader import alert_dispatcher


class AlertDispatcherTests(unittest.TestCase):
    def test_test_alert_queues_without_channel_secrets(self):
        result = alert_dispatcher.send_test()
        self.assertTrue(result["queued"])
        self.assertTrue(result["alert"]["paper_only"])
        self.assertIn("delivered", result)
        self.assertEqual(result["delivered"]["event"], "test")
        self.assertIn("Delta unread", result["alert"]["text"])
        self.assertIn("Open interest unread", result["alert"]["text"])
        self.assertNotIn("token", str(result).lower())

    def test_options_alert_keeps_greeks_and_liquidity(self):
        result = alert_dispatcher.enqueue(
            "options",
            {
                "title": "Options strike",
                "text": "SPY CALL score 71 strike 100 vol 120 OI 800 delta 0.55 gamma 0.02 theta -0.04 vega 0.1. Shadow paper. No order was sent.",
                "tone": "prespike",
                "symbol": "SPY",
            },
        )
        text = result["alert"]["text"]
        self.assertIn("score 71", text)
        self.assertIn("OI 800", text)
        self.assertIn("delta 0.55", text)
        self.assertIn("vega 0.1", text)
        self.assertTrue(result["paper_only"])


if __name__ == "__main__":
    unittest.main()
