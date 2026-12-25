---
name: kie-ai
description: Call the Kie.ai unified AI API to generate images, video, music, speech, or chat completions. Use for Veo, Kling, Wan, Seedream, nano-banana, GPT Image, Suno, ElevenLabs, Hailuo, Runway and other models hosted on kie.ai — creating generation tasks, polling task status, handling webhooks, checking credits, uploading input files, and debugging kie.ai error codes.
license: Apache-2.0
---

# Kie.ai unified API

One API key and one credit balance for 200+ image, video, music, audio and chat models.

- **Base URL**: `https://api.kie.ai`
- **Auth**: `Authorization: Bearer $KIE_API_KEY` + `Content-Type: application/json`
- **Keys**: https://kie.ai/api-key · **Models/pricing**: https://kie.ai/market, https://kie.ai/pricing · **Task logs**: https://kie.ai/logs

Never put the key in frontend code. Read it from the environment (`KIE_API_KEY`), never hardcode it.

## The two rules that cause most bugs

**1. `/api/v1/*` returns HTTP 200 even on error.** The real status is the JSON `code` field. An HTTP
client that only branches on non-2xx will read `data.taskId` off a 402 or 429 body and get `None`.
Always check `code == 200` first.

```json
{"code": 429, "msg": "Your call frequency is too high. Please try again later.", "data": null}
```

The vendor-compatible LLM paths (`/anthropic/v1/*`, `/openai/v1/*`, `/xai/v1/*`, `/v1/chat/completions`)
are the exception: they return real HTTP status codes and native vendor error JSON, so official SDKs
work unmodified.

**2. `code: 200` from `createTask` means queued, not finished.** It only confirms the task passed
validation. The result comes from a webhook or from polling `recordInfo` until `state` is terminal.

## Generation: create, then poll

Image, video and music generation is asynchronous. Chat models are synchronous and return directly.

```bash
# 1. Create
curl -X POST "https://api.kie.ai/api/v1/jobs/createTask" \
  -H "Authorization: Bearer $KIE_API_KEY" -H "Content-Type: application/json" \
  -d '{"model":"wan/3-0-video","callBackUrl":"https://yourdomain.com/hooks/kie",
       "input":{"prompt":"a cat on a moonlit roof"}}'
# -> {"code":200,"msg":"success","data":{"taskId":"dc1928bf..."}}

# 2. Poll
curl "https://api.kie.ai/api/v1/jobs/recordInfo?taskId=dc1928bf..." \
  -H "Authorization: Bearer $KIE_API_KEY"
```

`createTask` body: `model` and `input` are required, `callBackUrl` is optional. Per-model `input`
fields are on that model's doc page — look them up, don't guess.

`data.state` is one of `waiting` → `queuing` → `generating` → `success` | `fail`. Only the last two
are terminal.

On `success`, output URLs are in **`data.resultJson`, a JSON *string*** you must parse — usually
`{"resultUrls":["https://..."]}`, or `{"resultObject":{...}}` for text output. `data.response` is the
already-parsed form of the same thing. (`data.param` is also a JSON string whose own `input` is a
nested JSON string — parse twice.)

On `fail`, read `data.failCode` and `data.failMsg`; `data.creditsConsumed` is `0`.

### Don't hardcode a 60s timeout

A 1080p video still actively `generating` at second 60 is normal. Poll on a progressive interval
(`3s → 5s → 8s → 15s`) and size the timeout off the model's P90: roughly **≥90s** for fast image
models, **≥240s** for 4K image, **≥300–420s** for most video, **≥600–720s** for 1080p audio-video
(Kling 4.5, Hailuo 03). `reference/api.md` has the per-family table. In production prefer a
`callBackUrl` webhook with polling only as a late fallback.

`recordInfo` is rate-limited per `taskId` (10/s), not per account, so parallel tasks don't
cross-throttle. Polling and credit checks cost 0 credits.

## Helper script

`scripts/kie_client.py` is a dependency-free (stdlib only) client that gets the above right —
envelope checking, progressive polling, jittered backoff that retries only retryable codes, and
`resultJson` parsing.

```bash
export KIE_API_KEY=...
python3 scripts/kie_client.py credits
python3 scripts/kie_client.py create wan/3-0-video '{"prompt":"a cat on a moonlit roof"}' --wait
python3 scripts/kie_client.py poll <taskId>
python3 scripts/kie_client.py download <resultUrl> out.mp4
```

Import it instead for real work: `from kie_client import KieClient, KieError`.

## Other endpoints

| Purpose | Call |
|---|---|
| Credit balance | `GET /api/v1/chat/credit` → `data` is a number |
| Temporary download link | `POST /api/v1/common/download-url` `{"url": "<kie result url>"}` — valid **20 min**, kie.ai URLs only |
| Upload input file | `POST https://kieai.redpandaai.co/api/file-url-upload` \| `/api/file-stream-upload` (multipart) \| `/api/file-base64-upload` |

Reference media URLs inside `input` must be publicly reachable over HTTPS without cookies or
IP-bound signatures — a presigned URL that expires while the task is queued fails the task. Stage
files through the upload API instead; uploads are free.

**Results are served from a different host than the API.** A verified `z-image` run returned
`https://tempfile.aiquickdraw.com/...`, not an `api.kie.ai` URL. Egress allowlists, CSPs and
firewall rules that only permit `api.kie.ai` will authenticate fine and then fail at download.

## Retention — download promptly

| Asset | Kept for |
|---|---|
| Generated outputs (`resultUrls`) | **14 days**, then deleted |
| Uploaded inputs (`kieai.redpandaai.co`) | 24 hours |
| Task metadata / logs | 2 months |
| Temporary download links | 20 minutes |

Persist results to your own storage as soon as a task succeeds.

## Errors and retries

Failed tasks cost **0 credits** — rejections settle before any deduction, and async failures
(`failCode` `400`/`408`/`500`) are refunded in full. Credits are charged only on `state: "success"`
(exact amount in `data.creditsConsumed`) or on tokens actually generated by a chat model.

Retry **only** `408`, `429`, `455`, `500`, `501` — with jittered exponential backoff. Never
blind-retry `400` (content moderation), `401`, `402`, `404`, `410`, `413`, `422`, `433`, `505`:
they fail deterministically until you change the request. A moderation failure in a retry loop just
burns queue slots.

Full code table with triggers, credit impact and the action for each: `reference/errors.md`.

## Webhooks

When `callBackUrl` is set, Kie.ai POSTs JSON once the task reaches `success` or `fail` (a failed
task's callback carries top-level `code: 501`). Four delivery rules, each a silent skip if broken:

- Publicly routable URL only — loopback, RFC1918 and metadata IPs are refused.
- Placeholder domains (`example.com`, `your-domain.com`, …) are deliberately skipped. Use a real
  tunnel locally.
- Redirects are not followed — point at the final route, mind trailing slashes.
- Respond `2xx` fast, and verify the signature rather than allowlisting IPs (egress nodes vary).

With `webhookHmacKey` enabled (https://kie.ai/settings), each request carries `X-Webhook-Timestamp`
(Unix seconds) and `X-Webhook-Signature`:

```
base64(HMAC-SHA256(taskId + "." + timestamp, webhookHmacKey))
```

Reject timestamps older than 300s and compare with a constant-time equality
(`crypto.timingSafeEqual` / `hmac.compare_digest`). Because the signature binds only `taskId` and
timestamp — not the body — treat the callback as a *notification* and re-read `recordInfo` when you
need authoritative state. Handle by `taskId` idempotently; a webhook and a fallback poll can both
land.

## Rate limits

20 `createTask` per 10s per account (sustains 100+ concurrent tasks — there is no hard concurrency
cap); 20 per 10s **per model** for chat endpoints; 10/s for `recordInfo` (per `taskId`),
`/chat/credit` and `download-url`; 1/s for model-catalog listings, so cache those at startup.
Rejected `429`s never enter the queue. Per-key hourly/daily/total credit caps return `433` — raise
them at https://kie.ai/api-key.

## Reference

- `reference/api.md` — endpoints, request/response fields, state machine, P50/P90 latency table
- `reference/errors.md` — every status code, credit impact, and whether to retry
- Live docs: https://docs.kie.ai (every page has a `.md` twin, and https://docs.kie.ai/llms.txt
  indexes all of them — fetch those instead of scraping rendered HTML)
