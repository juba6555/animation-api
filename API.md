# API contract

Free, public, asynchronous image-to-video API. Send a still image, get an MP4 back.

- Base URL: `https://animation-api-07sq.onrender.com`
- Version: **0.5.6** — reported by `GET /health`, `GET /v1/limits` and `GET /openapi.json`
- Machine-readable contract: `GET /openapi.json`; the committed copy is [`API_SPEC.yaml`](API_SPEC.yaml)
- Auth: none. Limits are per client IP.
- Every `/v1` failure is JSON. The API never returns an HTML error page.

**Checked against the live service on 2026-12-28.** Anything marked *verified* below came from a real
call that day; anything marked *contract* is taken from the service's own OpenAPI document and code but
was not exercised today. The jobs used are listed at the end.

## What each tier actually does

| Tier | What it renders | GPU | Quality ceiling |
|---|---|---|---|
| `still2motion` (default for CPU work) | Camera move, breathing, light drift, dust, grain on a still | none | Cannot invent new poses. This is an animated still, not generated animation. |
| `2.5d` | One plate, a depth map, a forward push, a mouth that follows narration | none | Rejects a plate it cannot carry instead of returning a weaker clip. |
| `generative` / `generative_space` | Calls a public Hugging Face Space (someone else's GPU) | ~4-5 runs/day, shared | 480x832 at about 16 fps; queue and completion are not guaranteed. |

## Lifecycle

1. `POST /v1/generate` → `202` with `job_id` and `status_url`. *verified*
2. Poll `GET /v1/jobs/{job_id}` until `status` is `succeeded`, `failed` or `canceled`. The view carries
   `poll_after_s`: `2` while it runs, `60` when it is parked waiting for the generative allowance. *contract*
3. `GET /v1/jobs/{job_id}/video` for the MP4, or `POST /v1/jobs/{job_id}/frame` for one frame. *verified*

`202` means accepted, not done. A finished video lives for 1 hour, the job row for 24 hours.

## Endpoints

| Endpoint | Method | Success | Failures |
|---|---|---|---|
| `/` | GET | HTML landing page | — |
| `/health` | GET | `200` always while the process runs | — |
| `/ready` | GET | `200` when ffmpeg, ffprobe, disk and the renderer self-test pass | `503` with `problems[]` |
| `/v1/generate` | POST | `202` `JobAccepted`; `200` with header `X-Idempotent-Replay: true` on a repeated `Idempotency-Key` | `422`, `429`, `503` |
| `/v1/jobs/{job_id}` | GET | `200` `JobView` | `404 JOB_NOT_FOUND` |
| `/v1/jobs/{job_id}/video` | GET | `200` `video/mp4` | `404`, `409 JOB_NOT_READY`, `410 JOB_EXPIRED` |
| `/v1/jobs/{job_id}/frame` | POST | `200` `FrameResult` (base64 PNG) | `404`, `410`, `422 INVALID_INPUT`, `502 GENERATIVE_FAILED` (`engine=space`) |
| `/v1/jobs/{job_id}` | DELETE | `200`, job marked `canceled` with `error.code = JOB_CANCELED` | `404`, `409 JOB_NOT_READY` (a running render cannot be canceled) |
| `/v1/shots` | POST | `202` scene job | `422 TIER_TOO_HEAVY` when the shot count exceeds the cap |
| `/v1/models` | GET | `200` tier list with `available` and `limits` | — |
| `/v1/limits` | GET | `200` live limits, queue depth, quota state | — |
| `/v1/quota` | GET | `200` quota snapshot | — |
| `/v1/warmup` | POST | `200` `{ok, warmup_ms, version}` — renders a tiny clip so the next call skips cold-start cost | `500 RENDER_FAILED` |
| `/dl/{name}` | GET | Bundled static downloads | `404 NOT_FOUND` |

## `POST /v1/generate`

| Field | Type | Default | Notes |
|---|---|---|---|
| `image_url` | string | — | Public http(s) URL. Private, loopback and link-local addresses are refused (`422 INVALID_INPUT`). |
| `image_base64` | string | — | Raw base64 or a `data:` URI. Max 12 MB. |
| `from_job` | string | — | Chain a shot: use a frame of an earlier job's clip as the input image. |
| `from_timestamp_s` | float | last frame | With `from_job`: which frame to take. |
| `prompt` | string | null | Recorded with the job. Not used for pixels on the CPU tiers. Max 2000 characters. |
| `duration_s` | float | 5.0 | `1.0`–`8.0` |
| `fps` | int | 24 | `12`–`30` |
| `width` / `height` | int | 720 / 1280 | Even numbers. Min side 128, max 1280x1280 |
| `motion` | string | `push_in` | `push_in`, `pull_out`, `pan_right`, `pan_left`, `handheld` (CPU tier only) |
| `seed` | int | null | Same seed + same input + same params = the same clip |
| `output_width` / `output_height` | int | null | Conform the finished clip (cover + centre crop, never stretched). Send both or neither. |
| `tier` | string | `generative` | `generative`, `auto`, `still2motion`, `2.5d`, `gpu`. `gpu` is refused with `503 GPU_TIER_DISABLED`. |
| `dolly`, `steady`, `clean`, `upscale`, `audio_base64` | — | — | `2.5d` only. `dolly` 0.02–0.10; `upscale` costs about 25 s per second of video. |

Send exactly **one** of `image_url`, `image_base64` or `from_job`. None, or more than one, is
`422 IMAGE_REQUIRED`. *verified*

`Idempotency-Key: <key>` makes a retry return the original job instead of starting a second render.

## Job view

```json
{
  "job_id": "job_aab531355a4f4fb2",
  "status": "succeeded",
  "tier": "still2motion",
  "created_at": "2026-12-28T19:45:41Z",
  "updated_at": "2026-12-28T19:46:06Z",
  "request_id": "req_b7e73991e1e1",
  "params": {"duration_s": 3.0, "fps": 18, "width": 480, "height": 854, "motion": "push_in",
             "seed": 11, "prompt": null, "tier": "still2motion", "source": "base64",
             "output_width": null, "output_height": null},
  "result": {"codec": "h264", "width": 480, "height": 854, "pix_fmt": "yuv420p", "fps": "18/1",
             "nb_frames": 54, "duration_s": 3.0, "bytes": 62875, "sha256": "9136baa0…",
             "seed": 11, "motion": "push_in", "render_ms": 24563, "tier": "still2motion",
             "attempts": 1, "degraded": false, "elapsed_ms": 24564, "video_url": "…/video"},
  "error": null
}
```

`status`: `queued` | `running` | `succeeded` | `failed` | `canceled`. A failed job carries
`error.code` and `error.message` instead of `result`. A degraded job says so in `result.degraded` and
names the reason; the API never silently substitutes a weaker clip for a strict tier.

## Frames

`POST /v1/jobs/{job_id}/frame` with `{"timestamp_s": 1.5, "engine": "local"}` returns
`{job_id, timestamp_s, engine, media_type, bytes, image_base64, next_step}`. *verified*

- `engine: "local"` (default) uses ffmpeg on our CPU: no GPU, no quota.
- `engine: "space"` asks the Space to extract the frame and queues on ZeroGPU.
- A timestamp past the end of the clip is **clamped, not refused**: a 3.0 s clip asked for `99.0`
  returned `200` with `timestamp_s: 99.0` and the last frame. *verified*

## Scenes: `POST /v1/shots`

A scene is a list of prompts rendered shot by shot, each shot its own inspectable job, chained through
CPU-extracted frames and stitched with ffmpeg.

**This deployment renders at most 1 shot per scene** (`MAX_SHOTS_PER_SCENE=1`; the code's hard ceiling
is 8). Asking for more is refused before any render:

```json
{"error": {"code": "TIER_TOO_HEAVY",
  "message": "this deployment renders at most 1 shot per scene",
  "details": {"max_shots": 1, "why": "the free host has 0.1 vCPU; several shots in one job starve the API and the instance restarts mid-scene",
              "use_instead": "one shot per call, chained with POST /v1/jobs/{id}/frame and from_job"}}}
```
*verified*

So on the public deployment, a multi-shot scene is built by the caller: render shot 1, take its last
frame with `/frame`, send that frame back as `from_job` for shot 2.

## Errors

Envelope: `{"error": {"code", "message", "request_id", "details"}}`. `details.field` names the offending
field on validation errors; `details` may carry a hint, a limit, or a suggested next call.

| Code | HTTP | Meaning | Checked |
|---|---|---|---|
| `IMAGE_REQUIRED` | 422 | Not exactly one of `image_url`, `image_base64`, `from_job` | verified |
| `INVALID_INPUT` | 422 | A field failed validation (tier, duration, fps, size, non-public URL, bad frame engine) | verified |
| `IMAGE_TOO_LARGE` | 422 | Image or audio over 12 MB | contract |
| `IMAGE_UNSUPPORTED` | 422 | `image_url` content-type is not `image/*` | contract |
| `IMAGE_FETCH_FAILED` | 422 | `image_url` could not be resolved or fetched | contract |
| `RATE_LIMITED` | 429 | Over 30 requests/hour per client IP, burst 5. `Retry-After` set | contract |
| `QUEUE_FULL` | 429 | Queue at capacity (20). `Retry-After: 5` | contract |
| `JOB_NOT_FOUND` | 404 | No such job | verified |
| `JOB_EXPIRED` | 410 | The clip or its frames are past retention | contract |
| `JOB_NOT_READY` | 409 | Video requested while the job still runs, or cancel attempted on a running render | contract |
| `JOB_CANCELED` | 200 body | `error.code` on a job you canceled | contract |
| `GPU_TIER_DISABLED` | 503 | `tier: gpu` is not enabled on this deployment | contract |
| `GPU_QUOTA_EXHAUSTED` | 503 | The generative allowance is gone; `tier=generative` is refused rather than degraded | contract |
| `TIER_TOO_HEAVY` | 422 | More shots than this deployment allows | verified |
| `TIER_PAUSED` | 503 | The tier is switched off | contract |
| `PLATE_TOO_SMALL` / `PLATE_WRONG_ASPECT` / `PLATE_UNREADABLE` | 422 | `2.5d` plate outside min side 640 or aspect 0.75 | contract |
| `PLATE_FLAT_SHOT` | 200 body (`status: failed`) | The `2.5d` quality gate refused the plate: the move does not beat a flat zoom (needs `corr >= 0.30` and a 0.15 margin over the flat control) | verified |
| `GENERATIVE_FAILED` | 502 | The Space failed (also used for a failed `engine=space` frame) | contract |
| `RENDER_FAILED` | 500 | The local renderer failed | contract |
| `TIMEOUT` | 504 | The render exceeded its timeout | contract |
| `NOT_FOUND` / `METHOD_NOT_ALLOWED` / `INTERNAL` | 404 / 405 / 500 | Unknown path, wrong method, unhandled error | verified (`NOT_FOUND`) |

## Limits

From `GET /v1/limits` on 2026-12-28:

| Limit | Value |
|---|---|
| Duration | 1–8 s |
| FPS | 12–30 (24 default) |
| Frame size | min side 128 px, max 1280x1280 |
| Image upload | 12 MB (12582912 bytes) |
| Prompt | 2000 characters |
| Rate limit | 30 requests/hour per client IP, burst 5, keyed on the client IP (`X-Forwarded-For` aware) |
| Queue | 20 jobs |
| Retention | video 3600 s, job row 86400 s |
| `still2motion` render | 2–15 s for 5 s at 720x1280 (0.1 vCPU); measured 24.6 s for 3 s at 480x854 today |
| `2.5d` render | 12–20 s per 4 s clip at 720x1280; upscale adds ~25 s per second of video |
| Generative runs | ~4–5 per day for the whole account, shared with the operator's station |
| Cold start | ~50–60 s after 15 minutes idle (`POST /v1/warmup` avoids it) |

## Durability

Finished jobs are committed to a private Hugging Face dataset and read back after a restart, so
`GET /v1/jobs/{id}` and `/video` survive the free host restarting. The Hub write currently times out
once and lands on the retry; see `KNOWN_ISSUES.md` #15. Do not read `failures_today` from `/health` as
the failure count — it does not count the stats commit.

## Verification log, 2026-12-28 (Cairo)

| Call | Result |
|---|---|
| `GET /health`, `/ready`, `/v1/quota`, `/v1/models`, `/v1/limits` | `200`, v0.5.6, `problems: []`, `runs_used_today: 0`, `remaining_s: 300` |
| `POST /v1/generate` `still2motion` 480x854 3 s | `202` → `job_aab531355a4f4fb2` succeeded in 24.6 s; MP4 h264 480x854, 54 frames, 3.0 s, 62875 bytes; `ffprobe` clean; frame 0 and frame 53 differ |
| `POST /v1/jobs/{id}/frame` 1.5 s and 99.0 s | `200` both, PNG 42042 and 19340 bytes |
| `POST /v1/generate` `{}` / bad tier / `duration_s: 99` | `422` `IMAGE_REQUIRED` / `INVALID_INPUT` (field `tier`) / `INVALID_INPUT` (field `duration_s`) |
| `POST /v1/shots` with 9 prompts | `422 TIER_TOO_HEAVY`, `max_shots: 1` |
| `POST /v1/generate` `2.5d` 720x1280 2 s | `202` → `job_573121e679c94fa1` ran, then `failed` with `PLATE_FLAT_SHOT` (a flat colour plate has no depth to move) |
| `POST /v1/warmup` | `200` `{ok: true, warmup_ms: 1240, version: 0.5.6}` |
| `GET /v1/jobs/job_doesnotexist`, `GET /v1/nope` | `404 JOB_NOT_FOUND`, `404 NOT_FOUND` |

No generative run was spent on 2026-12-28: the four remaining daily runs were left untouched.
