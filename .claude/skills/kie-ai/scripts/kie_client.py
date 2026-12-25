#!/usr/bin/env python3
"""Minimal Kie.ai client: stdlib only, no pip install.

Gets the three things wrong-by-default right:
  * /api/v1/* returns HTTP 200 on errors, so the body's `code` is the real status
  * createTask only queues -- the result needs polling or a webhook
  * `resultJson` is a JSON string inside the JSON body

Usage:
    export KIE_API_KEY=...
    python3 kie_client.py credits
    python3 kie_client.py create <model> '<input json>' [--wait] [--timeout N] [--callback URL]
    python3 kie_client.py poll <taskId> [--timeout N]
    python3 kie_client.py download <kie-url> <outfile>
"""

from __future__ import annotations

import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = "https://api.kie.ai"

# Codes worth another attempt. Everything else fails deterministically until the
# request changes -- see reference/errors.md.
RETRYABLE = frozenset({408, 429, 430, 455, 500})

# Terminal values of data.state.
DONE, FAILED = "success", "fail"
PENDING = frozenset({"waiting", "queuing", "generating"})


class KieError(RuntimeError):
    """A Kie.ai envelope error. `code` is the body's code, not the HTTP status."""

    def __init__(self, code: int, msg: str, payload=None):
        super().__init__(f"kie.ai error {code}: {msg}")
        self.code = code
        self.msg = msg
        self.payload = payload

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE


class TaskFailed(KieError):
    """Task reached state=fail. `fail_code` is the per-task reason."""

    def __init__(self, task_id: str, fail_code: str, fail_msg: str, payload=None):
        RuntimeError.__init__(self, f"task {task_id} failed ({fail_code}): {fail_msg}")
        self.code = 501
        self.msg = fail_msg
        self.payload = payload
        self.task_id = task_id
        self.fail_code = fail_code

    @property
    def retryable(self) -> bool:
        # Only timeouts and upstream errors are worth resubmitting. A moderation
        # rejection ("400") or bad input media ("422") fails the same way forever.
        return self.fail_code in {"408", "500"}


class KieClient:
    def __init__(self, api_key: str | None = None, base_url: str = BASE_URL, timeout: float = 30.0):
        self.api_key = api_key or os.environ.get("KIE_API_KEY") or ""
        if not self.api_key:
            raise KieError(401, "no API key: set KIE_API_KEY or pass api_key=")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    # -- transport ---------------------------------------------------------

    def _request(self, method: str, path: str, body: dict | None = None, params: dict | None = None):
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if data is not None:
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            # Shouldn't happen on /api/v1/* (it answers 200), but the LLM-compat
            # paths use real status codes, and gateways can fail at any time.
            raw = exc.read().decode("utf-8", "replace")
            try:
                payload = json.loads(raw)
            except ValueError:
                raise KieError(exc.code, raw[:300] or exc.reason) from exc
            raise KieError(int(payload.get("code", exc.code)), str(payload.get("msg", exc.reason)), payload) from exc
        except urllib.error.URLError as exc:
            raise KieError(500, f"network error: {exc.reason}") from exc

        try:
            payload = json.loads(raw)
        except ValueError:
            raise KieError(500, f"non-JSON response: {raw[:300]}")

        # The actual status lives in the body.
        code = payload.get("code")
        if code != 200:
            raise KieError(int(code or 500), str(payload.get("msg", "unknown error")), payload)
        return payload.get("data")

    def _retrying(self, method: str, path: str, body=None, params=None, attempts: int = 4):
        """Call with jittered exponential backoff, retryable codes only."""
        for attempt in range(attempts):
            try:
                return self._request(method, path, body, params)
            except KieError as exc:
                if not exc.retryable or attempt == attempts - 1:
                    raise
                # full jitter: 1s, 2s, 4s ... randomized
                time.sleep(random.uniform(0, 2**attempt))

    # -- API ---------------------------------------------------------------

    def credits(self) -> float:
        """Remaining credit balance. Free to call."""
        return self._retrying("GET", "/api/v1/chat/credit")

    def create_task(self, model: str, inp: dict, callback_url: str | None = None) -> str:
        """Queue a generation task, returning its taskId.

        A returned taskId means queued, NOT finished. Persist it immediately:
        the job keeps running server-side even if this process dies.
        """
        body: dict = {"model": model, "input": inp}
        if callback_url:
            body["callBackUrl"] = callback_url
        data = self._retrying("POST", "/api/v1/jobs/createTask", body)
        task_id = (data or {}).get("taskId")
        if not task_id:
            raise KieError(500, f"createTask returned no taskId: {data!r}")
        return task_id

    def get_task(self, task_id: str) -> dict:
        """Raw recordInfo data, with resultJson parsed into `result`."""
        data = self._retrying("GET", "/api/v1/jobs/recordInfo", params={"taskId": task_id}) or {}
        # resultJson is a JSON *string*; `response` is the server's parsed copy,
        # which is absent on older/other model families.
        if isinstance(data.get("response"), dict):
            data["result"] = data["response"]
        else:
            data["result"] = _parse_maybe_json(data.get("resultJson")) or {}
        return data

    def wait(self, task_id: str, timeout: float = 600.0, on_poll=None) -> dict:
        """Poll until terminal. Raises TaskFailed on state=fail, KieError on timeout.

        Interval ramps 3s -> 5s -> 8s -> 15s, well inside the 10 req/s per-taskId
        limit. Default timeout suits most video models; fast image models can use
        far less and 1080p audio-video wants >= 720. See reference/api.md.
        """
        deadline = time.monotonic() + timeout
        intervals, idx = (3.0, 5.0, 8.0, 15.0), 0
        while True:
            task = self.get_task(task_id)
            state = task.get("state")
            if on_poll:
                on_poll(state, task)
            if state == DONE:
                return task
            if state == FAILED:
                raise TaskFailed(
                    task_id, str(task.get("failCode") or ""), str(task.get("failMsg") or "unknown"), task
                )
            if state not in PENDING:
                raise KieError(500, f"unknown task state {state!r}", task)
            if time.monotonic() >= deadline:
                raise KieError(
                    408,
                    f"task {task_id} still {state} after {timeout:.0f}s -- it is probably "
                    f"still running; raise the timeout or query it later",
                    task,
                )
            time.sleep(min(intervals[idx], max(0.0, deadline - time.monotonic())))
            idx = min(idx + 1, len(intervals) - 1)

    def generate(self, model: str, inp: dict, timeout: float = 600.0, callback_url=None) -> dict:
        """create_task + wait. Returns the completed task."""
        return self.wait(self.create_task(model, inp, callback_url), timeout=timeout)

    def download_url(self, url: str) -> str:
        """Temporary download link for a kie.ai result URL. Valid 20 minutes."""
        return self._retrying("POST", "/api/v1/common/download-url", {"url": url})

    def download(self, url: str, path: str) -> str:
        """Fetch a kie.ai result to a local file. Outputs vanish after 14 days."""
        signed = self.download_url(url)
        with urllib.request.urlopen(signed, timeout=max(self.timeout, 120.0)) as resp, open(path, "wb") as fh:
            while chunk := resp.read(1 << 16):
                fh.write(chunk)
        return path


def result_urls(task: dict) -> list[str]:
    """Output URLs from a completed task, whatever shape the model used."""
    res = task.get("result") or {}
    urls = res.get("resultUrls")
    if isinstance(urls, str):  # occasionally a JSON-encoded list
        urls = _parse_maybe_json(urls) or []
    return [u for u in (urls or []) if isinstance(u, str)]


def _parse_maybe_json(value):
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return json.loads(value)
        except ValueError:
            return None
    return None


def verify_webhook(task_id: str, timestamp: str, signature: str, hmac_key: str, max_age: int = 300) -> bool:
    """Verify X-Webhook-Signature: base64(HMAC-SHA256(taskId + "." + ts, key)).

    Rejects stale timestamps and compares in constant time. The signature binds
    only taskId and timestamp, not the body -- treat a callback as a notification
    and re-read recordInfo when you need authoritative state.
    """
    import base64
    import hashlib
    import hmac

    try:
        age = abs(time.time() - int(timestamp))
    except (TypeError, ValueError):
        return False
    if age > max_age:
        return False
    digest = hmac.new(hmac_key.encode(), f"{task_id}.{timestamp}".encode(), hashlib.sha256).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), signature or "")


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    flags = {}
    for a in argv[1:]:
        if a.startswith("--"):
            k, _, v = a[2:].partition("=")
            flags[k] = v or True
    if not args:
        print(__doc__.strip(), file=sys.stderr)
        return 2

    cmd, rest = args[0], args[1:]
    timeout = float(flags.get("timeout") or 600)
    try:
        client = KieClient()
        if cmd == "credits":
            print(client.credits())
        elif cmd == "create":
            if len(rest) < 2:
                print("usage: create <model> '<input json>' [--wait]", file=sys.stderr)
                return 2
            inp = json.loads(rest[1])
            cb = flags.get("callback")
            task_id = client.create_task(rest[0], inp, cb if isinstance(cb, str) else None)
            print(f"taskId: {task_id}", file=sys.stderr)
            if not flags.get("wait"):
                print(task_id)
                return 0
            task = client.wait(
                task_id, timeout=timeout,
                on_poll=lambda s, _t: print(f"  {s}...", file=sys.stderr),
            )
            print(json.dumps({"taskId": task_id, "urls": result_urls(task),
                              "creditsConsumed": task.get("creditsConsumed")}, indent=2))
        elif cmd == "poll":
            if not rest:
                print("usage: poll <taskId>", file=sys.stderr)
                return 2
            task = client.wait(rest[0], timeout=timeout)
            print(json.dumps({"urls": result_urls(task),
                              "creditsConsumed": task.get("creditsConsumed")}, indent=2))
        elif cmd == "download":
            if len(rest) < 2:
                print("usage: download <kie-url> <outfile>", file=sys.stderr)
                return 2
            print(client.download(rest[0], rest[1]))
        else:
            print(f"unknown command {cmd!r}", file=sys.stderr)
            return 2
    except TaskFailed as exc:
        print(f"{exc} (retryable={exc.retryable})", file=sys.stderr)
        return 1
    except KieError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
