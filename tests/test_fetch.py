import unittest
from unittest.mock import MagicMock, call

from infra_intelligence.ingest.fetch import ApiError, fetch_json


def _resp(status: int, payload: dict | None = None) -> MagicMock:
    r = MagicMock(status_code=status, text="err")
    r.json.return_value = payload or {}
    return r


class FetchJsonTest(unittest.TestCase):
    def setUp(self):
        self.send = MagicMock()
        self.sleep = MagicMock()

    def fetch(self):
        return fetch_json("Test API", self.send, self.sleep)

    def test_returns_body_without_waiting(self):
        self.send.return_value = _resp(200, {"a": 1})
        self.assertEqual(self.fetch(), {"a": 1})
        self.sleep.assert_not_called()

    def test_waits_longer_after_each_failure(self):
        self.send.side_effect = [_resp(429), _resp(503), _resp(200, {"a": 1})]
        self.assertEqual(self.fetch(), {"a": 1})
        self.assertEqual(self.sleep.call_args_list, [call(2.0), call(4.0)])

    def test_retries_dropped_connections_and_timeouts(self):
        self.send.side_effect = [ConnectionResetError("reset"), TimeoutError("slow"), _resp(200, {"a": 1})]
        self.assertEqual(self.fetch(), {"a": 1})

    def test_retries_an_unreadable_body(self):
        broken = _resp(200)
        broken.json.side_effect = ValueError("not JSON")
        self.send.side_effect = [broken, _resp(200, {"a": 1})]
        self.assertEqual(self.fetch(), {"a": 1})

    def test_gives_up_after_three_attempts(self):
        for failure, status in ((_resp(503), 503), (ConnectionResetError("reset"), None)):
            with self.subTest(status=status):
                self.send.reset_mock()
                self.sleep.reset_mock()
                self.send.side_effect = [failure] * 3
                with self.assertRaises(ApiError) as caught:
                    self.fetch()
                self.assertEqual(caught.exception.status, status)
                self.assertIn("Test API", str(caught.exception))
                self.assertEqual((self.send.call_count, self.sleep.call_count), (3, 2))

    def test_does_not_retry_refused_requests(self):
        self.send.return_value = _resp(400)
        with self.assertRaises(ApiError) as caught:
            self.fetch()
        self.assertEqual(caught.exception.status, 400)
        self.send.assert_called_once()


if __name__ == "__main__":
    unittest.main()
