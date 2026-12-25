# Kie.ai error codes

Two envelopes. Check the right layer:

1. **`/api/v1/*` and the upload API** — always HTTP `200`; the status is the body's `code`.
2. **Vendor-compatible LLM paths** (`/anthropic/v1/*`, `/openai/v1/*`, `/xai/v1/*`,
   `/v1/chat/completions`) — real HTTP status codes and native vendor error JSON. Internal `422`
   normalizes to HTTP `400`; per-key cap `433` normalizes to HTTP `402`.

An async task that was accepted (`code: 200`) but failed during generation reports `code: 200` with
`data.state: "fail"` plus `data.failCode` / `data.failMsg`. Its *webhook* carries top-level
`code: 501`.

All failures cost 0 credits.

| Code | Meaning | Retry? |
|---:|---|---|
| `200` | Success. On `createTask`, queued only — check `state` via `recordInfo`. | — |
| `400` | Invalid request, or (async `failCode: "400"`) prompt/media hit content moderation. | **No.** Fix params or revise the prompt. Never loop a moderation failure. |
| `401` | Missing/malformed/invalid/expired key, server IP not in the key's whitelist, or key not authorized for that model. | **No.** Fix at https://kie.ai/api-key |
| `402` | Insufficient credits. | **No.** Pause the queue, alert, top up. |
| `404` | Wrong path, wrong HTTP method, or unknown `model`. | **No.** Check the model id against its doc page. |
| `408` | Async generation timed out. Auto-refunded. | **Yes** — new task, with backoff, 1–2 attempts. |
| `410` | Model permanently retired; `msg` names the replacement. | **No.** Migrate. |
| `413` | Payload too large (prompt or inline base64). | **No.** Shorten, or upload media instead of inlining. |
| `422` | Validation error: missing `input` field, bad enum, unsupported ratio/resolution, invalid JSON, unreachable media URL, non-kie URL passed to `download-url`, or `taskId` unknown / belonging to another account (`recordInfo is null`). | **No.** Fix the payload; verify input URLs return 200. |
| `429` | Rate limited, or too many concurrent requests for that model. Never queued. | **Yes** — jittered exponential backoff; honor `Retry-After`. |
| `430` | Large-file upload burst (>20 MB) exceeded. | **Yes** — backoff. |
| `433` | Per-key hourly/daily/total credit cap exceeded (includes in-flight reservations). | **No tight loop.** Raise the cap or wait for the window to roll. |
| `455` | Scheduled maintenance. | **Yes** — 30–120s backoff. |
| `500` | Server/upstream exception. Auto-refunded. | **Yes** — `1s → 2s → 4s` + jitter, ≤3 attempts. If `msg` mentions an account freeze, contact support instead. |
| `501` | Webhook-level marker that the async task ended in `state: "fail"`. | Only if `failCode` is `"408"` or `"500"`. Not for `"400"` or `"422"`. |
| `505` | Feature or legacy sub-mode disabled. | **No.** Switch to the active variant. |

## Retryable set

`408`, `429`, `430`, `455`, `500`, `501`(transient `failCode` only). Everything else needs a changed
request. `scripts/kie_client.py` encodes exactly this.

## Common traps

**Moderation vs. transient failure.** `failCode: "400"`, or a `failMsg` mentioning sensitive words
or safety filters, is deterministic — surface `failMsg` to the user so they can revise. Only
`"408"` and `"500"` deserve a retry.

**`422` on media URLs.** Reference URLs in `input` must be publicly fetchable over HTTPS with no
cookies and no IP-bound signature, and must still be alive when the task dequeues. A presigned URL
that expires in the queue, or an origin that blocks non-browser User-Agents, fails the task. Stage
through the file upload API instead.

**Interceptors that only retry non-2xx** silently miss `code: 429` from `createTask`, because the
HTTP status was 200.

**Claude 5.6 models and `thinking`.** `claude-opus-5-6` / `claude-sonnet-5-6` use always-on adaptive
thinking. Passing legacy `thinking: {"type": "disabled"}` or manual `budget_tokens` is HTTP `400` by
protocol design — use `output_config: {"effort": "low"|"medium"|"high"|"xhigh"|"max"}`.

## Reporting

Get the `taskId` (or the `request-id` response header on `/anthropic/v1/messages`), check
https://kie.ai/logs, then use the Discord/Telegram link in the dashboard, or support@kie.ai.
