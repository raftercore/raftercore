#!/usr/bin/env python3
"""Offline tests for kie_client. No network, no API key, stdlib only.

    python3 -m unittest discover -s scripts -p 'test_*.py'
"""

import os
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kie_client import (  # noqa: E402
    KieClient, KieError, TaskFailed, result_urls, verify_webhook,
)


def client(**kw):
    return KieClient(api_key="test-key", **kw)


class Transport:
    """Stands in for _request, returning queued payloads."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, path, body=None, params=None):
        self.calls.append((method, path, body, params))
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        return item


class TestEnvelope(unittest.TestCase):
    def test_missing_key_is_rejected(self):
        with unittest.mock.patch.dict(os.environ, {"KIE_API_KEY": ""}, clear=False):
            with self.assertRaises(KieError) as ctx:
                KieClient()
        self.assertEqual(ctx.exception.code, 401)

    def test_body_code_beats_http_200(self):
        """A 429 arrives as HTTP 200; it must still raise, not return data."""
        c = client()
        t = Transport(KieError(429, "too fast"))
        c._request = t
        with unittest.mock.patch("kie_client.time.sleep"):
            with self.assertRaises(KieError) as ctx:
                c.credits()
        self.assertEqual(ctx.exception.code, 429)
        self.assertEqual(len(t.calls), 4, "429 is retried up to the attempt limit, then raised")

    def test_retry_classification(self):
        for code in (408, 429, 430, 455, 500):
            self.assertTrue(KieError(code, "x").retryable, code)
        for code in (400, 401, 402, 404, 410, 413, 422, 433, 505):
            self.assertFalse(KieError(code, "x").retryable, code)

    def test_retries_then_succeeds(self):
        c = client()
        t = Transport(KieError(429, "slow down"), 42.0)
        c._request = t
        with unittest.mock.patch("kie_client.time.sleep"):
            self.assertEqual(c.credits(), 42.0)
        self.assertEqual(len(t.calls), 2)

    def test_does_not_retry_non_retryable(self):
        c = client()
        t = Transport(KieError(402, "broke"))
        c._request = t
        with self.assertRaises(KieError):
            c.credits()
        self.assertEqual(len(t.calls), 1, "402 must not be retried")


class TestCreateTask(unittest.TestCase):
    def test_returns_task_id_and_sends_shape(self):
        c = client()
        t = Transport({"taskId": "abc123"})
        c._request = t
        self.assertEqual(c.create_task("wan/3-0-video", {"prompt": "hi"}, "https://x.test/h"), "abc123")
        method, path, body, _ = t.calls[0]
        self.assertEqual((method, path), ("POST", "/api/v1/jobs/createTask"))
        self.assertEqual(body, {"model": "wan/3-0-video", "input": {"prompt": "hi"},
                                "callBackUrl": "https://x.test/h"})

    def test_omits_callback_when_absent(self):
        c = client()
        t = Transport({"taskId": "abc"})
        c._request = t
        c.create_task("m", {})
        self.assertNotIn("callBackUrl", t.calls[0][2])

    def test_missing_task_id_raises(self):
        c = client()
        c._request = Transport({})
        with self.assertRaises(KieError):
            c.create_task("m", {})


class TestPolling(unittest.TestCase):
    def test_waits_through_pending_states(self):
        c = client()
        t = Transport(
            {"state": "waiting"},
            {"state": "generating"},
            {"state": "success", "resultJson": '{"resultUrls":["https://out/v.mp4"]}',
             "creditsConsumed": 12},
        )
        c._request = t
        with unittest.mock.patch("kie_client.time.sleep"):
            task = c.wait("tid", timeout=100)
        self.assertEqual(result_urls(task), ["https://out/v.mp4"])
        self.assertEqual(task["creditsConsumed"], 12)

    def test_fail_raises_with_failcode(self):
        c = client()
        c._request = Transport(
            {"state": "fail", "failCode": "400", "failMsg": "Sensitive words detected"}
        )
        with self.assertRaises(TaskFailed) as ctx:
            c.wait("tid", timeout=10)
        self.assertEqual(ctx.exception.fail_code, "400")
        self.assertFalse(ctx.exception.retryable, "moderation must not be retried")

    def test_transient_failcode_is_retryable(self):
        c = client()
        c._request = Transport({"state": "fail", "failCode": "408", "failMsg": "timeout"})
        with self.assertRaises(TaskFailed) as ctx:
            c.wait("tid", timeout=10)
        self.assertTrue(ctx.exception.retryable)

    def test_timeout_reports_408_not_hang(self):
        c = client()
        c._request = Transport({"state": "generating"})
        with unittest.mock.patch("kie_client.time.sleep"):
            with self.assertRaises(KieError) as ctx:
                c.wait("tid", timeout=0)
        self.assertEqual(ctx.exception.code, 408)

    def test_unknown_state_raises(self):
        c = client()
        c._request = Transport({"state": "exploded"})
        with self.assertRaises(KieError):
            c.wait("tid", timeout=10)

    def test_polls_by_task_id(self):
        c = client()
        t = Transport({"state": "success", "resultJson": "{}"})
        c._request = t
        c.get_task("tid-9")
        self.assertEqual(t.calls[0][3], {"taskId": "tid-9"})


class TestResultParsing(unittest.TestCase):
    def test_parses_result_json_string(self):
        c = client()
        c._request = Transport({"state": "success", "resultJson": '{"resultUrls":["a","b"]}'})
        self.assertEqual(result_urls(c.get_task("t")), ["a", "b"])

    def test_prefers_server_parsed_response(self):
        c = client()
        c._request = Transport({"state": "success", "resultJson": "ignored",
                                "response": {"resultUrls": ["parsed"]}})
        self.assertEqual(result_urls(c.get_task("t")), ["parsed"])

    def test_text_output_has_no_urls(self):
        c = client()
        c._request = Transport({"state": "success",
                                "resultJson": '{"resultObject":{"subject_status":1}}'})
        task = c.get_task("t")
        self.assertEqual(result_urls(task), [])
        self.assertEqual(task["result"]["resultObject"]["subject_status"], 1)

    def test_null_result_json_is_safe(self):
        c = client()
        c._request = Transport({"state": "fail", "resultJson": None})
        self.assertEqual(result_urls(c.get_task("t")), [])

    def test_malformed_result_json_is_safe(self):
        c = client()
        c._request = Transport({"state": "success", "resultJson": "{not json"})
        self.assertEqual(result_urls(c.get_task("t")), [])


class TestWebhookVerification(unittest.TestCase):
    KEY = "s3cret"

    def sign(self, task_id, ts, key=None):
        import base64, hashlib, hmac
        d = hmac.new((key or self.KEY).encode(), f"{task_id}.{ts}".encode(), hashlib.sha256).digest()
        return base64.b64encode(d).decode()

    def test_accepts_valid_signature(self):
        import time as _t
        ts = str(int(_t.time()))
        self.assertTrue(verify_webhook("tid", ts, self.sign("tid", ts), self.KEY))

    def test_rejects_wrong_key(self):
        import time as _t
        ts = str(int(_t.time()))
        self.assertFalse(verify_webhook("tid", ts, self.sign("tid", ts, "other"), self.KEY))

    def test_rejects_replay_beyond_300s(self):
        import time as _t
        ts = str(int(_t.time()) - 301)
        self.assertFalse(verify_webhook("tid", ts, self.sign("tid", ts), self.KEY))

    def test_rejects_tampered_task_id(self):
        import time as _t
        ts = str(int(_t.time()))
        self.assertFalse(verify_webhook("other", ts, self.sign("tid", ts), self.KEY))

    def test_rejects_garbage_timestamp(self):
        self.assertFalse(verify_webhook("tid", "not-a-number", "x", self.KEY))


class TestDownload(unittest.TestCase):
    def test_requests_signed_url(self):
        c = client()
        t = Transport("https://signed.test/f.mp4")
        c._request = t
        self.assertEqual(c.download_url("https://tempfile.kie/x"), "https://signed.test/f.mp4")
        method, path, body, _ = t.calls[0]
        self.assertEqual((method, path), ("POST", "/api/v1/common/download-url"))
        self.assertEqual(body, {"url": "https://tempfile.kie/x"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
