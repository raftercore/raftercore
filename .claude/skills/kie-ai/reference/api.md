# Kie.ai API reference

Verified against https://docs.kie.ai on 2026-12-25. Model lists and prices move — check
https://kie.ai/market and https://kie.ai/pricing for current values.

## Endpoints

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/v1/jobs/createTask` | POST | Create an async generation task |
| `/api/v1/jobs/recordInfo?taskId=…` | GET | Query task state and results |
| `/api/v1/chat/credit` | GET | Account credit balance (`data` is a number) |
| `/api/v1/common/download-url` | POST | 20-minute download link for a kie.ai result URL |
| `https://kieai.redpandaai.co/api/file-url-upload` | POST | Stage an input file from a URL |
| `https://kieai.redpandaai.co/api/file-stream-upload` | POST | Stage an input file (multipart) |
| `https://kieai.redpandaai.co/api/file-base64-upload` | POST | Stage an input file (base64) |

Vendor-compatible LLM paths, which return **native HTTP status codes** and vendor error envelopes:
`/anthropic/v1/messages`, `/claude/v1/messages`, `/v1/chat/completions`, `/openai/v1/responses`,
`/xai/v1/responses`, `/v1beta/models/{model}:generateContent`, plus the `/v1/models` catalogs.

## createTask

```json
{
  "model": "nano-banana-3",
  "callBackUrl": "https://api.yourdomain.com/webhooks/kie",
  "input": { "prompt": "..." }
}
```

`model` and `input` are required; `callBackUrl` is optional. `input` is an object whose fields are
model-specific — read the model's own doc page. Success:

```json
{"code": 200, "msg": "success", "data": {"taskId": "dc1928bfcbc77cb6c85f3359a9c718b3"}}
```

Persist `taskId` the moment you get it. If your process dies mid-task the job keeps running in
Kie.ai's queue and the result stays retrievable for 14 days — but only if you still know the id.

## recordInfo response fields

Under `data`:

| Field | Type | Notes |
|---|---|---|
| `taskId` | string | |
| `model` | string | |
| `state` | string | `waiting` \| `queuing` \| `generating` \| `success` \| `fail` |
| `param` | string | JSON string of the original request; its `input` is itself a JSON string (parse twice) |
| `resultJson` | string | **JSON string.** Present on success; null or empty on failure |
| `response` | object | Parsed form of `resultJson`; present only on success |
| `failCode` | string | Numeric string, e.g. `"400"`, `"408"`, `"500"` |
| `failMsg` | string | Human-readable failure reason |
| `costTime` | integer | |
| `createTime` / `completeTime` | integer | |
| `creditsConsumed` | number | `0` on failed tasks |

`resultJson` shapes:

- media: `{"resultUrls": ["https://..."]}`
- Seedance 2.x with `return_last_frame`: `{"resultUrls": [], "lastFrameUrl": []}`
- text output: `{"resultObject": {...}}`
- OmniHuman 1.5 subject detection: `{"resultObject": {"mask_urls": [...]}}` — these URLs are valid
  for **1 hour**, not 14 days
- OmniHuman 1.5 human identification: `{"resultObject": {"subject_status": 1}}` (0 = none, 1 = found)

## Polling cadence and timeouts

Recent 7-day P50/P90 for completed tasks, as published in the docs. Treat as guidance that drifts,
not a contract.

| Model family | Modality | P50 | P90 | Poll | Timeout |
|---|---|---:|---:|---|---:|
| `google/nano-banana`, `nano-banana-edit` | Image | 11–16s | 22–29s | 2s → 3s | ≥ 90s |
| `seedream/5-5-*` | Image | 21–28s | 37–46s | 2s → 4s | ≥ 120s |
| `gpt-image-2-6/flare-*`, `economy-*` | Image | 25–38s | 37–68s | 3s → 5s | ≥ 180s |
| `nano-banana-pro` | Image 4K | 51s | 91s | 3s → 5s | ≥ 210s |
| `nano-banana-3` (+upscale/segment/layers) | Image 4K | 36–63s | 70–124s | 3s → 6s | ≥ 240s |
| `veo-3-1`, `veo/extend`, `veo/get-4k-video` | Video+audio | 66–147s | 96–174s | 4s → 8s | ≥ 300s |
| `kling-4.0/flash-*` | Video | 88–94s | 117–133s | 4s → 8s | ≥ 300s |
| `kling-3.0/video`, `kling-3.0-omni/*` | Video | 98–119s | 173–218s | 5s → 10s | ≥ 420s |
| `kling-4.5-preview/draft-to-video` | Video 480p | 55s | 123s | 4s → 8s | ≥ 300s |
| `kling-4.5-preview/text-to-video`, `image-to-video` | Video+audio 1080p | 160s | 362–401s | webhook + 8s → 15s | ≥ 600s |
| `kling-4.0/reference-to-video`, `keyframe-to-video` | Video ≤4K | 166–287s | 343–438s | webhook + 8s → 15s | ≥ 660s |
| `minimax-h3/*` (Hailuo 03) | Video+stereo | 232–235s | 457–515s | webhook + 10s → 15s | ≥ 720s |

## Rate limits

| Category | Limit | Bucket |
|---|---|---|
| `createTask` | 20 / 10s | per account |
| `createTask` with `model: "kie/nsfw-moderation"` | 40 / 10s | per account (separate bucket) |
| Chat/reasoning endpoints | 20 / 10s | per `(account, model)` |
| `recordInfo` | 10 / 1s | **per `taskId`** |
| `/chat/credit` | 10 / 1s | per account |
| `download-url` | 10 / 1s | per account |
| Model catalogs (`/v1/models` etc.) | 1 / 1s | per account — cache at startup |
| Large uploads (>20 MB) | 30 / 60s | per account; burst overflow returns code `430` |

No hard cap on running async tasks: 20 submissions per 10s against a 60–160s model sustains 100+
in flight. Chat endpoints additionally enforce an in-flight bulkhead that rejects bursts with `429`
before any credit check.

## Billing

- 1 credit ≈ $0.005 USD (200 credits per $1). New accounts get 80 free credits. Credits don't expire.
- Images bill per image, video per second or per clip, music per generation or duration, LLMs per
  1M input/output/cache tokens.
- Free (0 credits): `recordInfo`, `/chat/credit`, `download-url`, model catalogs, file uploads.
- Charged only on `state: "success"` or on tokens actually generated.
- Reconcile against `data.creditsConsumed` and https://kie.ai/logs (2-month history).

## Verified live run

One end-to-end call made against the live API on 2026-12-25, as a sanity check on the shapes above:

```
POST /api/v1/jobs/createTask  {"model":"z-image","input":{"prompt":"...","aspect_ratio":"1:1"}}
  -> {"code":200,"msg":"success","data":{"taskId":"2b1066db7cbd29e58ca0dfc4521aae62"}}
GET  /api/v1/jobs/recordInfo?taskId=...   state: waiting -> waiting -> success  (~15s)
  resultJson -> {"resultUrls":["https://tempfile.aiquickdraw.com/js/z5/e683825e67e3.png"]}
  creditsConsumed: 0.8        (balance moved 80.0 -> 79.2, matching exactly)
POST /api/v1/common/download-url -> signed link; fetched a valid 1024x1024 PNG
```

Confirmed by this run: the envelope, the `taskId` round trip, `state` transitions, `resultJson` as a
JSON string, `creditsConsumed` reconciling against `/chat/credit`, and the download flow. Also note
the result host is **`tempfile.aiquickdraw.com`**, not `api.kie.ai` — allowlists need both.

`z-image` cost 0.8 credits for one 1024x1024 image (~$0.004 at 1 credit ≈ $0.005), making it a cheap
choice for smoke tests.

## Content moderation

Pre-screen user-generated text and images with `createTask` using `model: "kie/nsfw-moderation"`,
which has its own rate-limit bucket so it never eats your generation quota.
