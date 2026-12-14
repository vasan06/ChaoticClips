import threading
import unittest
from unittest.mock import patch
import ping


class LocalSmokeTests(unittest.TestCase):
    def test_loopback(self):
        self.assertEqual(ping.target("http://127.0.0.1:8000/a?q=1"), ("127.0.0.1", 8000, "/a?q=1"))

    def test_external_rejected(self):
        for url in ("https://youtube.com", "http://example.com", "http://8.8.8.8", "http://localhost"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                ping.target(url)

    def test_stop(self):
        stop = threading.Event()
        stop.set()
        with patch("ping.check") as check:
            ping.run(["http://127.0.0.1"], 10, stop, lambda *args: None)
            check.assert_not_called()

    def test_results(self):
        results = []
        with patch("ping.check", return_value=(True, "HTTP 200")):
            ping.run(["http://127.0.0.1"], 2, threading.Event(), lambda *args: results.append(args))
        self.assertEqual(len(results), 2)
        self.assertTrue(all(result[0] for result in results))


if __name__ == "__main__":
    unittest.main()
